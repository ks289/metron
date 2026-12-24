"""One database owner per application lifespan, one cursor per operation."""

from collections.abc import Generator
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from threading import Condition, Lock
from typing import BinaryIO
from uuid import UUID

import duckdb

from metron.persistence import activities, manifest, schema, selection
from metron.persistence.archive import Receipt, install
from metron.persistence.store import (
    DATABASE,
    Reason,
    StorageError,
    open_existing,
    own_directory,
    storage_root,
)


class Database:
    _root: Path
    _db: duckdb.DuckDBPyConnection

    def __init__(self) -> None:
        self._resources = ExitStack()
        self._state = Condition()
        self._active = 0
        self._writer = Lock()
        self._reason: Reason | None = Reason.UNINITIALISED

    @classmethod
    def start(cls, *, read_only: bool = False) -> Database:
        owner = cls()
        with ExitStack() as resources:
            try:
                root = storage_root()
                if not root.exists():
                    return owner
                resources.enter_context(own_directory(root))
                owner._root = root
                owner._db = open_existing(root / DATABASE, read_only=read_only)
                resources.callback(owner._db.close)
                schema.validate(owner._db)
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
            self._state.notify_all()
            self._state.wait_for(lambda: self._active == 0)
            self._resources.close()

    @contextmanager
    def _operation(self) -> Generator[None]:
        with self._state:
            if self._reason:
                raise StorageError(self._reason)
            self._active += 1
        try:
            yield
        finally:
            with self._state:
                self._active -= 1
                self._state.notify_all()

    def archive(
        self,
        source: BinaryIO,
        *,
        expected_size: int | None = None,
        expected_sha256: str | None = None,
    ) -> Receipt:
        with self._operation():
            return install(
                self._root, source, expected_size=expected_size, expected_sha256=expected_sha256
            )

    def ingest(self, request: manifest.Export, source: BinaryIO) -> manifest.Registration:
        with self._operation():
            return manifest.ingest(self._root, self._write, request, source)

    def payload(self, source: activities.Artifact) -> bytes:
        from metron.ingestion.garmin.fit import MAX_BYTES
        from metron.persistence.archive import read_verified

        with self._operation():
            return read_verified(
                self._root, source.path, source.digest, source.size, limit=MAX_BYTES
            )

    def read_member(self, source: activities.Artifact):
        with self._operation():
            return source.member(self._root)

    def process_summary(self, artifact_id: UUID) -> activities.Interpretation:
        with self._operation():
            with self._transaction(writable=False) as db:
                source = activities.artifact(db, artifact_id)
            return activities.process(self._root, source, self._write)

    def review_summary(self, activity_id: UUID) -> selection.Selection:
        with self.read() as db:
            return selection.review(db, activity_id)

    def approve_summary(
        self, activity_id: UUID, processing_id: UUID, *, expected: int
    ) -> selection.Selection:
        with self.write() as db:
            return selection.approve(db, activity_id, processing_id, expected)

    def compare_summaries(
        self, activity_id: UUID, before: UUID, after: UUID
    ) -> dict[str, tuple[object, object]]:
        history = {item.processing_id: item.summary for item in self.summaries(activity_id)}
        if before not in history or after not in history:
            raise selection.SelectionError("invalid_candidate")
        return activities.differences(history[before], history[after])

    def summaries(self, activity_id: UUID) -> list[activities.Interpretation]:
        with self.read() as db:
            return activities.summaries(db, activity_id)

    @contextmanager
    def _transaction(self, *, writable: bool) -> Generator[duckdb.DuckDBPyConnection]:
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

    @contextmanager
    def read(self) -> Generator[duckdb.DuckDBPyConnection]:
        with self._operation(), self._transaction(writable=False) as cursor:
            yield cursor

    @contextmanager
    def _write(self, *, check_admission: bool = False) -> Generator[duckdb.DuckDBPyConnection]:
        if not self._writer.acquire(timeout=5):
            raise StorageError(Reason.IN_USE)
        try:
            with (
                self._operation() if check_admission else nullcontext(),
                self._transaction(writable=True) as cursor,
            ):
                yield cursor
        finally:
            self._writer.release()

    @contextmanager
    def write(self) -> Generator[duckdb.DuckDBPyConnection]:
        with self._write(check_admission=True) as cursor:
            yield cursor
