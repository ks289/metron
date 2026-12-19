from contextlib import closing, nullcontext
from pathlib import Path
from unittest.mock import Mock

import duckdb
import pytest

from metron.config import data_dir
from metron.persistence import store
from metron.persistence.database import Database
from metron.persistence.store import StorageError, initialise


@pytest.mark.parametrize("root", ["/", str(store.CHECKOUT / "data"), "~"])
def test_forbidden_root(root: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("METRON_DATA_DIR", root)
    with pytest.raises(StorageError, match="configuration_error"):
        initialise()


@pytest.mark.parametrize("suffix", [".wal", ".tmp"])
def test_reject_redirected_engine_files(suffix: str, tmp_path: Path) -> None:
    path = initialise()
    Path(f"{path}{suffix}").symlink_to(tmp_path / "elsewhere")
    with closing(Database.start()) as db, pytest.raises(StorageError, match="configuration_error"):
        db.check()


def test_reject_replaced_file(monkeypatch: pytest.MonkeyPatch) -> None:
    path = initialise()
    connect = duckdb.connect

    def replace(*args, **kwargs):
        path.rename(path.with_suffix(".moved"))
        db = connect(*args, **kwargs)
        path.chmod(0o600)
        return db

    monkeypatch.setattr(duckdb, "connect", replace)
    with closing(Database.start()) as db, pytest.raises(StorageError, match="storage_unavailable"):
        db.check()
    assert path.with_suffix(".moved").exists()


def test_failed_init_leaves_no_partial_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(duckdb, "connect", Mock(side_effect=duckdb.IOException("private")))
    with pytest.raises(StorageError, match="storage_unavailable"):
        initialise()
    assert not list(data_dir().iterdir())


def test_failed_probe_disables_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    with closing(Database.start()) as db:
        with monkeypatch.context() as patch:
            patch.setattr(db, "read", Mock(side_effect=duckdb.Error("private")))
            with pytest.raises(StorageError, match="storage_unavailable"):
                db.check()
        with pytest.raises(StorageError, match="storage_unavailable"), db.write():
            pytest.fail("write should be blocked")


def test_writer_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    with closing(Database.start()) as db:
        lock = Mock()
        lock.acquire.return_value = False
        monkeypatch.setattr(db, "_writer", lock)
        with pytest.raises(StorageError, match="in_use"), db.write():
            pytest.fail("busy writer must not enter")
        lock.release.assert_not_called()


def test_rollback_failure_preserves_original_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    with closing(Database.start()) as db:
        cursor = Mock()
        cursor.rollback.side_effect = duckdb.Error("private")

        connection = Mock()
        connection.cursor.return_value = nullcontext(cursor)
        monkeypatch.setattr(db, "_db", connection)
        with pytest.raises(ValueError, match="original") as exc, db.write():
            raise ValueError("original")
        assert "Rollback failed" in exc.value.__notes__[0]


def test_publication_cannot_replace_an_existing_winner(monkeypatch: pytest.MonkeyPatch) -> None:
    link = store.os.link

    def competing_link(source: Path, target: Path) -> None:
        target.write_bytes(b"competing database")
        link(source, target)

    monkeypatch.setattr(store.os, "link", competing_link)
    with pytest.raises(FileExistsError):
        initialise()
    assert (data_dir() / store.DATABASE).read_bytes() == b"competing database"
