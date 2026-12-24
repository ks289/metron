"""Bounded, isolated Garmin calibration. Replay is the default."""

import argparse
import os
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from uuid import uuid4

from metron.ingestion.garmin import connect, fit
from metron.ingestion.garmin.personal import SEARCH, PilotError, Window
from metron.persistence import activities, backfill, backup, garmin, history, schema, store
from metron.persistence.archive import read_verified
from metron.persistence.backfill import DAY
from metron.persistence.database import Database
from metron.persistence.requests import Budget, Resources
from metron.persistence.verify import audit

POLICY = "gate-a-v1/" + backfill.POLICY


INTERVAL = 0.5


class CalibrationBudget(Budget):
    """All attempts in the dedicated root share one durable limit and cooldown."""

    next_start = 0.0

    def usage(self, db):
        return db.execute(
            "SELECT count(*),max(retry_at) FROM metron.metron.api_attempt"
        ).fetchall()[0]


class PacedResources(Resources):
    budget: CalibrationBudget

    def _plan(self, kind, locator):
        # Serial requests, including logins and retries, share a dispatch clock.
        wait = self.budget.next_start - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        run = super()._plan(kind, locator)
        self.budget.next_start = time.monotonic() + INTERVAL
        return run


class Search(Window):
    def path(self, kind, locator):
        if kind == "search" and locator.startswith("edge:"):
            _, order, exclude, offset, limit = locator.split(":")
            return (
                SEARCH
                + "?"
                + urlencode(
                    dict(
                        activityType="running",
                        endDate=self.last,
                        sortBy="startLocal",
                        sortOrder=order,
                        excludeChildren=exclude,
                        start=offset,
                        limit=limit,
                    )
                )
            )
        path = super().path(kind, locator)
        if kind == "search" and locator.startswith("4:"):
            return path.replace("excludeChildren=true", "excludeChildren=false")
        return path


@dataclass
class Calibration:
    owner: Database
    budget: CalibrationBudget
    expected: str
    live: bool

    def batch(self, name, first, last):
        with self.owner.write() as db:
            row = db.execute(
                """SELECT batch_id,first_day,last_day,reason FROM metron.metron.api_batch
                JOIN metron.metron.import_status_event ON operation_id=batch_id
                WHERE kind='calibration' AND state=?""",
                [name],
            ).fetchone()
            if row:
                batch, start, end, policy = row
                if policy != POLICY or (name != "bounds" and (first, last) != (start, end)):
                    raise PilotError("incompatible_calibration")
            else:
                if not self.live:
                    raise PilotError("missing_archive")
                batch, start, end = uuid4(), first, last
                db.execute(
                    "INSERT INTO metron.metron.api_batch VALUES (?,?,?,0,now())",
                    [batch, start, end],
                )
                history.event(db, batch, "calibration", name, reason=POLICY)
        return PacedResources(
            self.owner,
            batch,
            Search(str(start), str(end)),
            offline=not self.live,
            budget=self.budget,
        )

    def check(self, entries):
        if any(entry.owner() != self.expected for entry in entries):
            raise PilotError("owner_conflict")

    def bounds(self, cutoff):
        # The single day on the bounds batch pins the upper cutoff only.
        r = self.batch("bounds", cutoff, cutoff)
        last = date.fromisoformat(r.window.last)

        def page(offset, limit=1, exclude="false", order="asc"):
            key = f"edge:{order}:{exclude}:{offset}:{limit}"
            artifact, data = r.fetch("search", key)
            rows = connect.decode(data, list)
            if len(rows) > limit or any(not isinstance(x, dict) for x in rows):
                raise PilotError("invalid_page")
            entries = [connect.Entry(artifact, i, x) for i, x in enumerate(rows)]
            self.check(entries)
            ids = [e.check(Window("0001-01-01", str(last))) for e in entries]
            stamps = [e.row["startTimeLocal"] for e in entries]
            if stamps != sorted(stamps, reverse=order == "desc") or len(set(ids)) != len(ids):
                raise PilotError("invalid_order")
            return stamps

        oldest = page(0, 5)
        standalone = page(0, 5, "true")
        newest = page(0, 5, order="desc")
        if (
            not oldest
            or not standalone
            or not newest
            or oldest[0] > standalone[0]
            or oldest[0] > newest[0]
        ):
            raise PilotError("unverified_bounds")
        # Find the first empty offset, then independently check the opposite sort.
        low, high = 0, 256
        while page(high):
            if high >= 8192:
                raise PilotError("offset_cap")
            low, high = high, high * 2
        while high - low > 1:
            mid = (low + high) // 2
            if page(mid):
                low = mid
            else:
                high = mid
        if page(low) != newest[:1] or page(high):
            raise PilotError("unstable_boundary")
        first = date.fromisoformat(oldest[0][:10])
        print(
            "inclusive_days",
            (last - first).days + 1,
            "estimated_rows",
            high,
            "same_first",
            oldest[0] == standalone[0],
            "latest_lag_days",
            (last - date.fromisoformat(newest[0][:10])).days,
            flush=True,
        )
        return first, last

    def sample(self, name, start, end, *, load):
        r = self.batch(name, start, end)
        before = self.budget.count
        clock = time.monotonic()
        try:
            inclusive = garmin.discover(r, 4)
            self.check(inclusive.values())
            excluded = garmin.discover(r, 1)
            self.check(excluded.values())
        except PilotError as error:
            if str(error) not in ("dense_window", "activity_cap_or_repeated_page") or start == end:
                raise
            middle = start + (end - start) // 2
            left = self.sample(name + "L", start, middle, load=load)
            right = self.sample(name + "R", middle + DAY, end, load=load)
            if left.keys() & right.keys():
                raise PilotError("overlapping_ids") from error
            return left | right
        if not excluded.keys() <= inclusive.keys():
            raise PilotError("inconsistent_children")
        if load:
            if self.live:
                garmin.run(self.owner, r.batch, resources=r)
            count = garmin.replay(self.owner, r.batch)
            print(name, "replayed", count)
        print(
            name,
            "standalone",
            len(excluded),
            "extra",
            len(inclusive.keys() - excluded.keys()),
            "linked",
            sum(bool(e.row.get("parentId") or e.row.get("isParent")) for e in inclusive.values()),
            "attempts",
            self.budget.count - before,
            "seconds",
            round(time.monotonic() - clock, 2),
            flush=True,
        )
        return excluded


def baseline(source):
    # Compare the original verified search rows, even if later jobs add identities.
    with closing(store.open_existing(source, read_only=True)) as db:
        [(account, expected)] = db.execute(
            "SELECT account_id,owner_id FROM metron.metron.garmin_account"
        ).fetchall()
        [(job,)] = db.execute(
            "SELECT job_id FROM metron.metron.backfill_job ORDER BY created_at LIMIT 1"
        ).fetchall()
        parts = backfill.parts(db, job)
        prior = {}
        for part in parts:
            if part.state != "verified":
                raise PilotError("unverified_baseline")
            rows = db.execute(
                """SELECT external_id,page_id,position FROM metron.metron.api_item
                JOIN metron.metron.connect_observation USING(observation_id) WHERE batch_id=?""",
                [part.batch],
            ).fetchall()
            for external, page, index in rows:
                artifact = activities.artifact(db, page)
                payload = read_verified(
                    source.parent,
                    artifact.path,
                    artifact.digest,
                    artifact.size,
                    limit=fit.MAX_BYTES,
                )
                prior[external] = connect.decode(payload, list)[index]
        return account, expected, parts, prior


@contextmanager
def replay_root(root, live):
    if not live and (root / store.DATABASE).is_file():
        with closing(store.open_existing(root / store.DATABASE, read_only=True)) as db:
            legacy = schema.version(db, schema.scripts()) == 6
        if legacy:
            snapshots = sorted((root / "backups").glob("*_*"))
            if not snapshots:
                raise PilotError("missing_archive")
            with TemporaryDirectory() as temp:
                copy = Path(temp).resolve() / "calibration"
                backup.restore(snapshots[-1], copy)
                with closing(store.open_existing(copy / store.DATABASE)) as db:
                    schema.upgrade(db)
                yield copy
            return
    yield root


def run(live=False, *, dates=False):
    with replay_root(Path.home() / "metron-dev-m0043b", live) as root:
        calibrate(root, live, dates)


def calibrate(root, live, dates):
    os.environ["METRON_DATA_DIR"] = str(root)
    source = Path.home() / "metron-data" / store.DATABASE
    account, expected, parts, prior = baseline(source)
    if live and not root.exists():
        store.initialise()
    with closing(Database.start()) as owner:
        with owner.write() as db:
            if audit(root, db):
                raise PilotError("audit_failed")
            bound = db.execute(
                "SELECT account_id,owner_id FROM metron.metron.garmin_account"
            ).fetchall()
            if (
                live
                and not bound
                and not db.execute("SELECT 1 FROM metron.metron.api_batch").fetchone()
            ):
                db.execute(
                    "INSERT INTO metron.metron.garmin_account VALUES (?,?,now())",
                    [account, expected],
                )
            elif bound != [(account, expected)]:
                raise PilotError("owner_conflict")
        probe = Calibration(owner, CalibrationBudget(account, root), expected, live)
        first, last = probe.bounds(date.today() - DAY)
        if dates and sys.stdout.isatty():
            print("Private local range", first, "through", last)
        if first + 6 * DAY >= parts[-1].first or last - 6 * DAY <= parts[0].last:
            raise PilotError("overlapping_blocks")
        for name, start, end in [
            ("early", first, first + 6 * DAY),
            ("recent", last - 6 * DAY, last),
        ]:
            probe.sample(name, start, end, load=True)
            if not live:
                continue
            with owner.read() as db:
                with db.cursor() as checkpoint:
                    checkpoint.execute("CHECKPOINT")
                print(
                    name,
                    "database_bytes",
                    (root / store.DATABASE).stat().st_size,
                    "raw_bytes",
                    db.execute("SELECT sum(byte_count) FROM metron.metron.raw_object").fetchall()[
                        0
                    ][0],
                    flush=True,
                )
        fresh = {}
        for i, p in enumerate(parts):
            block = probe.sample(f"accepted{i}", p.first, p.last, load=False)
            if fresh.keys() & block.keys():
                raise PilotError("overlapping_ids")
            fresh.update(block)
        print(
            "added",
            len(fresh.keys() - prior.keys()),
            "missing",
            len(prior.keys() - fresh.keys()),
            "changed",
            sum(prior[k] != fresh[k].row for k in prior.keys() & fresh.keys()),
        )
        with owner.read() as db:
            if audit(root, db):
                raise PilotError("audit_failed")
            print(
                "outcomes",
                db.execute(
                    "SELECT state,issue,count(*) FROM metron.metron.api_item GROUP BY ALL"
                ).fetchall(),
            )
            print("total_attempts", probe.budget.usage(db)[0], "this_session", probe.budget.count)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--dates", action="store_true")
    try:
        args = parser.parse_args()
        run(args.live, dates=args.dates)
    except PilotError as error:
        raise SystemExit(str(error)) from None
    except Exception as error:
        raise SystemExit(type(error).__name__) from None
