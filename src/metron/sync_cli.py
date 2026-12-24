"""Manual personal sync. Only run, resume and retry may contact Garmin."""

import os
from contextlib import closing
from datetime import date

from metron.ingestion.garmin.personal import PilotError
from metron.persistence import history, sync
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
        print(f"sync={op}", flush=True)
        try:
            sync.execute(owner, op)
        except PilotError as exc:
            if str(exc) not in ("paused", "deadline"):
                raise
        with owner.read() as db:
            return sync.status(db, op)
