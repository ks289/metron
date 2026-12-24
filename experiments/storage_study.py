"""Offline storage measurements. Emit only aggregate results from private scratch copies."""

import argparse
import os
import resource
import shutil
import sys
from contextlib import closing
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import duckdb

from metron.persistence import backup, store

SIZE = 1000
POINTS = (25, 100, 500, 1000)


def require(ok):
    if not ok:
        raise ValueError("study invariant failed")


def report(*args):
    print(*args, flush=True)


def connect(path):
    db = duckdb.connect(str(path), config={"threads": 2, "memory_limit": "1GB"})
    db.execute("SET TimeZone='UTC'")
    return db


def prepare(db, seed):
    # Local scratch path only. Read from a verified restore, never the live database.
    db.execute("ATTACH '" + str(seed).replace("'", "''") + "' AS original (READ_ONLY)")
    db.execute("""CREATE TEMP TABLE plan AS
        WITH seed AS (SELECT processing_id AS src, start_at_utc, distance_m,
          row_number() OVER (ORDER BY start_at_utc, processing_id)-1 AS i
          FROM original.metron.activity_summary)
        SELECT i+25*r AS n,src,md5(cast(i+25*r AS VARCHAR))::UUID AS processing_id,
           start_at_utc + r*INTERVAL '28 days' AS started, distance_m, r*INTERVAL '28 days' AS shift
        FROM seed CROSS JOIN range(40) t(r)""")
    require(db.execute("SELECT count(*) FROM plan").fetchall() == [(SIZE,)])
    db.execute("""CREATE TEMP VIEW expanded AS SELECT p.n,p.processing_id,s.seq,
        s.recorded_at+p.shift AS recorded_at,s.* EXCLUDE(processing_id,seq,recorded_at)
        FROM original.metron.activity_sample s JOIN plan p ON s.processing_id=p.src""")
    db.execute("""CREATE TEMP VIEW summary AS SELECT processing_id, started,distance_m FROM plan""")
    db.execute("""CREATE TEMP VIEW expected AS
        SELECT * EXCLUDE(n) FROM expanded ORDER BY n,seq""")


def allocation(db, path):
    _, _, block, blocks, used, free, *_ = db.execute(
        "SELECT * FROM pragma_database_size() WHERE database_name=current_database()"
    ).fetchall()[0]
    return path.stat().st_size, block, blocks, used, free


def compare(db, left, right):
    # Both multiplicity and nulls matter. Bind a bounded subset at a time.
    sql = f"""SELECT count(*) FROM (({left} EXCEPT ALL {right})
          UNION ALL ({right} EXCEPT ALL {left}))"""
    require(db.execute(sql).fetchall() == [(0,)])


def validate(db):
    # Check every key and value without building millions of Python objects.
    compare(db, "FROM catalogue", "FROM summary")
    fields = [r[0] for r in db.execute("DESCRIBE expected").fetchall()]
    require(fields == [r[0] for r in db.execute("DESCRIBE samples").fetchall()])
    diffs = " OR ".join(f"a.{f} IS DISTINCT FROM b.{f}" for f in fields)
    for start in range(0, SIZE, 100):
        result = db.execute(
            f"""WITH ids AS
            (SELECT processing_id FROM plan WHERE n>=? AND n<?),
            a AS (SELECT * FROM samples JOIN ids USING(processing_id)),
            b AS (SELECT * EXCLUDE(n) FROM expanded WHERE n>=? AND n<?)
            SELECT count(*) FROM a FULL JOIN b USING(processing_id,seq) WHERE {diffs}""",
            [start, start + 100, start, start + 100],
        ).fetchall()
        require(result == [(0,)])
    require(
        db.execute("SELECT count(*) FROM samples").fetchall()
        == db.execute("SELECT count(*) FROM expanded").fetchall()
    )


def measure(db, sql):
    times = []
    result = None
    for _ in range(4):
        start = perf_counter()
        result = db.execute(sql).fetchall()
        times.append((perf_counter() - start) * 1000)
    return result, round(median(times[1:]), 2)


def queries(db):
    timings = {}
    for name, sql in WORKLOADS.items():
        observed, ms = measure(db, sql)
        # Compare the actual aggregate results, not only result cardinality.
        expected = db.execute(
            sql.replace("samples", "expected").replace("catalogue", "summary")
        ).fetchall()
        require(observed == expected)
        timings[name] = ms
    report("median_ms", timings)


WORKLOADS = {
    "detail": """SELECT * FROM samples WHERE processing_id=
        (SELECT processing_id FROM plan WHERE n=501) ORDER BY seq""",
    "weekly": """SELECT date_trunc('week',started) AS week_start,
        sum(distance_m::DECIMAL(16,4)) FROM catalogue GROUP BY ALL ORDER BY 1""",
    "hr": """WITH spans AS (SELECT recorded_at,hr_bpm,
        epoch(lead(recorded_at) OVER (PARTITION BY processing_id ORDER BY seq)-recorded_at) AS dt
        FROM samples WHERE recorded_at >= (SELECT max(started)-INTERVAL '1 year' FROM catalogue))
        SELECT floor(hr_bpm/10),sum(dt) FROM spans
        WHERE hr_bpm IS NOT NULL AND dt BETWEEN 1 AND 5 GROUP BY ALL ORDER BY 1""",
    "speed_hr": """SELECT date_trunc('month',recorded_at) AS m, floor(hr_bpm/10),
        sum(speed_m_s::DECIMAL(12,5)), count(*) FROM samples
        WHERE speed_m_s>0 AND hr_bpm IS NOT NULL GROUP BY ALL ORDER BY 1,2""",
    "rolling": """WITH spans AS (SELECT processing_id,recorded_at,
        first_value(recorded_at) OVER (PARTITION BY processing_id ORDER BY distance_m
        RANGE BETWEEN 5000 FOLLOWING AND UNBOUNDED FOLLOWING) AS finish
        FROM samples WHERE recorded_at IS NOT NULL AND distance_m IS NOT NULL)
        SELECT processing_id,min(epoch(finish-recorded_at)) FROM spans
        WHERE finish>recorded_at GROUP BY ALL ORDER BY 1""",
    "scan": """SELECT count(*),sum(hr_bpm),sum(power_w::BIGINT) FROM samples""",
}


def native(db, path, batch, keys, frequent):
    # The FK target and the sample PK match v6. Isolate the cost from unrelated tables.
    db.execute("""CREATE TABLE catalogue(processing_id UUID PRIMARY KEY,started TIMESTAMPTZ,
               distance_m DOUBLE)""")
    db.execute("INSERT INTO catalogue SELECT * FROM summary")
    columns = ", ".join(
        f"{name} {typ}" for name, typ, *_ in db.execute("DESCRIBE expected").fetchall()
    )
    if keys != "plain":
        columns += ",PRIMARY KEY(processing_id,seq)"
    if keys == "both":
        columns += ",FOREIGN KEY(processing_id) REFERENCES catalogue(processing_id)"
    db.execute(f"CREATE TABLE samples({columns})")
    db.execute("CHECKPOINT")
    report("baseline", allocation(db, path))
    elapsed = 0
    for start in range(0, SIZE, batch):
        clock = perf_counter()
        end = start + batch
        db.execute(
            """INSERT INTO samples SELECT * EXCLUDE(n) FROM expanded
            WHERE n>=? AND n<? ORDER BY n,seq""",
            [start, end],
        )
        if frequent or end in POINTS:
            db.execute("CHECKPOINT")
        elapsed += perf_counter() - clock
        if end in POINTS:
            report(end, "allocation", allocation(db, path), "write_s", round(elapsed, 3))
    report(
        "compression",
        db.execute("""SELECT column_name,string_agg(distinct compression,',')
        FROM pragma_storage_info('samples') WHERE segment_type!='VALIDITY'
        GROUP BY column_name ORDER BY column_name""").fetchall(),
    )
    if batch in (25, 1000) and not frequent:
        queries(db)
    validate(db)


def parquet(db, path, mode):
    hybrid = mode == "hybrid"
    codec = "zstd" if hybrid else mode
    clock = perf_counter()
    if hybrid:
        db.execute("CREATE TABLE catalogue AS FROM summary")
        db.execute("ALTER TABLE catalogue ADD PRIMARY KEY(processing_id)")
        db.execute("CHECKPOINT")
    else:
        db.execute(
            f"COPY summary TO ? (FORMAT PARQUET,COMPRESSION {codec})",
            [str(path.parent / "catalogue.parquet")],
        )
        db.read_parquet(str(path.parent / "catalogue.parquet")).create_view("catalogue")
    target = path.parent / "samples.parquet"
    db.execute(f"COPY expected TO ? (FORMAT PARQUET,COMPRESSION {codec})", [str(target)])
    report(
        "samples_bytes",
        target.stat().st_size,
        "catalogue_bytes",
        (path if hybrid else path.parent / "catalogue.parquet").stat().st_size,
        "write_s",
        round(perf_counter() - clock, 3),
    )
    db.read_parquet(str(target)).create_view("samples")
    queries(db)
    validate(db)


def study(work, mode):
    snapshots = sorted((Path.home() / "metron-data" / "backups").glob("*_*"))
    require(snapshots)
    root = work / "seed"
    clock = perf_counter()
    backup.restore(snapshots[0], root)
    report("restore_s", round(perf_counter() - clock, 3))
    with closing(store.open_existing(root / store.DATABASE, read_only=True)) as db:
        require(
            db.execute("SELECT count(*) FROM metron.metron.activity_sample").fetchall()
            == [(64869,)]
        )
    # Upgrade only the scratch copy when replaying the original v6 fixture.
    from metron.persistence import schema

    with closing(store.open_existing(root / store.DATABASE)) as db:
        schema.upgrade(db)
    if mode == "lazy":
        from experiments.storage_recovery import lazy

        lazy(root)
        return
    if mode == "schema":
        from experiments.storage_recovery import compressed_snapshot, scale_schema

        compressed_snapshot(root)
        scale_schema(root)
        return
    if mode == "recovery":
        from experiments.storage_recovery import recovery

        recovery(root)
        return
    path = work / "panel.duckdb"
    with closing(connect(path)) as db:
        prepare(db, root / store.DATABASE)
        if mode in ("zstd", "snappy", "uncompressed", "hybrid"):
            parquet(db, path, mode)
        else:
            keys, batch, cadence = mode.split("-")
            require(keys in ("both", "plain", "pk") and int(batch) in (1, 25, 1000))
            native(db, path, int(batch), keys, cadence == "each")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("mode")
    args = parser.parse_args()
    try:
        with TemporaryDirectory() as scratch:
            base = Path(scratch).resolve()
            require(shutil.disk_usage(base).free > 4 * 1024**3)
            study(base, args.mode)
            usage = resource.getrusage(resource.RUSAGE_SELF)
            report(
                "verified",
                args.mode,
                "peak_rss_MiB",
                round(usage.ru_maxrss / (1024**2 if sys.platform == "darwin" else 1024)),
            )
    except Exception as exc:
        import traceback

        report(
            "failed",
            type(exc).__name__,
            [f.lineno for f in traceback.extract_tb(exc.__traceback__)],
        )
        sys.exit(1)
