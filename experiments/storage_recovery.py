"""Disposable snapshot alternatives. Never write to the athlete's stores."""

import hashlib
import os
import shutil
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter

from experiments.storage_study import compare, connect, report, require
from metron.ingestion.garmin import details
from metron.persistence import activities, backup, imports, schema, store
from metron.persistence.archive import object_path
from metron.persistence.verify import audit

# FK order. Fail closed if the schema has moved on.
KEEP = """schema_migration raw_object ingestion_run source_artifact activity source_revision
processing_run activity_summary activity_selection import_batch import_item identity_decision
source_identity garmin_account api_batch api_attempt api_member api_item connect_observation
connect_selection backfill_job backfill_window backfill_attempt import_status_event
history_plan history_job history_reservation
sync_run sync_job sync_coverage sync_member activity_annotation
performance_result performance_revision zone_revision zone_preview_cache
logical_session_revision load_hr_profile workout_classification training_insight_review
garmin_hr_observation race_discovery indoor_pace_revision
baseline_snapshot baseline_comparison assessment_revision""".split()
REBUILD = "activity_lap activity_sample timer_event detail_coverage processing_issue".split()


def size(folder):
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def incremental(root, files):
    pool = root.parent / "pool"
    pool.mkdir()
    # Simulate a previous raw checkpoint and a later superset. No hard links.
    for part in (files[: len(files) // 2], files):
        start = perf_counter()
        added = 0
        for relative, checksum in part:
            target = pool / checksum
            if not target.exists():
                shutil.copy(root / relative, target)
                added += target.stat().st_size
            with target.open("rb") as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == checksum)
        report("raw_pool", len(part), "added", added, "seconds", round(perf_counter() - start, 3))
    return pool


def recover_raw(target, pool, files):
    for relative, checksum in files:
        require(
            Path(relative) == object_path(checksum) and len(checksum) == 64 and checksum.isalnum()
        )
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(pool / checksum, path)


def extract(root, folder):
    folder.mkdir()
    with closing(connect(root / store.DATABASE)) as db:
        schema.validate(db)
        names = {
            t[0]
            for t in db.execute(
                "SELECT table_name FROM duckdb_tables() WHERE schema_name='metron'"
            ).fetchall()
        }
        require(names == set(KEEP + REBUILD))
        for table in KEEP:
            db.execute(
                f"COPY metron.metron.{table} TO ? (FORMAT PARQUET,COMPRESSION ZSTD)",
                [str(folder / (table + ".parquet"))],
            )
        return db.execute("""SELECT relative_path,sha256 FROM metron.metron.raw_object
            ORDER BY archived_at,sha256""").fetchall()


def rebuild(root, folder, pool):
    root.mkdir()
    with closing(connect(root / store.DATABASE)) as db:
        schema.upgrade(db, adopt=True)
        db.begin()
        db.execute("DELETE FROM metron.metron.schema_migration")
        for table in KEEP:
            db.execute(
                f"INSERT INTO metron.metron.{table} SELECT * FROM read_parquet(?)",
                [str(folder / (table + ".parquet"))],
            )
        # The disposable fixture has contiguous history. Advance the generator as well.
        n = db.execute("SELECT max(event_no) FROM metron.metron.import_status_event").fetchall()[0][
            0
        ]
        db.execute("SELECT nextval('metron.metron.event_sequence') FROM range(?)", [n]).fetchall()
        files = db.execute("SELECT relative_path,sha256 FROM metron.metron.raw_object").fetchall()
        recover_raw(root, pool, files)
        sources = db.execute("""SELECT processing_id,artifact_id FROM metron.metron.processing_run
            WHERE status='succeeded' ORDER BY processed_at""").fetchall()
        elapsed = []
        start = perf_counter()
        for pid, artifact in sources:
            tick = perf_counter()
            record = details.decode(activities.artifact(db, artifact).member(root).data)
            elapsed.append(perf_counter() - tick)
            require(not imports._persist(db, pid, record))
        db.commit()
        report(
            "records",
            len(elapsed),
            "first_ms",
            round(elapsed[0] * 1000, 2),
            "decode_s",
            round(sum(elapsed), 3),
            "decode_and_insert_s",
            round(perf_counter() - start, 3),
        )
        db.execute("CHECKPOINT")
        schema.validate(db)
        require(not audit(root, db))


def recovery(root):
    work = root.parent
    os.environ["METRON_DATA_DIR"] = str(root)
    start = perf_counter()
    full = backup.backup()
    report("full_bytes", size(full), "create_s", round(perf_counter() - start, 3))
    start = perf_counter()
    backup.restore(full, work / "independent")
    report("full_restore_s", round(perf_counter() - start, 3))
    folder = work / "essential"
    start = perf_counter()
    files = extract(root, folder)
    report("essential_metadata", size(folder), "export_s", round(perf_counter() - start, 3))
    pool = incremental(root, files)
    start = perf_counter()
    delta = work / "delta"
    delta.mkdir()
    shutil.copy(root / store.DATABASE, delta / store.DATABASE)
    recover_raw(delta, pool, files)
    backup._audit(delta)
    report("pool_restore_s", round(perf_counter() - start, 3))
    start = perf_counter()
    rebuilt = work / "rebuilt"
    rebuild(rebuilt, folder, pool)
    report("rebuild_s", round(perf_counter() - start, 3), "restored_bytes", size(rebuilt))
    with closing(connect(rebuilt / store.DATABASE)) as db:
        path = str(root / store.DATABASE).replace("'", "''")
        db.execute(f"ATTACH '{path}' AS baseline (READ_ONLY)")
        for name in KEEP + REBUILD:
            compare(db, f"FROM metron.metron.{name}", f"FROM baseline.metron.{name}")
        actual = db.execute("SELECT nextval('metron.metron.event_sequence')").fetchall()[0][0]
        require(
            actual
            == 1
            + db.execute(
                "SELECT max(event_no) FROM baseline.metron.import_status_event"
            ).fetchall()[0][0]
        )
    report("all_tables_verified", len(KEEP + REBUILD))


def scale_schema(root):
    """Expand every populated v6 table in a throwaway database, never a usable store."""
    from experiments.storage_study import allocation

    replica_dir = root.parent / "replica"
    replica_dir.mkdir(mode=0o700)
    path = replica_dir / store.DATABASE
    shutil.copy(root / store.DATABASE, path)
    with closing(connect(path)) as db:
        schema.validate(db)
        source = str(root / store.DATABASE).replace("'", "''")
        db.execute(f"ATTACH '{source}' AS seed (READ_ONLY)")
        report("25", allocation(db, path))
        projections = {}
        for table in KEEP + REBUILD:
            if table in ("schema_migration", "garmin_account"):
                continue
            columns = db.execute(f"DESCRIBE seed.metron.{table}").fetchall()
            expressions = []
            for name, typ, *_ in columns:
                if typ == "UUID" and name != "account_id":
                    # Same UUID maps the same way in every referencing table.
                    expr = f"md5({name}::VARCHAR || ':' || r::VARCHAR)::UUID"
                elif name in ("sha256", "fit_sha256"):
                    expr = f"sha256({name} || r::VARCHAR)"
                elif name in ("relative_path", "external_id", "external_activity_id"):
                    expr = f"{name} || lpad(r::VARCHAR,2,'0')"
                elif name == "event_no":
                    expr = "event_no+r*1000000"
                elif typ == "DATE":
                    expr = f"{name}+r*28"
                elif typ == "TIMESTAMP WITH TIME ZONE":
                    expr = f"{name}+r*INTERVAL '28 days'"
                else:
                    expr = name
                expressions.append(expr)
            projections[table] = ",".join(expressions)
        for replica in range(1, 40):
            db.begin()
            for table, fields in projections.items():
                db.execute(
                    f"""INSERT INTO metron.metron.{table}
                    SELECT {fields} FROM seed.metron.{table} CROSS JOIN (SELECT ? AS r)""",
                    [replica],
                )
            db.commit()
            db.execute("CHECKPOINT")
            if replica in (3, 19, 21, 39):
                report((replica + 1) * 25, allocation(db, path))
        for table in projections:
            require(
                db.execute(f"""SELECT (SELECT count(*) FROM metron.metron.{table})
                =40*(SELECT count(*) FROM seed.metron.{table})""").fetchall()
                == [(True,)]
            )
        report("scaled_tables", len(projections))


def compressed_snapshot(root):
    from compression import zstd

    source = root / store.DATABASE
    target = root.parent / "db.zst"
    start = perf_counter()
    with source.open("rb") as db, zstd.open(target, "wb") as out:
        shutil.copyfileobj(db, out)
    elapsed = perf_counter() - start
    start = perf_counter()
    restored = root.parent / "unpacked"
    restored.mkdir()
    with zstd.open(target, "rb") as stream, (restored / store.DATABASE).open("xb") as out:
        shutil.copyfileobj(stream, out)
    shutil.copytree(root / "raw", restored / "raw")
    backup._audit(restored)
    with source.open("rb") as a, (restored / store.DATABASE).open("rb") as b:
        require(
            hashlib.file_digest(a, "sha256").digest() == hashlib.file_digest(b, "sha256").digest()
        )
    report(
        "compressed_db",
        target.stat().st_size,
        "raw",
        size(root / "raw"),
        "compress_s",
        round(elapsed, 3),
        "unpack_verify_s",
        round(perf_counter() - start, 3),
    )


def lazy(root):
    """Compare the exact same real stream using indexed samples and decode on read."""
    with closing(connect(root / store.DATABASE)) as db:
        sources = db.execute("""SELECT processing_id,artifact_id FROM metron.metron.processing_run
            WHERE status='succeeded' ORDER BY processed_at""").fetchall()
        reads = []
        decodes = []
        for pid, artifact in sources:
            tick = perf_counter()
            stored = db.execute(
                """SELECT * EXCLUDE(processing_id) FROM metron.metron.activity_sample
                WHERE processing_id=? ORDER BY seq""",
                [pid],
            ).fetchall()
            reads.append(perf_counter() - tick)
            tick = perf_counter()
            record = details.decode(activities.artifact(db, artifact).member(root).data)
            decodes.append(perf_counter() - tick)
            require(record.samples == stored)
        report(
            "matched",
            len(sources),
            "sql_median_ms",
            round(1000 * median(reads), 2),
            "fit_median_ms",
            round(1000 * median(decodes), 2),
            "total_decode_s",
            round(sum(decodes), 3),
        )
