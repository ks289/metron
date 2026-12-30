"""One source observation per run. Transactions are supplied by the storage owner."""

import hashlib
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal
from uuid import UUID, uuid4

import duckdb

from metron.persistence.archive import ArchiveError, Receipt, chunks, install, object_path
from metron.persistence.errors import StorageError
from metron.persistence.schema import Connection

type Write = Callable[[], AbstractContextManager[Connection]]


class ManifestError(Exception):
    """A safe diagnostic. Retain the attempt ID to resolve uncertain outcomes."""


@dataclass(frozen=True, slots=True)
class Export:
    run_id: UUID
    format: Literal["zip", "fit", "json"]
    external_activity_id: str | None = None
    expected_size: int | None = None
    expected_sha256: str | None = None

    kind: Literal["activity_export", "search", "detail", "original", "workouts"] = "activity_export"

    def __post_init__(self) -> None:
        if self.format not in ("zip", "fit", "json") or (
            self.external_activity_id is not None
            and not re.fullmatch("[0-9]+", self.external_activity_id)
        ):
            raise ManifestError("invalid_export")


@dataclass(frozen=True, slots=True)
class Registration:
    run_id: UUID
    artifact_id: UUID
    object_id: UUID
    receipt: Receipt


def _lookup(db: Connection, request: Export) -> Registration | None:
    row = db.execute(
        """SELECT r.status,a.artifact_id,o.object_id,o.relative_path,o.sha256,
          o.byte_count,a.outcome,o.format,a.external_activity_id,a.resource_kind
        FROM metron.metron.ingestion_run r
        LEFT JOIN metron.metron.source_artifact a ON a.run_id=r.run_id AND a.ordinal=0
        LEFT JOIN metron.metron.raw_object o ON o.object_id=a.object_id
        WHERE r.run_id=?""",
        [request.run_id],
    ).fetchone()
    if row is None:
        return None
    status, artifact_id, object_id, path, digest, size, outcome, fmt, external, kind = row
    if (status, fmt, external, kind) != (
        "succeeded",
        request.format,
        request.external_activity_id,
        request.kind,
    ) or path != object_path(digest).as_posix():
        raise ManifestError("run_conflict")
    return Registration(
        request.run_id, artifact_id, object_id, Receipt(Path(path), digest, size, outcome)
    )


def _finish(db: Connection, run_id: UUID, error: str | None = None) -> None:
    updated = db.execute(
        """UPDATE metron.metron.ingestion_run
        SET status=?,finished_at=current_timestamp,error_code=?
        WHERE run_id=? AND status='running' RETURNING run_id""",
        ["failed" if error else "succeeded", error, run_id],
    ).fetchone()
    if updated is None:
        raise ManifestError("run_conflict")


def register_object(db: Connection, receipt: Receipt, file_format: str) -> UUID:
    row = db.execute(
        """SELECT object_id,relative_path,byte_count,format FROM metron.metron.raw_object
        WHERE provider='garmin' AND sha256=?""",
        [receipt.sha256],
    ).fetchone()
    fields = (receipt.relative_path.as_posix(), receipt.byte_count, file_format)
    if row:
        if row[1:] != fields:
            raise ManifestError("object_conflict")
        object_id = row[0]
    else:
        object_id = uuid4()
        db.execute(
            """INSERT INTO metron.metron.raw_object
            VALUES (?,'garmin',?,?,?,?,current_timestamp)""",
            [object_id, receipt.sha256, *fields],
        )
    return object_id


def _register(db: Connection, request: Export, receipt: Receipt) -> Registration:
    object_id = register_object(db, receipt, request.format)
    # DuckDB can reject an UPDATE once the child FK exists. Both changes commit together.
    _finish(db, request.run_id)
    result = Registration(request.run_id, uuid4(), object_id, receipt)
    db.execute(
        """INSERT INTO metron.metron.source_artifact
        SELECT ?,run_id,?,0,?,started_at,?,?
        FROM metron.metron.ingestion_run WHERE run_id=?""",
        [
            result.artifact_id,
            object_id,
            request.kind,
            request.external_activity_id,
            receipt.outcome,
            request.run_id,
        ],
    )
    return result


def _begin(write: Write, request: Export) -> Registration | None:
    try:
        with write() as db:
            prior = _lookup(db, request)
            if prior is None:
                db.execute(
                    """INSERT INTO metron.metron.ingestion_run
                    VALUES (?,'garmin',?,current_timestamp,NULL,'running',NULL)""",
                    [
                        request.run_id,
                        "offline_export" if request.kind == "activity_export" else "personal_api",
                    ],
                )
        return prior
    except duckdb.Error:
        # This includes an ambiguous first commit. Do not touch the archive.
        raise ManifestError("outcome_unknown") from None


def _recover(write: Write, request: Export, code: str) -> Registration:
    # A lost COMMIT acknowledgement can mean the success is already durable.
    try:
        with write() as db:
            status = db.execute(
                "SELECT status FROM metron.metron.ingestion_run WHERE run_id=?",
                [request.run_id],
            ).fetchone()
            if status == ("succeeded",):
                committed = _lookup(db, request)
                assert committed is not None
                return committed
            _finish(db, request.run_id, code)
    except duckdb.Error, StorageError, ManifestError:
        raise ManifestError("outcome_unknown") from None
    raise ManifestError(code) from None


def ingest(root: Path, write: Write, request: Export, source: BinaryIO) -> Registration:
    prior = _begin(write, request)
    if prior:
        # An acknowledgement retry must not publish a different payload.
        if request.expected_sha256 not in (
            None,
            prior.receipt.sha256,
        ) or request.expected_size not in (None, prior.receipt.byte_count):
            raise ManifestError("run_conflict")
        digest = hashlib.sha256()
        for chunk in chunks(source):
            digest.update(chunk)
        if digest.hexdigest() != prior.receipt.sha256:
            raise ManifestError("run_conflict")
        return prior
    try:
        receipt = install(
            root,
            source,
            expected_size=request.expected_size,
            expected_sha256=request.expected_sha256,
        )
        with write() as db:
            return _register(db, request, receipt)
    except (ArchiveError, ManifestError, duckdb.Error, StorageError) as error:
        code = str(error) if isinstance(error, (ArchiveError, ManifestError)) else "manifest_failed"
        return _recover(write, request, code)
