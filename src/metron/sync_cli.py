"""Operator commands and the startup policy for personal sync."""

import os
from contextlib import closing
from datetime import date

from metron.classify_cli import refresh
from metron.ingestion.garmin.personal import PilotError, key
from metron.persistence import garmin_hr, history, sync
from metron.persistence.database import Database


def configure(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("plan", "run", "resume", "retry", "replay", "status"):
        command = actions.add_parser(name)
        if name in ("plan", "run"):
            command.add_argument("--from", dest="first", type=date.fromisoformat)
            command.add_argument("--to", dest="last", type=date.fromisoformat)
        elif name != "retry":
            command.add_argument("ref", nargs="?")
        if name == "status":
            command.add_argument("--events", action="store_true")


def command(args):
    if not os.environ.get("METRON_DATA_DIR"):
        raise PilotError("set_METRON_DATA_DIR")
    with closing(Database.start()) as owner:
        owner.check()
        if args.action in ("plan", "run", "retry"):
            with owner.read() as db:
                p = (
                    sync.plan(db, retry=True)
                    if args.action == "retry"
                    else sync.plan(db, args.first, args.last)
                )
            sync.describe(p)
            if args.action == "plan":
                return 0
            op = sync.create(owner, p)
        else:
            with owner.read() as db:
                op = history.resolve(db, args.ref, "sync", unfinished=args.action == "resume")
                if args.action == "status":
                    if args.events:
                        history.timeline(db, op)
                    return sync.status(db, op)
            if args.action == "replay":
                sync.replay(owner, op)
                return 0
        return run_and_report(owner, op)


def run_and_report(owner, op):
    print(f"sync={op}", flush=True)
    try:
        sync.execute(owner, op)
    except PilotError as exc:
        if str(exc) not in ("paused", "deadline"):
            raise
    refresh(owner)
    with owner.read() as db:
        result = sync.status(db, op)
        mode = db.execute(
            "SELECT mode FROM metron.metron.sync_run WHERE sync_id=?", [op]
        ).fetchone()
    if not result and mode == ("routine",):
        try:
            message = garmin_hr.refresh(owner, os.environ.get("METRON_TRIMP_COEFFICIENTS"))
            if message:
                print(message, flush=True)
        except PilotError as error:
            print(f"Garmin HR sync skipped ({error}). Retaining local profiles.", flush=True)
    return result


def run_latest() -> int:
    key()  # Validate the private credential before creating or updating a run.
    with closing(Database.start()) as owner:
        owner.check()
        with owner.read() as db:
            runs = [row for row in history.operations(db) if row[1] == "sync"]
            active = [row[0] for row in runs if row[3] in ("created", "running", "paused")]
            if len(active) > 1 or (runs and runs[0][3] == "blocked"):
                raise PilotError("review_sync_status")
            if active:
                mode, last = db.execute(
                    "SELECT mode,last_day FROM metron.metron.sync_run WHERE sync_id=?",
                    [active[0]],
                ).fetchall()[0]
                if mode != "routine":
                    raise PilotError("resume_sync_manually")
        if active:
            result = run_and_report(owner, active[0])
            if result or last >= date.today():
                return result
        with owner.read() as db:
            plan = sync.plan(db)
        sync.describe(plan)
        return run_and_report(owner, sync.create(owner, plan))
