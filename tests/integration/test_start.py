import sys
from contextlib import closing
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from metron import cli, start_cli
from metron.config import data_dir
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import backup, schema, store
from metron.persistence.database import Database
from metron.persistence.manifest import Export


def test_start_offline_backs_up_old_store_once_and_starts_both(monkeypatch, capsys):
    plan = schema.scripts()
    with monkeypatch.context() as patch:
        patch.setattr(schema, "scripts", lambda: plan[:-1])
        store.initialise()
        with closing(Database.start()) as owner:
            owner.ingest(Export(uuid4(), "fit"), BytesIO(b"original fixture"))

    async def supervise(mode):
        assert mode == "dev"
        # The preflight/migration owner must release the store before API startup.
        with closing(Database.start(read_only=True)) as owner:
            owner.check()
            with owner.read() as db:
                assert schema.version(db, plan) == len(plan)
                assert db.execute("SELECT count(*) FROM metron.metron.raw_object").fetchone() == (
                    1,
                )
        return 0

    launcher = AsyncMock(side_effect=supervise)
    monkeypatch.setattr(cli, "run", launcher)
    monkeypatch.setenv("METRON_GARMIN_API_KEY_FILE", "/test-only/unused")
    monkeypatch.setattr(
        start_cli.sync_cli, "run_latest", lambda: pytest.fail("offline contacted Garmin")
    )
    monkeypatch.setattr(sys, "argv", ["metron", "start", "--offline"])
    assert cli.main() == 0
    folder = data_dir() / "backups"
    (snapshot,) = folder.iterdir()
    backup.verify_backup(snapshot)
    first = capsys.readouterr().out
    assert "Backup verified" in first and "Storage migrated and verified." in first
    assert cli.main() == 0
    assert list(folder.iterdir()) == [snapshot]
    assert launcher.await_count == 2
    assert "Storage schema is current." in capsys.readouterr().out


@pytest.mark.parametrize("state", ["missing_key", "bad_key", "pending", "success", "locked"])
def test_start_handles_sync_status_without_skipping_storage(monkeypatch, capsys, state):
    store.initialise()
    launched = AsyncMock(return_value=0)
    monkeypatch.setattr(cli, "run", launched)
    monkeypatch.setattr(sys, "argv", ["metron", "start"])
    monkeypatch.delenv("METRON_GARMIN_API_KEY_FILE", raising=False)

    def sync():
        if state == "bad_key":
            raise PilotError("key_file_unavailable")
        if state == "pending":
            return 2
        if state == "success":
            return 0
        pytest.fail("startup should not attempt Garmin")

    if state in ("bad_key", "pending", "success"):
        monkeypatch.setenv("METRON_GARMIN_API_KEY_FILE", "/test-only/unused")
    monkeypatch.setattr(start_cli.sync_cli, "run_latest", sync)

    if state == "locked":
        with closing(Database.start()) as owner:
            owner.check()
            assert cli.main() == 1
        launched.assert_not_called()
    else:
        assert cli.main() == 0
        launched.assert_awaited_once_with("dev")
    assert {
        "missing_key": "Garmin sync skipped",
        "bad_key": "Starting with local data",
        "pending": "outstanding work",
        "success": "Garmin sync finished",
        "locked": "Stop the running Metron backend",
    }[state] in capsys.readouterr().out
