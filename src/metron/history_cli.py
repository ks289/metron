"""Bounded full-history commands. No background daemon or second writer."""

import argparse
from contextlib import closing
from datetime import date

from metron.classify_cli import after_import
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import backup, full_history, history
from metron.persistence.database import Database
from metron.persistence.store import storage_root


def configure(parser: argparse.ArgumentParser):
    actions = parser.add_subparsers(dest="step", required=True)
    for name in ("start", "status", "resume", "verify", "replay"):
        command = actions.add_parser(name)
        if name == "start":
            command.add_argument("--from", dest="first", type=date.fromisoformat, required=True)
            command.add_argument("--to", dest="last", type=date.fromisoformat, required=True)
            command.add_argument("--expected", type=int, required=True)
            command.add_argument("--baseline", required=True)
        else:
            command.add_argument("plan", nargs="?")
        if name == "status":
            command.add_argument("--events", action="store_true")


def checkpoint(plan, job):
    # The backup path takes its own exclusive lock on the closed database.
    full_history.capacity(storage_root())
    snapshot = backup.backup()
    backup.verify_backup(snapshot)
    with closing(Database.start()) as owner, owner.write() as db:
        history.event(db, plan, "snapshot", "verified", job, snapshot.name)


def command(args):
    with (
        closing(Database.start()) as owner,
        after_import(owner, enabled=args.step in {"start", "resume"}),
    ):
        if args.step == "start":
            with owner.read() as db:
                job = history.resolve(db, args.baseline, "backfill")
                if full_history.state(db, job, "job") != "verified":
                    raise PilotError("unverified_baseline")
                baseline = db.execute(
                    """SELECT first_day,last_day FROM metron.metron.backfill_job
                    WHERE job_id=?""",
                    [job],
                ).fetchall()[0]
            plan = full_history.create(owner, args.first, args.last, args.expected, baseline)
        else:
            with owner.read() as db:
                plan = history.resolve(db, args.plan, "history")
                if args.step == "status":
                    result = full_history.progress(db, plan)
                    if args.events:
                        history.timeline(db, plan)
                    return result
        if args.step in ("verify", "replay"):
            return full_history.verify(owner, plan, replay=args.step == "replay")
        try:
            job = full_history.execute(owner, plan)
        except PilotError as exc:
            if str(exc) not in ("paused", "deadline"):
                raise
            with owner.read() as db:
                full_history.progress(db, plan)
            print("Paused. Use backfill full resume after checking the cooldown.")
            return 2
        if job is None:
            result = full_history.verify(owner, plan)
            with owner.write() as db:
                history.event(db, plan, "plan", "review" if result else "verified")
            return result
    checkpoint(plan, job)
    print("Snapshot verified. Continue with backfill full resume.")
    return 2
