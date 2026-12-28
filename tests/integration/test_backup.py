import json
import os
import sys
from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import duckdb
import pytest

from metron import cli
from metron.config import data_dir
from metron.persistence import backup as snapshots
from metron.persistence import schema
from metron.persistence.backup import BackupError, backup, restore, verify_backup
from metron.persistence.database import Database
from metron.persistence.manifest import Export
from metron.persistence.store import (
    DATABASE,
    INCOMPLETE,
    MANIFEST,
    StorageError,
    initialise,
    migrate,
)
from metron.persistence.verify import verify


def fixture_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = schema.scripts()
    extra = schema.Migration(
        "0013_fixture.sql",
        b"""
        CREATE TABLE metron.metron.correction(
            id UUID PRIMARY KEY, activity_id UUID REFERENCES activity(activity_id),note VARCHAR);
        CREATE TABLE metron.metron.plan(id UUID PRIMARY KEY,revision INTEGER,approved BOOLEAN);
    """,
    )
    with duckdb.connect() as db:
        db.execute("ATTACH ':memory:' AS metron; USE metron")
        for step in [*plan, extra]:
            db.execute(step.sql.decode())
        fingerprint = schema.fingerprint(schema.catalogue(db))
    monkeypatch.setattr(schema, "scripts", lambda: [*plan, extra])
    monkeypatch.setattr(schema, "CATALOGUES", (*schema.CATALOGUES, fingerprint))


def rows(owner: Database):
    with owner.read() as db:
        names = db.execute("""SELECT table_name FROM duckdb_tables()
                            WHERE schema_name='metron'""").fetchall()
        return {
            name: db.execute(f'SELECT * FROM metron.metron."{name}" ORDER BY ALL').fetchall()
            for (name,) in names
        }


@pytest.mark.parametrize("manual", [False, True], ids=["production-v3", "owned-fixtures"])
def test_loss_drill(manual: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sdk = pytest.importorskip("garmin_fit_sdk")
    if manual:
        fixture_schema(monkeypatch)
    initialise()
    original = data_dir()
    (original / "inbox").mkdir()
    (original / "inbox" / "private").touch()
    with closing(Database.start()) as db:

        def sample(distance: int, name: str):
            encoder = sdk.Encoder()
            encoder.write_mesg(
                dict(mesg_num=18, start_time=1000000000, sport="running", total_distance=distance)
            )
            stream = BytesIO()
            with ZipFile(stream, "w") as z:
                z.writestr(name, encoder.close())
            stream.seek(0)
            source = db.ingest(Export(uuid4(), "zip", "007"), stream)
            return source.artifact_id, db.process_summary(source.artifact_id)

        artifact, x = sample(5000, "a.fit")
        sample(5000, "b.fit")
        _, y = sample(5040, "c.fit")
        db.approve_summary(x.activity_id, y.processing_id, expected=1)
        state = db.approve_summary(x.activity_id, x.processing_id, expected=2)
        if manual:
            with db.write() as cursor:
                cursor.execute(
                    "INSERT INTO metron.metron.correction VALUES(uuid(),?,'owned')", [x.activity_id]
                )
                cursor.execute("INSERT INTO metron.metron.plan VALUES(uuid(),2,true)")
        before = rows(db)
        with pytest.raises(StorageError, match="in_use"):
            backup()
    snapshot = backup(tmp_path / "external")
    assert not (snapshot / "inbox").exists()
    original.rename(tmp_path / "unavailable")
    verify_backup(snapshot)
    assert not original.exists()
    for index in range(2):
        target = tmp_path / f"recovered-{index}"
        restore(snapshot, target)
        for item in snapshot.rglob("*"):
            if item.is_file() and item.name != MANIFEST:
                copy = target / item.relative_to(snapshot)
                assert not copy.samefile(item) and copy.read_bytes() == item.read_bytes()
        monkeypatch.setenv("METRON_DATA_DIR", str(target))
        assert not verify()
        with closing(Database.start()) as recovered:
            assert rows(recovered) == before
            assert recovered.review_summary(x.activity_id) == state
            assert recovered.process_summary(artifact) == x
        with closing(Database.start()) as restarted:
            assert rows(restarted) == before
            restarted.approve_summary(x.activity_id, y.processing_id, expected=3)
        verify_backup(snapshot)


def test_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["metron", "storage", *map(str, args)])
        return cli.main()

    initialise()
    assert run("backup") == 0
    first = next((data_dir() / "backups").iterdir())
    assert run("verify-backup", first) == 0
    assert run("restore", first, "--to", tmp_path / "new") == 0
    second = backup()
    assert not (second / "backups").exists()
    (second / MANIFEST).write_text('{"private":"../../secret"}')
    with pytest.raises(SystemExit, match="1"):
        run("verify-backup", second)
    output = capsys.readouterr()
    assert "secret" not in output.err and str(tmp_path) not in output.out + output.err
    verify_backup(first)


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "corrupt",
        "extra",
        "link",
        "hardlink",
        "manifest",
        "duplicate",
        "version",
        "traversal",
        "truncated",
        "rename",
    ],
)
def test_refuse_damage(fault: str, tmp_path: Path) -> None:
    initialise()
    snap = backup()
    db = snap / DATABASE
    manifest = snap / MANIFEST
    match fault:
        case "missing":
            db.unlink()
        case "corrupt":
            with db.open("r+b") as stream:
                stream.write(b"xxxx")
        case "extra":
            (snap / "extra").touch()
        case "link":
            db.unlink()
            db.symlink_to(data_dir() / DATABASE)
        case "hardlink":
            os.link(db, tmp_path / "other")
        case "manifest":
            manifest.unlink()
        case "duplicate":
            manifest.write_bytes(b'{"format":1,' + manifest.read_bytes()[1:])
        case "version":
            metadata = json.loads(manifest.read_bytes())
            metadata["schema"] += 1
            manifest.write_text(json.dumps(metadata, sort_keys=True, separators=(",", ":")))
        case "traversal":
            manifest.write_bytes(manifest.read_bytes().replace(b"metron.duckdb", b"../x"))
        case "truncated":
            db.write_bytes(b"x")
        case "rename":
            snap = snap.rename(tmp_path / "invalid")
    target = tmp_path / "new"
    with pytest.raises((StorageError, BackupError, FileNotFoundError)):
        restore(snap, target)
    assert not target.exists()


def test_unsafe_targets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    root = data_dir()
    snap = backup()
    redirect = tmp_path / "redirect"
    redirect.symlink_to(root)
    occupied = tmp_path / "used"
    occupied.mkdir()
    for target in (
        Path("relative"),
        tmp_path,
        root / "nested",
        redirect / "x",
        snap / "nested",
        occupied,
    ):
        with pytest.raises((BackupError, FileExistsError)):
            restore(snap, target)
    with pytest.raises(BackupError):
        restore(snap, tmp_path / snap.name)
    with monkeypatch.context() as patch:
        patch.setenv("HOME", str(tmp_path / "other-home"))
        with pytest.raises(BackupError, match="overlap"):
            backup(tmp_path)
    with pytest.raises(BackupError):
        backup(tmp_path)
    (root / "inbox").symlink_to(occupied)
    with pytest.raises(BackupError):
        backup()
    monkeypatch.setenv("METRON_DATA_DIR", str(snap))
    with pytest.raises(StorageError):
        migrate()


def test_interruption(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    snap = backup()
    target = tmp_path / "partial"
    real = snapshots.sync_directory

    def fail(path):
        if (target / DATABASE).exists():
            raise OSError("full")
        real(path)

    with monkeypatch.context() as patch:
        patch.setattr(snapshots, "sync_directory", fail)
        with pytest.raises(OSError):
            restore(snap, target)
    assert (target / INCOMPLETE).exists()
    monkeypatch.setenv("METRON_DATA_DIR", str(target))
    for action in (initialise, migrate, verify, backup):
        with pytest.raises(StorageError):
            action()
    with closing(Database.start()) as db, pytest.raises(StorageError):
        db.check()
    verify_backup(snap)


@pytest.mark.parametrize(
    "fault", ["space", "changed", "copy", "race", "publish", "final_sync", "dirty", "wal"]
)
def test_failed_backup_preserves_prior(fault: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    initialise()
    prior = backup()
    root = data_dir()
    original = snapshots._inventory
    sync = snapshots.sync_directory
    mkdir = Path.mkdir

    def inventory(path, **kwargs):
        result = original(path, **kwargs)
        if (path == root and fault == "changed") or (path != root and fault == "copy"):
            result[DATABASE] = (1, "wrong")
        return result

    def fail_sync(path):
        if path != prior and (path / MANIFEST).exists() and not (path / INCOMPLETE).exists():
            raise OSError("sync failed")
        sync(path)

    def compete(path, *args, **kwargs):
        mkdir(path, *args, **kwargs)
        if path.parent == prior.parent:
            (path / "winner").touch()

    with monkeypatch.context() as patch:
        match fault:
            case "space":
                patch.setattr(snapshots.shutil, "disk_usage", lambda _: Mock(free=0))
            case "changed" | "copy":
                patch.setattr(snapshots, "_inventory", inventory)
            case "race":
                patch.setattr(Path, "mkdir", compete)
            case "publish":
                patch.setattr(os, "link", Mock(side_effect=OSError()))
            case "final_sync":
                patch.setattr(snapshots, "sync_directory", fail_sync)
            case "dirty":
                (root / "tmp").mkdir(mode=0o700)
                (root / "tmp" / "abandoned").touch()
            case "wal":
                (root / (DATABASE + ".wal")).touch()
        with pytest.raises((BackupError, OSError)):
            backup()
    verify_backup(prior)
    for path in prior.parent.iterdir():
        if path == prior:
            continue
        if fault == "final_sync":
            verify_backup(path)
        else:
            with pytest.raises((StorageError, BackupError, OSError)):
                verify_backup(path)
