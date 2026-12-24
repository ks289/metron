"""Local reconciliation. Shared output contains counts, never activity measurements."""

import sys
from contextlib import closing
from datetime import date

import duckdb

from metron.ingestion.garmin.mapping import MappingError
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import reconcile, schema
from metron.persistence.archive import ArchiveError
from metron.persistence.database import Database
from metron.persistence.store import StorageError


def configure(parser):
    parser.add_argument("--from", dest="first", type=date.fromisoformat)
    parser.add_argument("--to", dest="last", type=date.fromisoformat)
    parser.add_argument("--deep", action="store_true", help="Decode originals independently")
    parser.add_argument(
        "--private", action="store_true", help="Include dates, handles and measurements"
    )


def show(report, scope, private):
    print(
        "reconcile-v1",
        f"schema={len(schema.CATALOGUES)} event_cutoff={report.cutoff}",
        "bounded" if scope.first else "whole_inventory",
    )
    print("external_inventory=unchecked", f"fitdecode={report.decoder or 'unchecked'}")
    if report.errors:
        print("local_integrity=failed")
    else:
        discovery = {
            "unknown_baseline",
            "unchecked_days",
            "unknown_local_date",
            "selection_date_difference",
            "unpublished_sync",
            "unpublished_plan",
            "outside_inventory",
            "no_selection",
            "missing",
        }
        findings = set(report.issues)
        print(
            "local_integrity=passed",
            "discovery=review" if discovery & findings else "discovery=passed",
            "resources=review"
            if findings - discovery or "missing" in findings
            else "resources=passed",
        )
        if report.decoder:
            print(
                "independent_totals=matched"
                if report.stats["selected"]
                else "independent_totals=no_data"
            )
    if private and report.checks:
        print("scope", scope.first, scope.last, "checked", min(report.checks), max(report.checks))
    print(*(f"{k}={v}" for k, v in sorted(report.stats.items())))
    for name, (value, n, total) in report.totals.items():
        print(
            name,
            f"known={n}/{total}",
            (value if value is not None else "unavailable") if private else "",
        )
    for category, items in (("failure", report.errors), ("review", report.issues)):
        for key, n in sorted(items.items()):
            print(category, key, n)
    if private:
        for line in sorted(report.private):
            print(line)
    if report.errors:
        print("Integrity failure. Verify storage and investigate before using totals.")
    elif report.issues:
        print("Review import history and sync status before resume, retry or targeted refresh.")
        print("Inspect import review privately before approving revisions.")
    else:
        print("Requested local checks passed.")
    return report.code


def command(args):
    try:
        scope = reconcile.Scope(args.first, args.last)
        with closing(Database.start(read_only=True)) as owner:
            owner.check()
            report = reconcile.reconcile(owner, scope, deep=args.deep)
        return show(report, scope, args.private)
    except ImportError:
        print("Deep checks require the locked spike group.", file=sys.stderr)
    except (PilotError, MappingError, ArchiveError) as exc:
        print(str(exc), file=sys.stderr)
    except StorageError as exc:
        print(exc.reason.value, file=sys.stderr)
    except OSError, duckdb.Error, ValueError, KeyError, IndexError, TypeError, RuntimeError:
        print("Reconciliation interrupted. Verify the archive and catalogue.", file=sys.stderr)
    return 1
