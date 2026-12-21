from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from threading import Barrier, Event
from unittest.mock import Mock
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import duckdb
import pytest

from metron.config import data_dir
from metron.ingestion.garmin import fit
from metron.ingestion.garmin.mapping import MappingError
from metron.persistence import activities
from metron.persistence.archive import ArchiveError
from metron.persistence.database import Database
from metron.persistence.manifest import Export
from metron.persistence.store import initialise
from metron.persistence.verify import verify

sdk = pytest.importorskip("garmin_fit_sdk")


def recording(times: int = 1) -> bytes:
    encoder = sdk.Encoder()
    for _ in range(times):
        encoder.write_mesg(
            dict(
                mesg_num=18,
                start_time=1000000000,
                sport="running",
                sub_sport="treadmill",
                total_distance=1234.56,
                total_timer_time=300.125,
                total_elapsed_time=320.25,
                avg_cadence=82,
                avg_fractional_cadence=0.5,
                max_cadence=90,
                avg_heart_rate=255,
                workout_rpe=50,
            )
        )
    return bytes(encoder.close())


def wrap(data: bytes, *names: str) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as z:
        for name in names:
            z.writestr(name, data)
    return output.getvalue()


def test_archive_restart_rewrap_and_conflicts() -> None:
    initialise()
    data = recording()
    with closing(Database.start()) as db:
        first = db.ingest(Export(uuid4(), "zip", "007"), BytesIO(wrap(data, "dir/", "dir/a.fit")))
    with closing(Database.start()) as db:
        result = db.process_summary(first.artifact_id)
        row = result.summary
        assert row.indoor and row.avg_cadence_steps_min == 165
        assert row.avg_hr_bpm is None and row.max_cadence_steps_min is None
        assert (row.distance_m, row.timer_duration_s, row.elapsed_duration_s) == (
            1234.56,
            300.125,
            320.25,
        )
        assert row.moving_duration_s is None and row.workout_rpe_raw == 50
    with closing(Database.start()) as db:
        assert db.summaries(result.activity_id) == [result]
        assert db.process_summary(first.artifact_id) == result
        for request, payload in [
            (Export(uuid4(), "zip"), wrap(data, "b.fit")),
            (Export(uuid4(), "fit"), data),
        ]:
            again = db.ingest(request, BytesIO(payload))
            other = db.process_summary(again.artifact_id)
            assert other.revision_id == result.revision_id and other.summary == row
            assert db.process_summary(again.artifact_id) == other
        assert len(db.summaries(result.activity_id)) == 3
        for payload, code in [(data, "identity_conflict"), (different(), "identity_review")]:
            item = db.ingest(Export(uuid4(), "fit", "008"), BytesIO(payload))
            with pytest.raises(MappingError, match=code):
                db.process_summary(item.artifact_id)
        with pytest.raises(MappingError, match="unknown_artifact"):
            db.process_summary(uuid4())
    assert not verify()


def different() -> bytes:
    encoder = sdk.Encoder()
    encoder.write_mesg(dict(mesg_num=18, start_time=1000000001, sport="running"))
    return bytes(encoder.close())


@pytest.mark.parametrize(
    ("names", "reason"),
    [
        (("../a.fit",), "unsafe_entry"),
        (("a.zip",), "unsupported_entry"),
        (("a.fit", "b.fit"), "ambiguous_fit"),
        (tuple(f"{i}/" for i in range(33)), "too_many_entries"),
    ],
)
def test_reject_unsafe_zip(names: tuple[str, ...], reason: str) -> None:
    with pytest.raises(MappingError, match=reason):
        fit.member(wrap(b"x", *names), "zip")


def test_decoder_and_container_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    data = recording()
    corrupt = bytearray(data)
    corrupt[-1] ^= 1
    with pytest.raises(MappingError, match="fit_integrity"):
        fit.decode(bytes(corrupt))
    with pytest.raises(MappingError, match="session_count"):
        fit.decode(recording(2))
    for fmt, reason in [("json", "unsupported_format"), ("zip", "invalid_zip")]:
        with pytest.raises(MappingError, match=reason):
            fit.member(data, fmt)
    with monkeypatch.context() as patch:
        patch.setattr(fit, "MAX_BYTES", len(data) - 1)
        with pytest.raises(MappingError, match="unsafe_entry"):
            fit.member(wrap(data, "a.fit"), "zip")
    zipped = wrap(data, "a.fit")
    monkeypatch.setattr(ZipFile, "open", Mock(return_value=BytesIO(b"x")))
    with pytest.raises(MappingError, match="invalid_size"):
        fit.member(zipped, "zip")
    monkeypatch.setattr(sdk.Decoder, "read", Mock(side_effect=[({}, ["private"]), ValueError()]))
    for _ in range(2):
        with pytest.raises(MappingError, match="decode_failed"):
            fit.decode(data)


def test_failures_keep_manifest_and_rollback(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    with closing(Database.start()) as db:
        source = db.ingest(Export(uuid4(), "fit"), BytesIO(recording()))
        bad = db.ingest(Export(uuid4(), "fit"), BytesIO(b"broken"))
        with pytest.raises(MappingError, match="invalid_fit"):
            db.process_summary(bad.artifact_id)
        with monkeypatch.context() as patch:
            patch.setattr(activities, "_record", Mock(side_effect=duckdb.Error()))
            with pytest.raises(duckdb.Error):
                db.process_summary(source.artifact_id)
        with db.read() as cursor:
            for table in ("activity", "source_revision", "activity_summary"):
                assert cursor.execute(f"SELECT count(*) FROM metron.metron.{table}").fetchone() == (
                    0,
                )
            assert cursor.execute(
                "SELECT status,error_code FROM metron.metron.processing_run"
            ).fetchall() == [("failed", "invalid_fit")]
            assert cursor.execute(
                "SELECT count(*) FROM metron.metron.ingestion_run WHERE status='succeeded'"
            ).fetchone() == (2,)
        db.process_summary(source.artifact_id)
        target = data_dir() / source.receipt.relative_path
        original = target.read_bytes()
        for payload, reason in [
            (b"x", "size_mismatch"),
            (bytes(len(original)), "content_mismatch"),
        ]:
            target.chmod(0o600)
            target.write_bytes(payload)
            target.chmod(0o400)
            with pytest.raises(ArchiveError, match=reason):
                db.process_summary(source.artifact_id)
        target.unlink()
        with pytest.raises(ArchiveError, match="unreadable_object"):
            db.process_summary(source.artifact_id)
    assert verify() == {"missing": 1, "unverified_member": 1}


def test_concurrent_retry_shutdown_and_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    barrier = Barrier(3, timeout=8)
    release = Event()
    decode = fit.decode

    def wait(data: bytes):
        barrier.wait()
        assert release.wait(8)
        return decode(data)

    monkeypatch.setattr(fit, "decode", wait)
    with closing(Database.start()) as db, ThreadPoolExecutor(3) as pool:
        source = db.ingest(Export(uuid4(), "fit"), BytesIO(recording()))
        tasks = [pool.submit(db.process_summary, source.artifact_id) for _ in range(2)]
        barrier.wait()
        with db.write() as cursor:
            cursor.execute("SELECT 1")
        stopping = pool.submit(db.close)
        with db._state:
            assert db._state.wait_for(lambda: db._reason is not None, timeout=3)
        assert not stopping.done()
        release.set()
        assert tasks[0].result() == tasks[1].result()
        stopping.result()
    assert not verify()
    with closing(Database.start()) as db:
        with db.write() as cursor:
            cursor.execute("DELETE FROM metron.metron.activity_summary")
        monkeypatch.setattr(fit, "decode", decode)
        with pytest.raises(MappingError, match="missing_summary"):
            db.process_summary(source.artifact_id)
        with db.write() as cursor:
            selected = cursor.execute("SELECT * FROM metron.metron.activity_selection").fetchall()[
                0
            ]
            cursor.execute("DELETE FROM metron.metron.activity_selection")
        with db.write() as cursor:
            cursor.execute(
                "UPDATE metron.metron.processing_run SET member_index=5 WHERE status='succeeded'"
            )
        with db.write() as cursor:
            cursor.execute(
                "INSERT INTO metron.metron.activity_selection VALUES (?,?,?,?,?)", selected
            )
    assert verify() == {"invalid_processing": 1, "invalid_member": 1, "invalid_selection": 1}
