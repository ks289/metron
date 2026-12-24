"""Independent offline Gate B checks on a fresh restore. Aggregate output only."""

import math
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from metron.persistence import activities, backfill, backup, full_history, garmin, history
from metron.persistence.database import Database
from metron.persistence.requests import Resources
from metron.persistence.verify import audit


def check(ok):
    if not ok:
        raise ValueError("history mismatch")


def independent(data):
    import fitdecode

    counts = Counter()
    times = None
    with fitdecode.FitReader(BytesIO(data), check_crc=fitdecode.CrcCheck.RAISE) as reader:
        for msg in reader:
            if not isinstance(msg, fitdecode.FitDataMessage):
                continue
            counts[msg.name] += 1
            if msg.name == "event" and msg.get_value("event") == "timer":
                counts["timer"] += 1
            if msg.name == "session":
                times = tuple(
                    msg.get_value(k)
                    for k in ("total_distance", "total_timer_time", "total_elapsed_time")
                )
    check(counts["session"] == 1)
    return times, (counts["record"], counts["lap"], counts["timer"])


def reconcile(root, db):
    rows = db.execute("""SELECT o.original_id,s.distance_m,s.timer_duration_s,s.elapsed_duration_s,
        c.samples,c.laps,c.events,o.activity_id
        FROM metron.metron.connect_observation o
        JOIN metron.metron.activity_summary s USING(processing_id)
        JOIN metron.metron.detail_coverage c USING(processing_id)
        JOIN metron.metron.connect_selection cs USING(observation_id)
        JOIN (SELECT * FROM metron.metron.activity_selection QUALIFY row_number() OVER
        (PARTITION BY activity_id ORDER BY selection_no DESC)=1) sel
        ON sel.activity_id=cs.activity_id AND sel.selection_no=cs.selection_no
        AND o.processing_id=sel.processing_id""").fetchall()
    check(rows and len(rows) == len({r[-1] for r in rows}))
    check([(len(rows),)] == db.execute("SELECT count(*) FROM metron.metron.activity").fetchall())
    bodies = (activities.artifact(db, r[0]).member(root).data for r in rows)
    totals = [[], [], []]
    with ProcessPoolExecutor(max_workers=3) as pool:
        for row, (values, counts) in zip(
            rows, pool.map(independent, bodies, buffersize=6), strict=True
        ):
            check(row[4:7] == counts)
            for actual, stored, series in zip(values, row[1:4], totals, strict=True):
                check(
                    actual == stored
                    or (actual is not None and stored is not None and math.isclose(actual, stored))
                )
                if actual is not None:
                    series.append(actual)
    sums = db.execute("""SELECT sum(distance_m),sum(timer_duration_s),sum(elapsed_duration_s)
        FROM metron.metron.activity_summary JOIN (SELECT * FROM metron.metron.activity_selection
        QUALIFY row_number() OVER (PARTITION BY activity_id ORDER BY selection_no DESC)=1)
        USING(processing_id)""").fetchall()[0]
    check(
        all(
            math.isclose(math.fsum(series), value)
            for series, value in zip(totals, sums, strict=True)
        )
    )
    print(
        "independent selections",
        len(rows),
        "streams",
        tuple(sum(r[i] for r in rows) for i in (4, 5, 6)),
        flush=True,
    )


def repeat(owner, plan):
    # Exercise the actual duplicate decision with the archived second pass.
    with owner.read() as db:
        _, jobs = full_history.load(db, plan)
        parts = [p for j, _, _ in jobs for p in backfill.parts(db, j)]
        before = db.execute(
            "SELECT * FROM metron.metron.activity_selection ORDER BY ALL"
        ).fetchall()
    matched = 0
    for part in parts:
        window = garmin.load(owner, part.batch)
        r = Resources(owner, part.batch, window, offline=True)
        entries = garmin.discover(r, 2)
        repeat_batch = garmin.start(owner, window)
        items = garmin._plan_items(owner, repeat_batch, entries)
        with owner.write() as db:
            for external, entry in entries.items():
                item, _ = items[external]
                check(full_history.reuse(db, owner, entry, external, item))
                matched += 1
            history.capture(db, "api_item", repeat_batch)
            check(backfill._clean(db, repeat_batch))
    with owner.read() as db:
        check(
            before
            == db.execute("SELECT * FROM metron.metron.activity_selection ORDER BY ALL").fetchall()
        )
    print("matched on repeat", matched, flush=True)


def main():
    os.umask(0o077)
    os.environ.pop("METRON_GARMIN_API_KEY_FILE", None)
    started = perf_counter()
    snapshot = sorted((Path.home() / "metron-data" / "backups").glob("*_*"))[-1]
    with TemporaryDirectory() as temp:
        root = Path(temp).resolve() / "restore"
        backup.restore(snapshot, root)
        print("restored_s", round(perf_counter() - started, 1), flush=True)
        os.environ["METRON_DATA_DIR"] = str(root)
        from metron.persistence.store import migrate

        migrate()
        with closing(Database.start()) as owner:
            with owner.read() as db:
                plan = history.resolve(db, None, "history")
                if sys.argv[1] == "independent":
                    reconcile(root, db)
                    return
            check(full_history.verify(owner, plan, replay=True) == 0)
            print("replay_s", round(perf_counter() - started, 1), flush=True)
            repeat(owner, plan)
            with owner.read() as db:
                check(not audit(root, db))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        print(type(exc).__name__, [f.lineno for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
