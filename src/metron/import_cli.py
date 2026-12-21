"""Offline import operator interface. Discovery never opens the data store."""

import argparse
import os
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from uuid import UUID

import duckdb

from metron.persistence import imports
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
    commands.add_parser("review")
    commands.add_parser("resume").add_argument("batch", type=UUID)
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
        with closing(Database.start()) as owner:
            owner.check()
            if args.action == "review":
                if sys.stdout.isatty():
                    for line in imports.preview(owner):
                        print(line)
                return report(owner, None)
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
    except (imports.ImportProblem, SelectionError, ManifestError, ArchiveError) as error:
        print(str(error), file=sys.stderr)
    except StorageError as error:
        print(error.reason.value, file=sys.stderr)
    except OSError, duckdb.Error, ValueError:
        print("Import interrupted. Check storage and review the batch.", file=sys.stderr)
    return 1
