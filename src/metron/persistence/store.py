"""Storage boundaries for a single private, local Metron root."""

import fcntl
import os
import re
import stat
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from metron.config import data_dir
from metron.persistence import schema
from metron.persistence.errors import Reason as Reason
from metron.persistence.errors import StorageError as StorageError

DATABASE = "metron.duckdb"
INCOMPLETE = ".metron-incomplete"
MANIFEST = "manifest.json"
SNAPSHOT_NAME = re.compile(r"[0-9]{8}T[0-9]{6}Z_[a-f0-9]{32}")
CHECKOUT = Path(__file__).resolve().parents[3]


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
def own_directory(root: Path, *, snapshot: bool = False) -> Generator[None]:
    # DuckDB locks a file, but initialisation has no file to lock yet.
    check_private(root, directory=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise StorageError(Reason.IN_USE) from error
        if os.path.lexists(root / INCOMPLETE) or (
            not snapshot
            and (os.path.lexists(root / MANIFEST) or SNAPSHOT_NAME.fullmatch(root.name))
        ):
            raise StorageError(Reason.CONFIGURATION)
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
                    schema.upgrade(db, adopt=True)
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


def open_existing(path: Path, *, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    if not path.exists() and not path.is_symlink():
        raise StorageError(missing_reason(path.parent))
    for suffix in (".wal", ".tmp"):
        if Path(f"{path}{suffix}").is_symlink():
            raise StorageError(Reason.CONFIGURATION)
    identity = file_identity(path)
    try:
        db = duckdb.connect(
            str(path), read_only=read_only, config={"enable_external_access": False}
        )
    except duckdb.IOException as error:
        if "could not set lock" in str(error).lower():
            raise StorageError(Reason.IN_USE) from error
        raise
    try:
        if file_identity(path) != identity:
            raise StorageError(Reason.UNAVAILABLE)
        return db
    except BaseException:
        db.close()
        raise


def migrate(*, confirm_empty: Callable[[Path], bool] | None = None) -> None:
    root = storage_root()
    with own_directory(root):
        path = root / DATABASE
        with open_existing(path) as db:
            if confirm_empty is not None:
                if schema.catalogue(db) or not confirm_empty(root):
                    raise StorageError(Reason.INVALID)
            schema.upgrade(db, adopt=confirm_empty is not None)
        with open_existing(path) as reopened:
            schema.validate(reopened)
