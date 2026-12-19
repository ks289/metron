"""One database owner per application lifespan, one cursor per operation."""

from collections.abc import Generator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from threading import Condition, Lock

import duckdb

from metron.persistence.store import (
    DATABASE,
    Reason,
    StorageError,
    open_existing,
    own_directory,
    storage_root,
)


class Database:
    _db: duckdb.DuckDBPyConnection

    def __init__(self) -> None:
        self._resources = ExitStack()
        self._state = Condition()
        self._active = 0
        self._writer = Lock()
        self._reason: Reason | None = Reason.UNINITIALISED

    @classmethod
    def start(cls) -> Database:
        owner = cls()
        with ExitStack() as resources:
            try:
                root = storage_root()
                if not root.exists():
                    return owner
                resources.enter_context(own_directory(root))
                owner._db = open_existing(root / DATABASE)
                resources.callback(owner._db.close)
                owner._reason = None
                owner.check()
            except StorageError as error:
                owner._reason = error.reason
            except OSError, duckdb.Error:
                owner._reason = Reason.UNAVAILABLE
            else:
                owner._resources = resources.pop_all()
        return owner

    def check(self) -> None:
        try:
            with self.read() as cursor:
                cursor.execute("SELECT current_database()").fetchone()
        except (OSError, duckdb.Error) as error:
            with self._state:
                self._reason = self._reason or Reason.UNAVAILABLE
                raise StorageError(self._reason) from error

    def close(self) -> None:
        with self._state:
            self._reason = Reason.STOPPING
            self._state.wait_for(lambda: self._active == 0)
            self._resources.close()

    @contextmanager
    def _transaction(self, *, writable: bool) -> Generator[duckdb.DuckDBPyConnection]:
        with self._state:
            if self._reason:
                raise StorageError(self._reason)
            self._active += 1
        try:
            with self._db.cursor() as cursor:
                cursor.execute("SET TimeZone = 'UTC'")
                cursor.execute("BEGIN" if writable else "BEGIN TRANSACTION READ ONLY")
                try:
                    yield cursor
                except BaseException as error:
                    try:
                        cursor.rollback()
                    except duckdb.Error:
                        error.add_note("Rollback failed. Reconcile before retrying.")
                    raise
                else:
                    cursor.commit()
        finally:
            with self._state:
                self._active -= 1
                self._state.notify_all()

    def read(self) -> AbstractContextManager[duckdb.DuckDBPyConnection]:
        return self._transaction(writable=False)

    @contextmanager
    def write(self) -> Generator[duckdb.DuckDBPyConnection]:
        if not self._writer.acquire(timeout=5):
            raise StorageError(Reason.IN_USE)
        try:
            with self._transaction(writable=True) as cursor:
                yield cursor
        finally:
            self._writer.release()
