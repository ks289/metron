"""Offline full snapshots. Read paths from the filesystem, never from JSON."""

import hashlib
import json
import os
import re
import shutil
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import duckdb

from metron.persistence import schema
from metron.persistence.archive import sync_directory
from metron.persistence.store import (
    CHECKOUT,
    DATABASE,
    INCOMPLETE,
    MANIFEST,
    SNAPSHOT_NAME,
    check_private,
    file_identity,
    open_existing,
    own_directory,
    storage_root,
)
from metron.persistence.verify import audit

type Inventory = dict[str, tuple[int, str]]


class BackupError(Exception):
    """Safe diagnostic for the offline CLI."""


def _path(path: Path) -> Path:
    if not path.is_absolute() or ".." in path.parts:
        raise BackupError("unsafe_path")
    for part in (path, *path.parents):
        if part.is_symlink():
            raise BackupError("unsafe_path")
    if path in (Path(path.anchor), Path.home().resolve()) or path.is_relative_to(CHECKOUT):
        raise BackupError("unsafe_path")
    return path


def _outside_store(path: Path) -> None:
    for parent in (path, *path.parents):
        if any(
            os.path.lexists(parent / name)
            for name in (DATABASE, MANIFEST, INCOMPLETE, DATABASE + ".wal")
        ):
            raise BackupError("overlap")


def _inventory(root: Path, *, extras: set[str]) -> Inventory:
    result = {}

    def visit(folder: Path, depth: int) -> None:
        for item in folder.iterdir():
            if depth == 0 and item.name in extras:
                continue
            if depth < 4 and re.fullmatch(
                ("raw", "garmin", "sha256", "[a-f0-9]{2}")[depth], item.name
            ):
                check_private(item, directory=True)
                visit(item, depth + 1)
                continue
            if not (depth == 0 and item.name == DATABASE) and not (
                depth == 4
                and re.fullmatch("[a-f0-9]{64}", item.name)
                and item.name.startswith(folder.name)
            ):
                raise BackupError("unexpected_entry")
            file_identity(item)
            with item.open("rb") as stream:
                result[item.relative_to(root).as_posix()] = (
                    item.stat().st_size,
                    hashlib.file_digest(stream, "sha256").hexdigest(),
                )

    visit(root, 0)
    if DATABASE not in result:
        raise BackupError("missing_database")
    return result


LEGACY_SCHEMAS = (6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)


def _audit(root: Path) -> int:
    with open_existing(root / DATABASE, read_only=True) as db:
        current = schema.version(db, schema.scripts())
        # Restore supported older catalogues unchanged before explicit migration.
        if current not in LEGACY_SCHEMAS:
            schema.validate(db)
        if audit(root, db):
            raise BackupError("audit_failed")
        return current


def _manifest(identifier: str, inventory: Inventory, revision: int) -> bytes:
    # One canonical representation also rejects duplicate keys and unexpected metadata.
    metadata = dict(
        format=1,
        snapshot_id=identifier,
        created_utc=identifier.split("_")[0],
        application=version("metron"),
        duckdb=duckdb.__version__,
        schema=revision,
        file_count=len(inventory),
        files=inventory,
    )
    return json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode()


def _verified(root: Path) -> Inventory:
    if not SNAPSHOT_NAME.fullmatch(root.name):
        raise BackupError("invalid_snapshot_id")
    manifest = root / MANIFEST
    file_identity(manifest)
    inventory = _inventory(root, extras={MANIFEST})
    candidates = {
        v: _manifest(root.name, inventory, v) for v in {*LEGACY_SCHEMAS, len(schema.CATALOGUES)}
    }
    with manifest.open("rb") as stream:
        actual = stream.read(max(map(len, candidates.values())) + 1)
    if actual not in candidates.values() or candidates.get(_audit(root)) != actual:
        raise BackupError("incompatible_or_damaged")
    return inventory


def verify_backup(snapshot: Path) -> None:
    with own_directory(_path(snapshot), snapshot=True):
        _verified(snapshot)


def _copy(source: Path, target: Path, inventory: Inventory, *, restoring: bool) -> None:
    if shutil.disk_usage(target.parent).free < sum(size for size, _ in inventory.values()):
        raise BackupError("insufficient_space")
    target.mkdir(mode=0o700)
    with own_directory(target, snapshot=not restoring):
        if any(target.iterdir()):
            raise BackupError("occupied")
        marker = target / INCOMPLETE
        marker.touch(mode=0o600, exist_ok=False)
        sync_directory(target)
        sync_directory(target.parent)
        directories = {target}
        for relative, (size, checksum) in inventory.items():
            dest = target / relative
            parent = target
            for part in Path(relative).parent.parts:
                parent = parent / part
                if parent not in directories:
                    parent.mkdir(mode=0o700)
                    directories.add(parent)
            digest = hashlib.sha256()
            with (source / relative).open("rb") as stream, dest.open("xb") as output:
                os.fchmod(output.fileno(), 0o600 if relative == DATABASE else 0o400)
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if dest.stat().st_size != size or digest.hexdigest() != checksum:
                raise BackupError("source_changed")
        for folder in sorted(directories, key=lambda p: len(p.parts), reverse=True):
            sync_directory(folder)
        if _inventory(target, extras={INCOMPLETE}) != inventory:
            raise BackupError("copy_mismatch")
        revision = _audit(target)
        if not restoring:
            with marker.open("wb") as stream:
                stream.write(_manifest(target.name, inventory, revision))
                stream.flush()
                os.fsync(stream.fileno())
            os.link(marker, target / MANIFEST)
            sync_directory(target)
        marker.unlink()
        sync_directory(target)


def backup(destination: Path | None = None) -> Path:
    root = storage_root()
    with own_directory(root):
        for name in ("inbox", "tmp", "backups"):
            path = root / name
            if os.path.lexists(path) and (path.is_symlink() or not path.is_dir()):
                raise BackupError("unsafe_path")
        inventory = _inventory(root, extras={"inbox", "tmp", "backups"})
        _audit(root)
        parent = _path(destination or root / "backups")
        if parent != root / "backups":
            _outside_store(parent)
            if root.is_relative_to(parent):
                raise BackupError("overlap")
        parent.mkdir(mode=0o700, exist_ok=True)
        check_private(parent, directory=True)
        sync_directory(parent.parent)
        target = parent / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ_") + uuid4().hex)
        _copy(root, target, inventory, restoring=False)
        return target


def restore(snapshot: Path, target: Path) -> None:
    _outside_store(_path(target))
    if SNAPSHOT_NAME.fullmatch(target.name):
        raise BackupError("unsafe_path")
    with own_directory(_path(snapshot), snapshot=True):
        inventory = _verified(snapshot)
        _copy(snapshot, target, inventory, restoring=True)
