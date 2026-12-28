import sys
from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import duckdb
import pytest
from fastapi.testclient import TestClient

from metron import cli
from metron.api.main import create_app
from metron.config import data_dir
from metron.persistence import schema
from metron.persistence.database import Database
from metron.persistence.manifest import Export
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
        (
            "UPDATE metron.metron.schema_migration SET version=9999 WHERE version=1",
            "schema_invalid",
        ),
        ("UPDATE metron.metron.schema_migration SET sql_sha256=repeat('0',64)", "schema_invalid"),
        ("ALTER TABLE metron.metron.schema_migration DROP COLUMN applied_at", "schema_invalid"),
        ("ALTER TABLE metron.metron.schema_migration RENAME sql_sha256 TO other", "schema_invalid"),
        (
            """INSERT INTO metron.metron.schema_migration
        SELECT max(version)+1,'metron','future',repeat('0',64),now()
        FROM metron.metron.schema_migration""",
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
    plan = schema.scripts()
    with monkeypatch.context() as patch:
        patch.setattr(schema, "CATALOGUES", schema.CATALOGUES[:1])
        with pytest.raises(StorageError, match="schema_invalid"):
            schema.scripts()
        patch.setattr(schema, "scripts", lambda: plan[:1])
        path = initialise()
        with closing(Database.start()) as owner:
            registration = owner.ingest(Export(uuid4(), "fit"), BytesIO(b"fixture"))
        with duckdb.connect(str(path)) as db:
            with pytest.raises(StorageError, match="schema_invalid"):
                schema.upgrade(db, adopt=True)

            original = db.execute("SELECT * FROM metron.metron.ingestion_run").fetchall()
            history = db.execute("SELECT * FROM metron.metron.schema_migration").fetchall()
    diagnostic("migration_required")
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        response = client.get("/api/v1/performance/results")
        assert response.status_code == 503
        assert response.json() == {"detail": "migration_required"}
    broken = schema.Migration(
        plan[1].name,
        plan[1].sql + b"DELETE FROM metron.metron.source_artifact; SELECT * FROM nonexistent;",
    )
    with monkeypatch.context() as patch:
        patch.setattr(schema, "scripts", lambda: [plan[0], broken])
        with pytest.raises(duckdb.Error):
            migrate()
    for expected in (1, len(plan)):
        if expected == len(plan):
            migrate()
        with duckdb.connect(str(path)) as db:
            assert schema.version(db, plan) == expected
            assert db.execute(
                """SELECT artifact_id,object_id FROM metron.metron.source_artifact"""
            ).fetchone() == (registration.artifact_id, registration.object_id)
            assert db.execute("SELECT * FROM metron.metron.ingestion_run").fetchall() == original
            assert (
                db.execute(
                    "SELECT * FROM metron.metron.schema_migration WHERE version=1"
                ).fetchall()
                == history
            )
