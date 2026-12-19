"""Storage boundaries for a single private, local Metron root."""

import fcntl
import os
import stat
from collections.abc import Callable, Generator
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from metron.config import data_dir

DATABASE = "metron.duckdb"
CHECKOUT = Path(__file__).resolve().parents[3]


class Reason(StrEnum):
    UNINITIALISED = "uninitialised"
    MISSING = "missing_database"
    IN_USE = "in_use"
    CONFIGURATION = "configuration_error"
    UNAVAILABLE = "storage_unavailable"
    STOPPING = "stopping"


class StorageError(Exception):
    def __init__(self, reason: Reason) -> None:
        self.reason = reason
        super().__init__(reason.value)


def storage_root() -> Path:
    try:
        configured = data_dir()
        root = configured.resolve()
    except (ValueError, RuntimeError, OSError) as error:
        raise StorageError(Reason.CONFIGURATION) from error
    if (
        configured.is_symlink()
        or root == Path(root.anchor)
        or root == Path.home().resolve()
        or root.is_relative_to(CHECKOUT)
    ):
        raise StorageError(Reason.CONFIGURATION)
    return root


def check_private(path: Path, *, directory: bool) -> os.stat_result:
    info = path.lstat()
    correct_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not correct_type(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise StorageError(Reason.CONFIGURATION)
    return info


@contextmanager
def own_directory(root: Path) -> Generator[None]:
    # DuckDB locks a file, but initialisation has no file to lock yet.
    check_private(root, directory=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise StorageError(Reason.IN_USE) from error
        yield
    finally:
        os.close(fd)


def missing_reason(root: Path) -> Reason:
    if any(
        entry.name != "inbox" or not entry.is_dir() or entry.is_symlink()
        for entry in root.iterdir()
    ):
        return Reason.MISSING
    return Reason.UNINITIALISED


def initialise(*, announce: Callable[[Path], None] | None = None) -> Path:
    root = storage_root()
    if announce:
        announce(root)
    target = root / DATABASE
    # Existing parents are never chmodded. Only create the private leaf.
    root.mkdir(mode=0o700, exist_ok=True)
    with own_directory(root):
        if target.exists() or target.is_symlink():
            raise FileExistsError("Database already exists")
        if missing_reason(root) != Reason.UNINITIALISED:
            raise StorageError(Reason.MISSING)
        with TemporaryDirectory(dir=root) as staging:
            fresh = Path(staging) / DATABASE
            try:
                with duckdb.connect(str(fresh), config={"enable_external_access": False}) as db:
                    db.execute("CHECKPOINT")
            except duckdb.Error as error:
                raise StorageError(Reason.UNAVAILABLE) from error
            fresh.chmod(0o600)
            # A hard link publishes the closed file atomically and never replaces a winner.
            os.link(fresh, target)
    return target


def file_identity(path: Path) -> tuple[int, int]:
    info = check_private(path, directory=False)
    if not info.st_size or info.st_nlink != 1:
        raise StorageError(Reason.UNAVAILABLE)
    return info.st_dev, info.st_ino


def open_existing(path: Path) -> duckdb.DuckDBPyConnection:
    if not path.exists() and not path.is_symlink():
        raise StorageError(missing_reason(path.parent))
    for suffix in (".wal", ".tmp"):
        if Path(f"{path}{suffix}").is_symlink():
            raise StorageError(Reason.CONFIGURATION)
    identity = file_identity(path)
    try:
        db = duckdb.connect(str(path), config={"enable_external_access": False})
    except duckdb.IOException as error:
        if "could not set lock" in str(error).lower():
            raise StorageError(Reason.IN_USE) from error
        raise
    try:
        if file_identity(path) != identity:
            raise StorageError(Reason.UNAVAILABLE)
        # Replace this empty-catalogue guard with migration validation in M-003.3.
        if db.execute("SELECT 1 FROM information_schema.tables LIMIT 1").fetchone():
            raise StorageError(Reason.UNAVAILABLE)
        return db
    except BaseException:
        db.close()
        raise
