"""Install exact Garmin payloads under the backend's existing storage lock."""

import hashlib
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import BinaryIO, Literal

from metron.persistence.store import StorageError, check_private

_CHUNK = 256 * 1024
_publication = Lock()


@dataclass(frozen=True, slots=True)
class Receipt:
    relative_path: Path
    sha256: str
    byte_count: int
    outcome: Literal["installed", "reused"]


class ArchiveError(Exception):
    """Only non-sensitive, stable diagnostics cross the archive boundary."""


def _directory(parent: Path, name: str) -> Path:
    path = parent / name
    path.mkdir(mode=0o700, exist_ok=True)
    check_private(path, directory=True)
    return path


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def chunks(source: BinaryIO) -> Iterator[bytes]:
    while True:
        try:
            chunk = source.read(_CHUNK)
        except Exception:
            # Provider exceptions can contain private request details.
            raise ArchiveError("staging_failed") from None
        if chunk == b"":
            return
        yield chunk


def _stage(
    source: BinaryIO, staged: Path, expected_size: int | None, expected_sha256: str | None
) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(staged, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
        for chunk in chunks(source):
            digest.update(chunk)
            size += len(chunk)
            output.write(chunk)
        checksum = digest.hexdigest()
        if (
            not size
            or (expected_size is not None and size != expected_size)
            or (expected_sha256 is not None and checksum != expected_sha256)
        ):
            raise ArchiveError("invalid_payload")
        output.flush()
        os.fchmod(output.fileno(), 0o400)
        os.fsync(output.fileno())
    with staged.open("rb") as saved:
        if hashlib.file_digest(saved, "sha256").hexdigest() != checksum:
            raise ArchiveError("staging_mismatch")
    return checksum, size


def _verify_existing(target: Path, staged: Path) -> None:
    private_object(target)
    with target.open("rb") as existing, staged.open("rb") as incoming:
        for chunk in iter(lambda: incoming.read(_CHUNK), b""):
            if existing.read(len(chunk)) != chunk:
                raise ArchiveError("content_mismatch")
        if existing.read(1):
            raise ArchiveError("content_mismatch")


def object_path(checksum: str) -> Path:
    return Path("raw", "garmin", "sha256", checksum[:2], checksum)


def _publish(root: Path, staged: Path, checksum: str, size: int) -> Receipt:
    directory = root
    for name in object_path(checksum).parent.parts:
        directory = _directory(directory, name)
    target = directory / checksum
    try:
        os.link(staged, target)
    except FileExistsError:
        _verify_existing(target, staged)
        outcome = "reused"
    else:
        outcome = "installed"
    # A second publisher must never observe the temporary second link.
    staged.unlink()
    _sync_directory(staged.parent)
    while directory != root:
        _sync_directory(directory)
        directory = directory.parent
    _sync_directory(root)
    return Receipt(target.relative_to(root), checksum, size, outcome)


def install(
    root: Path, source: BinaryIO, *, expected_size: int | None, expected_sha256: str | None
) -> Receipt:
    """Caller holds the root lock and owns the blocking binary stream."""
    failure = "staging_failed"
    try:
        temporary = _directory(root, "tmp")
        with TemporaryDirectory(dir=temporary) as scratch:
            staged = Path(scratch) / "payload"
            checksum, size = _stage(source, staged, expected_size, expected_sha256)
            with _publication:
                failure = "publication_uncertain"
                receipt = _publish(root, staged, checksum, size)
        _sync_directory(temporary)
        return receipt
    except StorageError:
        raise ArchiveError("unsafe_path") from None
    except OSError, ValueError:
        raise ArchiveError(failure) from None


def private_object(path: Path) -> os.stat_result:
    info = check_private(path, directory=False)
    if info.st_nlink != 1 or info.st_mode & 0o7777 != 0o400:
        raise ArchiveError("unsafe_object")
    return info


def read_verified(root: Path, relative: str, digest: str, size: int, *, limit: int) -> bytes:
    """Read the exact bytes to decode under the same lock used for publication."""
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ArchiveError("invalid_object")
    expected = object_path(digest)
    if expected.as_posix() != relative or not 0 < size <= limit:
        raise ArchiveError("invalid_object")
    try:
        with _publication:
            path = root
            for part in expected.parent.parts:
                path = path / part
                check_private(path, directory=True)
            path = path / digest
            if private_object(path).st_size != size:
                raise ArchiveError("size_mismatch")
            with path.open("rb") as stream:
                data = stream.read(size + 1)
    except StorageError, OSError:
        raise ArchiveError("unreadable_object") from None
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ArchiveError("content_mismatch")
    return data
