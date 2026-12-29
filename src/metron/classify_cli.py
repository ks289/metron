"""Historical workout review and the post-publication classification entry point."""

import argparse
import csv
import os
import sys
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path

import duckdb

from metron.analytics.workouts import Result, run
from metron.ingestion.garmin.personal import PilotError
from metron.persistence.archive import ArchiveError
from metron.persistence.database import Database
from metron.persistence.errors import StorageError


def configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("refresh", help="Retry new or previously classified recordings")
    backfill = commands.add_parser("backfill")
    mode = backfill.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Review only (default)")
    mode.add_argument("--apply", action="store_true", help="Publish historical suggestions")
    backfill.add_argument("--from", dest="first", type=date.fromisoformat)
    backfill.add_argument("--to", dest="last", type=date.fromisoformat)
    backfill.add_argument("--report", type=Path, help="Create a private CSV review file")


def review(path: Path, results: list[Result]) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", newline="") as file:
        output = csv.writer(file)
        output.writerow(
            (
                "date",
                "activity_id",
                "current",
                "proposed",
                "candidate",
                "status",
                "reason",
                "shape",
                "evidence",
                "distance_m",
                "duration_s",
                "main_pace_s_km",
                "main_hr_bpm",
                "rpe",
                "race_reference_date",
                "hr_zone_revision",
            )
        )
        for result in results:
            row, evidence = result.job.row, result.evidence
            output.writerow(
                (
                    row.local_date,
                    row.id,
                    result.current,
                    result.proposed,
                    evidence.proposal.purpose,
                    evidence.proposal.status,
                    evidence.proposal.reason,
                    evidence.structure.shape,
                    evidence.structure.method,
                    row.summary.distance_m,
                    row.summary.timer_duration_s,
                    evidence.structure.pace_s_km,
                    evidence.structure.main_hr,
                    evidence.rpe,
                    evidence.race_day,
                    evidence.hr_zone_revision,
                )
            )


def print_counts(counts: Counter) -> None:
    print("Workout classification", *(f"{key}={value}" for key, value in sorted(counts.items())))


def command(args: argparse.Namespace) -> int:
    if args.action == "refresh":
        with closing(Database.start()) as owner:
            return 0 if refresh(owner, verbose=True) else 1
    if args.first and args.last and args.first > args.last:
        print("Classification date range is reversed.", file=sys.stderr)
        return 2
    if args.report and args.report.exists():
        print("Classification report already exists.", file=sys.stderr)
        return 2
    if args.apply and not os.environ.get("METRON_DATA_DIR"):
        print("Set METRON_DATA_DIR explicitly to publish suggestions.", file=sys.stderr)
        return 2
    try:
        with closing(Database.start(read_only=not args.apply)) as owner:
            owner.check()
            counts, results = run(owner, first=args.first, last=args.last, apply=args.apply)
        if args.report:
            review(args.report, results)
        print("Historical suggestions published." if args.apply else "Dry run. Archive unchanged.")
        print_counts(counts)
    except OSError, StorageError, ArchiveError, PilotError, ValueError, duckdb.Error:
        print(
            "Classification interrupted. Check storage and the review file path.", file=sys.stderr
        )
        return 1
    return 0


def refresh(owner: Database, *, verbose: bool = False) -> bool:
    try:
        counts, _ = run(owner, apply=True, new_only=True)
        if verbose or counts.get("examined", 0) > counts.get("reused", 0):
            print_counts(counts)
        return True
    except OSError, StorageError, ArchiveError, PilotError, ValueError, duckdb.Error:
        print("Workout classification pending. Retry after checking storage.", file=sys.stderr)
        return False


@contextmanager
def after_import(owner: Database, *, enabled: bool = True):
    """Classify committed selections after the complete operation releases its transaction."""
    yield
    if enabled:
        refresh(owner)
