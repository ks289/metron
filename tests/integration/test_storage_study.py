import os
from contextlib import closing
from datetime import timedelta

import pytest
from experiments import storage_recovery, storage_study
from tests.integration.test_backfill import FIRST, LAST
from tests.integration.test_backfill import feed as feed

from metron.persistence import backfill, store
from metron.persistence.database import Database


@pytest.fixture
def source(feed):
    feed["ids"] = {i: FIRST + timedelta(days=i) for i in range(1, 26)}
    with closing(Database.start()) as owner:
        job = backfill.create(owner, FIRST, LAST)
        assert backfill.execute(owner, job, confirmed=True, stop_after=None, retry=False) == 0
    previous = os.umask(0o077)
    try:
        yield store.storage_root()
    finally:
        os.umask(previous)


def test_storage_roundtrips(source, tmp_path, capsys):
    for mode in ("both", "zstd", "hybrid"):
        path = tmp_path / (mode + ".duckdb")
        with closing(storage_study.connect(path)) as db:
            storage_study.prepare(db, source / store.DATABASE)
            if mode == "both":
                storage_study.native(db, path, 25, mode, False)
            else:
                storage_study.parquet(db, path, mode)
    assert capsys.readouterr().out.count("median_ms") == 3


def test_offline_reconstruction(source, capsys):
    storage_recovery.scale_schema(source)
    storage_recovery.compressed_snapshot(source)
    storage_recovery.lazy(source)
    storage_recovery.recovery(source)
    output = capsys.readouterr().out
    total_tables = len(storage_recovery.KEEP) + len(storage_recovery.REBUILD)
    assert f"scaled_tables {total_tables - 2}" in output
    assert "matched 25" in output and f"all_tables_verified {total_tables}" in output


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE samples SET hr=0",
        "UPDATE samples SET seq=1",
        "INSERT INTO samples FROM samples",
        "UPDATE catalogue SET processing_id=2",
    ],
    ids=["null-to-zero", "shifted-sequence", "duplicate", "wrong-id"],
)
def test_reject_drift(change):
    with closing(storage_study.connect(":memory:")) as db:
        db.execute("""CREATE TABLE plan AS SELECT 0 n,1 processing_id;
            CREATE TABLE summary AS FROM plan;
            CREATE TABLE catalogue AS FROM summary;
            CREATE TABLE expanded AS SELECT *,0 seq,NULL::INTEGER hr FROM plan;
            CREATE VIEW expected AS SELECT * EXCLUDE(n) FROM expanded;
            CREATE TABLE samples AS FROM expected""")
        storage_study.validate(db)
        db.execute(change)
        with pytest.raises(ValueError, match="invariant"):
            storage_study.validate(db)
