from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import timedelta
from io import BytesIO
from threading import Barrier, Event
from uuid import uuid4

import duckdb
import pytest

from metron.persistence import manifest
from metron.persistence.database import Database
from metron.persistence.manifest import Export, ManifestError
from metron.persistence.store import StorageError, initialise
from metron.persistence.verify import verify


def test_four_attempts_and_lost_acknowledgement() -> None:
    initialise()
    request = Export(uuid4(), "zip", "0007")
    with closing(Database.start()) as owner:
        first = owner.ingest(request, BytesIO(b"X"))
        with owner.read() as db:
            original = db.execute("SELECT * FROM metron.metron.raw_object").fetchall()
            assert original[0][-1].utcoffset() == timedelta()
    with closing(Database.start()) as owner:
        assert owner.ingest(request, BytesIO(b"X")) == first
        repeat = owner.ingest(Export(uuid4(), "zip"), BytesIO(b"X"))
        assert repeat.object_id == first.object_id and repeat.artifact_id != first.artifact_id
        assert repeat.receipt.outcome == "reused"
        with owner.read() as db:
            assert db.execute("SELECT * FROM metron.metron.raw_object").fetchall() == original
        changed = owner.ingest(Export(uuid4(), "zip"), BytesIO(b"Y"))
        assert changed.object_id != first.object_id
        failed = Export(uuid4(), "zip", expected_size=2)
        with pytest.raises(ManifestError, match="invalid_payload"):
            owner.ingest(failed, BytesIO(b"Z"))
        with owner.read() as db:
            assert db.execute("""SELECT status,error_code,count(*) FROM metron.metron.ingestion_run
                GROUP BY ALL ORDER BY status""").fetchall() == [
                ("failed", "invalid_payload", 1),
                ("succeeded", None, 3),
            ]
            assert db.execute("""SELECT external_activity_id FROM metron.metron.source_artifact
                ORDER BY 1 NULLS LAST""").fetchall() == [("0007",), (None,), (None,)]
            assert db.execute("SELECT count(*) FROM metron.metron.raw_object").fetchone() == (2,)
        for conflict, payload in [
            (request, b"other"),
            (failed, b"ZZ"),
            (Export(request.run_id, "zip", "0007", expected_size=99), b"X"),
        ]:
            with pytest.raises(ManifestError, match="run_conflict"):
                owner.ingest(conflict, BytesIO(payload))
        with pytest.raises(ManifestError, match="object_conflict"):
            owner.ingest(Export(uuid4(), "fit"), BytesIO(b"X"))
        with pytest.raises(ManifestError, match="invalid_export"):
            Export(uuid4(), "fit", "1e5")
        with pytest.raises(ManifestError, match="run_conflict"), owner.write() as db:
            manifest._finish(db, first.run_id)
        with pytest.raises(duckdb.ConstraintException), owner.write() as db:
            db.execute("UPDATE metron.metron.ingestion_run SET status='running'")
    assert not verify()


@pytest.mark.parametrize("fault", ["before", "after", "unresolved"])
def test_final_transaction_failure(fault: str, monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    request = Export(uuid4(), "fit")
    with closing(Database.start()) as owner:
        write = owner._write
        calls = 0

        @contextmanager
        def inject():
            nonlocal calls
            calls += 1
            if calls == 3 and fault == "unresolved":
                raise duckdb.Error("private")
            with write() as cursor:
                yield cursor
                if calls == 2 and fault != "after":
                    raise duckdb.Error("private")
            if calls == 2:
                raise duckdb.Error("lost acknowledgement")

        with monkeypatch.context() as patch:
            patch.setattr(owner, "_write", inject)
            if fault == "after":
                result = owner.ingest(request, BytesIO(b"X"))
                assert owner.ingest(request, BytesIO(b"X")) == result
            else:
                code = "outcome_unknown" if fault == "unresolved" else "manifest_failed"
                with pytest.raises(ManifestError, match=code):
                    owner.ingest(request, BytesIO(b"X"))
    if fault == "after":
        assert not verify()
    else:
        issues = verify()
        assert issues["unregistered"] == 1
        assert issues["invalid_run"] == int(fault == "unresolved")
        with closing(Database.start()) as owner:
            retry = owner.ingest(Export(uuid4(), "fit"), BytesIO(b"X"))
            assert retry.receipt.outcome == "reused"
        assert not verify()["unregistered"]


def test_concurrent_imports_and_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    published = Barrier(3, timeout=5)
    resume = Event()
    install = manifest.install

    def pause(*args, **kwargs):
        receipt = install(*args, **kwargs)
        published.wait()
        assert resume.wait(5)
        return receipt

    monkeypatch.setattr(manifest, "install", pause)
    with closing(Database.start()) as owner, ThreadPoolExecutor(3) as pool:
        tasks = [
            pool.submit(owner.ingest, Export(uuid4(), "fit"), BytesIO(b"shared")) for _ in range(2)
        ]
        published.wait()
        with pytest.raises(StorageError, match="in_use"):
            verify()
        stop = pool.submit(owner.close)
        with owner._state:
            assert owner._state.wait_for(lambda: owner._reason is not None, timeout=3)
        assert not stop.done()
        resume.set()
        assert len({t.result(timeout=5).object_id for t in tasks}) == 1
        stop.result(timeout=5)
    assert not verify()


def test_no_false_success_on_insert_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    with closing(Database.start()) as owner:
        first = owner.ingest(Export(uuid4(), "fit"), BytesIO(b"X"))
        # A genuine primary-key failure after the run update must roll it back.
        monkeypatch.setattr(manifest, "uuid4", lambda: first.artifact_id)
        with pytest.raises(ManifestError, match="manifest_failed"):
            owner.ingest(Export(uuid4(), "fit"), BytesIO(b"X"))
        with owner.read() as db:
            assert db.execute(
                "SELECT status FROM metron.metron.ingestion_run ORDER BY status"
            ).fetchall() == [("failed",), ("succeeded",)]

        def unavailable():
            raise duckdb.Error("private")

        monkeypatch.setattr(owner, "_write", unavailable)
        with pytest.raises(ManifestError, match="outcome_unknown"):
            owner.ingest(Export(uuid4(), "fit"), BytesIO(b"new"))
    assert not verify()
