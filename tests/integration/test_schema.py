import sys
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from metron import cli
from metron.api.main import create_app
from metron.config import data_dir
from metron.persistence import schema
from metron.persistence.store import DATABASE, StorageError, initialise, migrate


def legacy() -> Path:
    data_dir().mkdir(mode=0o700)
    path = data_dir() / DATABASE
    duckdb.connect(str(path)).close()
    path.chmod(0o600)
    return path


def diagnostic(reason: str) -> None:
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health").status_code == 200
        response = client.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable", "reason": reason}


def test_legacy_adoption_and_offline_commands(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(*args: str) -> int:
        monkeypatch.setattr(sys, "argv", ["metron", "storage", *args])
        return cli.main()

    path = legacy()
    diagnostic("schema_unidentified")
    with pytest.raises(StorageError, match="schema_unidentified"):
        migrate()
    monkeypatch.setattr("builtins.input", lambda _: "wrong")
    with pytest.raises(SystemExit, match="1"):
        run("migrate", "--adopt-empty")
    diagnostic("schema_unidentified")
    (data_dir() / "raw").mkdir(mode=0o700)
    monkeypatch.setattr("builtins.input", lambda _: str(data_dir()))
    assert run("migrate", "--adopt-empty") == 0
    assert "reconciliation" in capsys.readouterr().out
    before = path.read_bytes()
    assert run("migrate") == run("verify") == 0
    assert path.read_bytes() == before
    (data_dir() / "raw" / "secret").touch()
    assert run("verify") == 1
    output = capsys.readouterr().out
    assert "unsafe=1" in output and "secret" not in output


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE VIEW v AS SELECT 1",
        "CREATE MACRO m(i) AS i",
        "CREATE SEQUENCE s",
        "CREATE TYPE mood AS ENUM ('light','hard')",
        "CREATE SCHEMA spare",
    ],
)
def test_foreign_objects_prevent_adoption(sql: str) -> None:
    path = legacy()
    with duckdb.connect(str(path)) as db:
        db.execute(sql)
    with pytest.raises(StorageError, match="schema_invalid"):
        migrate(confirm_empty=lambda _: True)
    diagnostic("schema_invalid")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("DELETE FROM metron.metron.schema_migration", "schema_invalid"),
        ("UPDATE metron.metron.schema_migration SET version=2", "schema_invalid"),
        ("UPDATE metron.metron.schema_migration SET sql_sha256=repeat('0',64)", "schema_invalid"),
        ("ALTER TABLE metron.metron.schema_migration DROP COLUMN applied_at", "schema_invalid"),
        ("ALTER TABLE metron.metron.schema_migration RENAME sql_sha256 TO other", "schema_invalid"),
        (
            """INSERT INTO metron.metron.schema_migration
        VALUES (2,'metron','future',repeat('0',64),now())""",
            "schema_newer",
        ),
    ],
)
def test_history_and_catalogue(change: str, reason: str) -> None:
    path = initialise()
    with duckdb.connect(str(path)) as db:
        db.execute(change)
    diagnostic(reason)
    with pytest.raises(StorageError, match=reason):
        migrate()


def test_upgrade_rollback_and_reopen(monkeypatch: pytest.MonkeyPatch) -> None:
    path = initialise()
    with duckdb.connect(str(path)) as db:
        with pytest.raises(StorageError, match="schema_invalid"):
            schema.upgrade(db, adopt=True)
        db.execute("""INSERT INTO metron.metron.ingestion_run
        VALUES(uuid(),'garmin','offline_export',now(),NULL,'running',NULL)""")
        original = db.execute("SELECT * FROM metron.metron.ingestion_run").fetchall()
    plan = schema.scripts()
    monkeypatch.setattr(schema, "CATALOGUES", (*schema.CATALOGUES, "fixture"))
    with pytest.raises(StorageError, match="schema_invalid"):
        schema.scripts()
    statement = b"CREATE TABLE fixture(i INT); DELETE FROM metron.metron.ingestion_run;"
    plan.append(schema.Migration("0002_fixture.sql", statement + b"SELECT * FROM nonexistent;"))
    monkeypatch.setattr(schema, "scripts", lambda: plan)
    diagnostic("migration_required")
    with pytest.raises(duckdb.Error):
        migrate()
    with duckdb.connect(str(path)) as db:
        assert schema.version(db, plan) == 1
        assert db.execute("SELECT * FROM metron.metron.ingestion_run").fetchall() == original
        db.begin()
        db.execute("CREATE TABLE fixture(i INT)")
        digest = schema.fingerprint(schema.catalogue(db))
        db.rollback()
    plan[1] = schema.Migration("0002_fixture.sql", b"CREATE TABLE fixture(i INT)")
    monkeypatch.setattr(schema, "CATALOGUES", (schema.CATALOGUES[0], digest))
    migrate()
    with duckdb.connect(str(path)) as db:
        assert schema.version(db, plan) == 2
        assert db.execute("SELECT * FROM metron.metron.ingestion_run").fetchall() == original
