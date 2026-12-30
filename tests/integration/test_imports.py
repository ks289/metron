import sys
from contextlib import closing
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from garmin_fit_sdk import Encoder

from metron import cli
from metron.config import data_dir
from metron.persistence import imports, schema
from metron.persistence.backup import backup, restore
from metron.persistence.database import Database
from metron.persistence.manifest import Export
from metron.persistence.store import initialise, migrate
from metron.persistence.verify import verify


def recording(distance=10, start_time=1000000000):
    encoder = Encoder()
    encoder.write_mesg(
        dict(
            mesg_num=18,
            sport="running",
            start_time=start_time,
            total_distance=distance,
            total_timer_time=1,
            total_elapsed_time=2,
        )
    )
    encoder.write_mesg(
        dict(
            mesg_num=20,
            timestamp=start_time + 1,
            distance=distance,
            cadence=80,
            fractional_cadence=0.5,
        )
    )
    encoder.write_mesg(dict(mesg_num=19, timestamp=start_time + 1, wkt_step_index=0))
    encoder.write_mesg(dict(mesg_num=21, timestamp=start_time, event="timer", event_type="start"))
    return bytes(encoder.close())


@pytest.fixture
def run(monkeypatch):
    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["metron", "import", *map(str, args)])
        return cli.main()

    return invoke


def test_directory(tmp_path, run, capsys, monkeypatch):
    folder = tmp_path / "exports"
    sub = folder / "sub"
    sub.mkdir(parents=True)
    source = folder / "a.FIT"
    source.write_bytes(recording())
    (folder / "link").symlink_to(sub)
    (folder / "notes.txt").touch()
    with ZipFile(sub / "b.ZIP", "w") as z:
        z.writestr("inside.fit", source.read_bytes())
    with ZipFile(folder / "c.zip", "w") as z:
        z.writestr("private.txt", "other")
    assert run("directory", folder, "--dry-run") == 0
    assert "discovered=2 directories=1 protected=1 unsupported=1" in capsys.readouterr().out
    assert not data_dir().exists()
    initialise()
    assert run("directory", folder, "--recursive") == 2
    output = capsys.readouterr().out
    assert "duplicate=1 failed=1 new_recording=1" in output and str(folder) not in output
    assert source.read_bytes() == recording()
    with closing(Database.start()) as owner:
        rows = imports.items(owner)
        assert [r[3] for r in rows] == ["new_recording", "failed", "duplicate"]
        with owner.read() as db:
            assert db.execute("SELECT count(*) FROM metron.metron.source_artifact").fetchone() == (
                2,
            )
            assert db.execute("""SELECT cadence_steps_min,hr_bpm
                FROM metron.metron.activity_sample""").fetchall() == [(161, None)]
        assert run("files", source) == 1
    assert run("retry", rows[1][0], source) == 0
    assert run("retry", rows[1][0], source) == 1
    assert run("retry", uuid4(), folder / "link") == 1
    assert run("review") == 0
    assert not verify()
    assert run("files", data_dir() / "metron.duckdb") == 1
    assert run("files", folder / "link" / "b.ZIP") == 1
    assert run("directory", data_dir()) == 1
    monkeypatch.delenv("METRON_DATA_DIR")
    assert run("files", source) == 1


def test_identity_and_revision(tmp_path, run, monkeypatch):
    initialise()
    files = []
    for n in (10, 15, 20, 20):
        path = tmp_path / f"{len(files)}.fit"
        path.write_bytes(recording(n))
        files.append(path)
    assert run("files", *files) == 2
    with closing(Database.start()) as owner:
        first, second, third, last = imports.items(owner)
        with owner.read() as db:
            activity = db.execute("SELECT activity_id FROM metron.metron.activity").fetchall()[0][0]
        assert list(imports.preview(owner))
    assert run("resolve", second[0], "--new-recording") == 0
    assert run("resolve", second[0], "--new-recording") == 0
    assert run("resolve", second[0], "--revision-of", activity) == 1
    assert run("resolve", third[0], "--revision-of", uuid4()) == 1
    assert run("resolve", third[0], "--revision-of", activity) == 2
    assert run("approve", third[0], "--expected", 2) == 1
    assert run("approve", first[0], "--expected", 1) == 1
    restore(backup(), tmp_path / "restored")
    monkeypatch.setenv("METRON_DATA_DIR", str(tmp_path / "restored"))
    assert run("review") == 2
    with closing(Database.start()) as owner:
        assert any(
            "changed_rows_by_field" in line and "'distance_m': 1}" in line
            for line in imports.preview(owner)
        )
        current = owner.review_summary(activity).current
        assert current and current.summary.distance_m == 10
    for _ in range(2):
        assert run("approve", third[0], "--expected", 1) == 0
    with closing(Database.start()) as owner:
        current = owner.review_summary(activity).current
        assert current and current.summary.distance_m == 20
        assert [r[3] for r in imports.items(owner)][2:] == ["approved", "approved"]
    assert run("files", files[0]) == 0
    with closing(Database.start()) as owner:
        initial = owner.summaries(activity)[0]
        owner.approve_summary(activity, initial.processing_id, expected=2)
    assert run("approve", third[0], "--expected", 3) == 1
    assert not verify()


def test_resume(tmp_path, run):
    initialise()
    with closing(Database.start()) as owner:
        batch = imports.begin(owner, 3)
        registered, running, missing = imports.items(owner)
        owner.ingest(Export(registered[2], "fit"), BytesIO(recording()))
        with owner.write() as db:
            db.execute(
                """INSERT INTO metron.metron.ingestion_run
                VALUES (?,'garmin','offline_export',now(),NULL,'running',NULL)""",
                [running[2]],
            )
    assert run("resume", uuid4()) == 1
    for _ in range(2):
        assert run("resume", batch) == 2
    with closing(Database.start()) as owner:
        assert [r[3] for r in imports.items(owner)] == ["new_recording", "resupply", "resupply"]
        with owner.write() as db:
            db.execute("DELETE FROM metron.metron.activity_sample")
    assert verify() == {"invalid_detail": 1}


def test_upgrade(tmp_path, run, monkeypatch):
    plan = schema.scripts()
    with monkeypatch.context() as patch:
        patch.setattr(schema, "scripts", lambda: plan[:3])
        initialise()
        with closing(Database.start()) as owner:
            stored = owner.ingest(Export(uuid4(), "fit"), BytesIO(recording()))
            original = owner.process_summary(stored.artifact_id)
    migrate()
    path = tmp_path / "again.fit"
    path.write_bytes(recording())
    assert run("files", path) == 2
    with closing(Database.start()) as owner:
        state = owner.review_summary(original.activity_id)
        assert state.current == original and len(state.pending) == 1
    assert not verify()


def test_preflight_and_decode_isolation(tmp_path, run, monkeypatch, capsys):
    initialise()
    folder = tmp_path / "batch"
    folder.mkdir()
    (folder / "empty.fit").touch()
    with (folder / "huge.fit").open("wb") as stream:
        stream.truncate(33 * 1024 * 1024)
    (folder / "bad.fit").write_bytes(recording()[:-1])
    (folder / "valid.fit").write_bytes(recording())
    other = folder / "snapshot"
    other.mkdir()
    (other / "manifest.json").touch()
    (other / "private.fit").touch()
    assert run("directory", folder, "--recursive") == 2
    out = capsys.readouterr().out
    assert "failed=3 new_recording=1" in out and "protected=1" in out
    with closing(Database.start()) as owner:
        batch = imports.begin(owner, 1)
        imports.run(owner, batch, {0: folder / "missing.fit"})
        assert imports.items(owner, batch)[0][6] == "unreadable_input"
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert run("review") == 2
    assert "selection=1" in capsys.readouterr().out
    assert not verify()


def test_replay_fails_closed(tmp_path, run):
    initialise()
    path = tmp_path / "input.fit"
    path.write_bytes(recording())
    assert run("files", path) == 0
    for field in ("samples=3", "samples=1"):
        with closing(Database.start()) as owner, owner.write() as db:
            db.execute(f"UPDATE metron.metron.detail_coverage SET {field}")
            db.execute("UPDATE metron.metron.activity_sample SET distance_m=1")
        assert run("files", path) == 1
    with closing(Database.start()) as owner:
        assert [r[3] for r in imports.items(owner)].count("queued") == 2
        with owner.read() as db:
            assert db.execute("SELECT count(*) FROM metron.metron.activity").fetchone() == (1,)


def test_interruption_inside_processing(tmp_path, run, monkeypatch):
    initialise()
    path = tmp_path / "input.fit"
    path.write_bytes(recording())

    def interrupt(*args):
        raise OSError("sensitive")

    with monkeypatch.context() as patch:
        patch.setattr(imports, "_persist", interrupt)
        assert run("files", path) == 1
    with closing(Database.start()) as owner:
        (job,) = imports.items(owner)
        assert job[3] == "queued" and job[5]
        with owner.read() as db:
            assert not db.execute("SELECT * FROM metron.metron.activity").fetchall()
    path.unlink()
    assert run("resume", job[-1]) == 0
    assert not verify()


def test_unselected_and_stale_decision(tmp_path, run, monkeypatch):
    initialise()
    path = tmp_path / "one.fit"
    path.write_bytes(recording())
    assert run("files", path) == 0
    with closing(Database.start()) as owner:
        with owner.write() as db:
            db.execute("DELETE FROM metron.metron.activity_selection")
        assert run("review") == 1
        assert not list(imports.preview(owner))
        replay = imports.begin(owner, 1)
        imports.run(owner, replay, {0: path})
        assert "no_current_selection" in next(imports.preview(owner))
        batch = imports.begin(owner, 1)
        (item,) = imports.items(owner, batch)
        owner.ingest(Export(item[2], "fit"), BytesIO(recording()))
        decode = imports.details.decode

        def interleaved(data):
            with owner.write() as db:
                db.execute(
                    """UPDATE metron.metron.import_item SET state='identity_review'
                    WHERE item_id=?""",
                    [item[0]],
                )
            return decode(data)

        with monkeypatch.context() as patch:
            patch.setattr(imports.details, "decode", interleaved)
            with pytest.raises(imports.ImportProblem, match="stale_item"):
                imports.process(owner, item[0])
        with pytest.raises(imports.ImportProblem, match="stale_decision"):
            imports.process(owner, item[0], new=True)


def test_changed_input_and_empty_directory(tmp_path, run, monkeypatch):
    initialise()
    folder = tmp_path / "incoming"
    folder.mkdir()
    assert run("directory", folder) == 1
    path = folder / "changing.fit"
    path.write_bytes(recording())
    with monkeypatch.context() as patch:
        import os
        from types import SimpleNamespace

        fstat = os.fstat

        def before_growth(fd):
            info = fstat(fd)
            return SimpleNamespace(st_size=info.st_size - 1, st_mode=info.st_mode)

        patch.setattr(imports.os, "fstat", before_growth)
        with pytest.raises(imports.mapping.MappingError, match="changed_input"):
            imports._input(path)


def test_classification_dry_run_and_new_import(tmp_path, monkeypatch, run, capsys):
    original_plan = schema.scripts()
    previous = tmp_path / "previous.fit"
    previous.write_bytes(recording())
    with monkeypatch.context() as old_schema:
        old_schema.setattr(schema, "scripts", lambda: original_plan[:14])
        initialise()
        with closing(Database.start()) as owner:
            batch = imports.begin(owner, 1)
            imports.run(owner, batch, {0: previous})
    migrate()

    def statements():
        with closing(Database.start()) as owner, owner.read() as db:
            return db.execute("""
                SELECT activity_id,selection_no,payload
                    FROM metron.metron.workout_classification
            """).fetchall()

    report = tmp_path / "review.csv"
    monkeypatch.setattr(
        sys, "argv", ["metron", "classify", "backfill", "--dry-run", "--report", str(report)]
    )
    assert cli.main() == 0
    assert "examined=1" in capsys.readouterr().out
    assert len(report.read_text().splitlines()) == 2
    assert not statements()
    latest = tmp_path / "latest.fit"
    latest.write_bytes(recording(12, start_time=1000001000))
    assert run("files", latest) == 2
    with closing(Database.start()) as owner:
        pending = next(row[0] for row in imports.items(owner) if row[3] == "identity_review")
    assert run("resolve", pending, "--new-recording") == 0
    (saved,) = statements()
    assert saved[1] == 1 and '"status":"unclassified"' in saved[2]
    assert run("files", latest) == 0
    assert statements() == [saved]
