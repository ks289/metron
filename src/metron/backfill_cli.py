"""CLI for discovering, resuming and verifying bounded historical jobs."""

import argparse
import os
import shutil
import sys
from contextlib import closing
from datetime import date

import duckdb

from metron import history_cli
from metron.classify_cli import refresh
from metron.ingestion.garmin.mapping import MappingError
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import backfill, history
from metron.persistence.archive import ArchiveError
from metron.persistence.backup import BackupError
from metron.persistence.database import Database
from metron.persistence.manifest import ManifestError
from metron.persistence.requests import JOB_LIMIT, RESERVE, SESSION_LIMIT
from metron.persistence.selection import SelectionError
from metron.persistence.store import StorageError, storage_root
from metron.persistence.verify import audit


def configure(parser: argparse.ArgumentParser):
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    history_cli.configure(actions.add_parser("full"))
    for name in ("plan", "run", "status", "resume", "retry", "verify", "replay"):
        command = actions.add_parser(name)
        if name in ("plan", "run"):
            command.add_argument("--from", dest="first", type=date.fromisoformat, required=True)
            command.add_argument("--to", dest="last", type=date.fromisoformat, required=True)
        else:
            command.add_argument("job", nargs="?")
        if name in ("run", "resume", "retry"):
            command.add_argument("--confirm-account", action="store_true")
            command.add_argument("--stop-after", type=int, choices=range(1, 29), metavar="WINDOWS")
        if name == "status":
            command.add_argument("--events", action="store_true")


def command(args):
    try:
        if args.mode == "sync":
            from metron import sync_cli

            return sync_cli.command(args)
        root = storage_root()
        if args.action in ("run", "plan"):
            windows = list(backfill.ranges(args.first, args.last))
            free = shutil.disk_usage(root if root.exists() else root.parent).free
            if sys.stdout.isatty():
                print(f"Store {root}")
            print(
                f"{args.first} to {args.last} windows={len(windows)} policy={backfill.POLICY}",
                f"free_bytes={free} reserve={RESERVE} attempts={SESSION_LIMIT}/{JOB_LIMIT}",
            )
            if free < RESERVE:
                raise PilotError("disk_reserve")
            if args.action == "plan":
                return 0
        if not os.environ.get("METRON_DATA_DIR"):
            raise PilotError("set_METRON_DATA_DIR")
        if args.action == "full":
            return history_cli.command(args)
        with closing(Database.start()) as owner:
            owner.check()
            with owner.read() as db:
                if args.action == "list":
                    history.listing(db, "backfill")
                    return 0
                live = args.action in ("run", "resume", "retry")
                if live and audit(root, db):
                    raise PilotError("audit_failed")
                if args.action != "run":
                    job = history.resolve(db, args.job, "backfill", unfinished=live)
                    if args.action == "status":
                        result = backfill.status(db, job)
                        if args.events:
                            history.timeline(db, job)
                        return result
            if args.action == "run":
                job = backfill.create(owner, args.first, args.last)
            if live:
                print(f"job={job}", flush=True)
                result = backfill.execute(
                    owner,
                    job,
                    confirmed=args.confirm_account,
                    stop_after=args.stop_after,
                    retry=args.action == "retry",
                )
                refresh(owner)
                with owner.read() as db:
                    backfill.status(db, job)
                return result
            return backfill.verify(owner, job, replay=args.action == "replay")
    except (
        BackupError,
        PilotError,
        MappingError,
        ManifestError,
        ArchiveError,
        SelectionError,
    ) as exc:
        print(str(exc), file=sys.stderr)
    except StorageError as exc:
        print(exc.reason.value, file=sys.stderr)
    except OSError, duckdb.Error, ValueError:
        print(
            f"{args.mode.capitalize()} interrupted. Verify storage and inspect job history.",
            file=sys.stderr,
        )
    return 1
