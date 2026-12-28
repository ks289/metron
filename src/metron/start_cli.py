"""Prepare an existing store before the local server acquires it."""

import os
from collections.abc import Callable
from contextlib import closing

import duckdb

from metron import sync_cli
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import backup, store, verify
from metron.persistence.database import Database
from metron.persistence.errors import Reason, StorageError


def maintain_storage(log: Callable[[str], None]) -> None:
    with closing(Database.start(read_only=True)) as owner:
        try:
            owner.check()
        except StorageError as error:
            if error.reason != Reason.MIGRATE:
                raise
        else:
            log("Storage schema is current.")
            return

    log("Migration required. Creating a verified backup.")
    snapshot = backup.backup()
    backup.verify_backup(snapshot)
    log(f"Backup verified ({snapshot.name}). Applying migration.")
    store.migrate()
    if verify.verify():
        raise backup.BackupError("post_migration_audit_failed")
    log("Storage migrated and verified.")


def prepare(*, offline: bool, log: Callable[[str], None]) -> int:
    try:
        maintain_storage(log)
        if offline:
            log("Garmin sync skipped (--offline).")
        elif not os.environ.get("METRON_GARMIN_API_KEY_FILE"):
            log("Garmin sync skipped. Set METRON_GARMIN_API_KEY_FILE to sync on startup.")
        else:
            log("Checking for recent Garmin activity.")
            try:
                result = sync_cli.run_latest()
            except PilotError as error:
                log(f"Garmin sync incomplete ({error}). Starting with local data.")
            else:
                if result:
                    log("Garmin sync has outstanding work. Starting with local data.")
                else:
                    log("Garmin sync finished.")
    except StorageError as error:
        log(f"Storage unavailable ({error.reason}).")
        if error.reason == Reason.IN_USE:
            log("Stop the running Metron backend or other storage operation, then retry.")
        elif error.reason == Reason.UNINITIALISED:
            log("Initialize the intended store explicitly with metron storage init.")
        return 1
    except backup.BackupError as error:
        log(f"Storage preparation failed ({error}).")
        return 1
    except OSError, duckdb.Error:
        log("Storage preparation failed. Check store ownership and integrity.")
        return 1
    return 0
