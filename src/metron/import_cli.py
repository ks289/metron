"""Local operator interface for offline and Personal API imports."""

import argparse
import os
import sys
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import UUID

import duckdb

from metron.classify_cli import after_import
from metron.ingestion.garmin.mapping import MappingError
from metron.ingestion.garmin.personal import PilotError, Window
from metron.persistence import garmin, history, imports
from metron.persistence.archive import ArchiveError
from metron.persistence.database import Database
from metron.persistence.manifest import ManifestError
from metron.persistence.selection import SelectionError
from metron.persistence.store import DATABASE, INCOMPLETE, MANIFEST, StorageError, storage_root


def configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="action", required=True)
    files = commands.add_parser("files", help="Import FIT or ZIP paths in order")
    files.add_argument("paths", nargs="+", type=Path)
    directory = commands.add_parser("directory", help="Scan one folder in sorted order")
    directory.add_argument("folder", type=Path)
    directory.add_argument("--recursive", action="store_true", help="Include subdirectories")
    for command in (files, directory):
        command.add_argument(
            "--dry-run",
            action="store_true",
            help="Count candidates without reading their contents or opening storage",
        )
    live = commands.add_parser("garmin", help="Import a bounded Garmin Personal API window")
    live.add_argument("--from", dest="first", type=date.fromisoformat)
    live.add_argument("--to", dest="last", type=date.fromisoformat)
    live.add_argument("--resume")
    live.add_argument(
        "--workout-input", type=int, default=0, help="One-based search result for workout lookup"
    )
    live.add_argument("--dry-run", action="store_true")
    live.add_argument(
        "--confirm-account",
        action="store_true",
        help="Bind the first verified Garmin owner to this store",
    )
    commands.add_parser("replay").add_argument("batch")
    commands.add_parser("history").add_argument("operation", nargs="?")
    commands.add_parser("review")
    commands.add_parser("resume").add_argument("batch")
    retry = commands.add_parser("retry")
    retry.add_argument("item", type=UUID)
    retry.add_argument("path", type=Path)
    resolve = commands.add_parser("resolve")
    resolve.add_argument("item", type=UUID)
    action = resolve.add_mutually_exclusive_group(required=True)
    action.add_argument("--new-recording", action="store_true")
    action.add_argument("--revision-of", type=UUID)
    approve = commands.add_parser("approve")
    approve.add_argument("item", type=UUID)
    approve.add_argument("--expected", type=int, required=True)


def managed(path: Path, root: Path) -> bool:
    for parent in (path, *path.parents):
        if parent == root:
            return not path.is_relative_to(root / "inbox")
        if any((parent / name).exists() for name in (DATABASE, MANIFEST, INCOMPLETE)):
            return True
    return False


def discover(args: argparse.Namespace, root: Path) -> list[Path]:
    paths = []
    skipped = Counter()

    def visit(path: Path, *, folder=False):
        if path.is_symlink() or managed(path, root):
            skipped["protected"] += 1
        elif path.is_dir():
            if folder or (args.action == "directory" and args.recursive):
                for entry in sorted(path.iterdir()):
                    visit(entry)
            else:
                skipped["directories"] += 1
        elif not folder and path.is_file() and path.suffix.lower() in (".fit", ".zip"):
            paths.append(path)
        else:
            skipped["unsupported"] += 1

    for path in args.paths if args.action == "files" else [args.folder]:
        path = path.expanduser().absolute()
        if (
            ".." in path.parts
            or any(p.is_symlink() for p in path.parents)
            or (
                args.action == "directory"
                and (path.is_symlink() or managed(path, root) or not path.is_dir())
            )
        ):
            raise imports.ImportProblem("unsafe_input")
        visit(path, folder=args.action == "directory")
    print(f"discovered={len(paths)}", *(f"{k}={v}" for k, v in sorted(skipped.items())))
    if skipped and args.action == "files":
        raise imports.ImportProblem("unsafe_input")
    return paths


def report(owner: Database, batch: UUID | None) -> int:
    counts = Counter()
    for item, index, _, state, _, _, issue, bid in imports.items(owner, batch):
        counts[state] += 1
        print(f"batch={bid} input={index + 1} item={item} {state}", issue or "")
    print(*(f"{k}={v}" for k, v in sorted(counts.items())))
    return 2 if set(counts) - {"new_recording", "duplicate", "approved"} else 0


def command(args: argparse.Namespace) -> int:
    try:
        root = storage_root()
        if args.action == "garmin":
            if args.resume:
                if args.first or args.last or args.workout_input or args.dry_run:
                    raise PilotError("invalid_resume")
            elif (
                not args.first
                or not args.last
                or not 0 <= (args.last - args.first).days < 7
                or not 0 <= args.workout_input <= 10
            ):
                raise PilotError("invalid_window")
            if args.dry_run:
                print(f"days={(args.last - args.first).days + 1} max_activities=10 max_attempts=50")
                return 0
        if args.action in ("directory", "files"):
            paths = discover(args, root)
            if args.dry_run:
                return 0
            if not paths:
                raise imports.ImportProblem("no_inputs")
        if not os.environ.get("METRON_DATA_DIR"):
            raise imports.ImportProblem("set_METRON_DATA_DIR")
        if sys.stdout.isatty():
            print(f"Store {root}")
        with (
            closing(Database.start()) as owner,
            after_import(owner, enabled=args.action not in {"history", "review", "replay"}),
        ):
            owner.check()
            with owner.read() as db:
                if args.action == "history":
                    if args.operation:
                        history.timeline(db, history.resolve(db, args.operation))
                    else:
                        history.listing(db)
                    return 0
                if args.action == "garmin" and args.resume:
                    args.resume = history.resolve(db, args.resume, "api")
                    if db.execute(
                        "SELECT 1 FROM metron.metron.backfill_attempt WHERE batch_id=?",
                        [args.resume],
                    ).fetchone():
                        raise PilotError("resume_parent_job")
                if args.action in ("replay", "resume"):
                    args.batch = history.resolve(
                        db, args.batch, "api" if args.action == "replay" else "offline"
                    )
            if args.action == "garmin":
                batch = args.resume or garmin.start(
                    owner, Window(args.first.isoformat(), args.last.isoformat(), args.workout_input)
                )
                print(f"batch={batch}", flush=True)
                garmin.run(owner, batch, confirmed=args.confirm_account)
                return garmin.report(owner, batch)
            if args.action == "replay":
                print(f"replayed={garmin.replay(owner, args.batch)}")
                return garmin.report(owner, args.batch)
            if args.action == "review":
                if sys.stdout.isatty():
                    for line in imports.preview(owner):
                        print(line)
                return max(report(owner, None), garmin.report(owner, private=sys.stdout.isatty()))
            if args.action in ("resolve", "approve") and (
                bid := garmin.item_batch(owner, args.item)
            ):
                if args.action == "approve":
                    garmin.approve(owner, args.item, args.expected)
                else:
                    garmin.run(
                        owner,
                        bid,
                        resolve=args.item,
                        new=args.new_recording,
                        target=args.revision_of,
                    )
                return garmin.report(owner, bid)
            if args.action == "resolve":
                result = imports.process(
                    owner, args.item, new=args.new_recording, target=args.revision_of
                )
                print(result)
                return 2 if result == "revision_review" else 0
            if args.action == "approve":
                imports.approve(owner, args.item, args.expected)
                print("approved")
                return 0
            if args.action == "resume":
                batch = args.batch
                inputs = {}
            elif args.action == "retry":
                paths = discover(argparse.Namespace(action="files", paths=[args.path]), root)
                batch, index = imports.retry(owner, args.item)
                inputs = {index: paths[0]}
            else:
                batch = imports.begin(owner, len(paths))
                inputs = dict(enumerate(paths))
            print(f"batch={batch}", flush=True)
            imports.run(owner, batch, inputs)
            return report(owner, batch)
    except (
        PilotError,
        MappingError,
        imports.ImportProblem,
        SelectionError,
        ManifestError,
        ArchiveError,
    ) as error:
        print(str(error), file=sys.stderr)
    except StorageError as error:
        print(error.reason.value, file=sys.stderr)
    except OSError, duckdb.Error, ValueError:
        print("Import interrupted. Check storage and review the batch.", file=sys.stderr)
    return 1
