"""Offline reconciliation. Never resolve a path supplied by a manifest row."""

import hashlib
import re
from collections import Counter
from pathlib import Path

from metron.persistence import schema
from metron.persistence.archive import object_path
from metron.persistence.store import (
    DATABASE,
    StorageError,
    check_private,
    open_existing,
    own_directory,
    storage_root,
)


def _inspect(path: Path, expected: dict[str, tuple[str, int]], issues: Counter[str]) -> None:
    info = check_private(path, directory=False)
    if info.st_nlink != 1 or info.st_mode & 0o7777 != 0o400:
        issues["unsafe"] += 1
        return
    entry = expected.pop(path.name, None)
    if entry is None:
        issues["unregistered"] += 1
    else:
        relative, size = entry
        if relative != object_path(path.name).as_posix():
            issues["invalid_path"] += 1
        if size != info.st_size:
            issues["size_mismatch"] += 1
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != path.name:
            issues["hash_mismatch"] += 1


def _walk(
    folder: Path, depth: int, expected: dict[str, tuple[str, int]], issues: Counter[str]
) -> None:
    check_private(folder, directory=True)
    for entry in folder.iterdir():
        try:
            if depth == 3:
                if re.fullmatch("[0-9a-f]{64}", entry.name) and entry.name.startswith(folder.name):
                    _inspect(entry, expected, issues)
                else:
                    issues["unsafe"] += 1
            elif re.fullmatch(("garmin", "sha256", "[0-9a-f]{2}")[depth], entry.name):
                _walk(entry, depth + 1, expected, issues)
            else:
                issues["unsafe"] += 1
        except OSError, StorageError:
            issues["unreadable"] += 1


def _audit(root: Path, db: schema.Connection) -> Counter[str]:
    issues: Counter[str] = Counter()
    expected = {
        digest: (path, size)
        for digest, path, size in db.execute(
            "SELECT sha256,relative_path,byte_count FROM metron.metron.raw_object"
        ).fetchall()
    }
    for folder in (root / "tmp", root / "raw"):
        try:
            folder.lstat()
        except FileNotFoundError:
            continue
        if folder.name == "tmp":
            check_private(folder, directory=True)
            issues["staging"] = sum(1 for _ in folder.iterdir())
        else:
            _walk(folder, 0, expected, issues)
    issues["missing"] = len(expected)
    issues["orphan_object"] = db.execute("""SELECT count(*) FROM metron.metron.raw_object
        ANTI JOIN metron.metron.source_artifact USING(object_id)""").fetchall()[0][0]
    issues["invalid_run"] = db.execute("""SELECT count(*) FROM (
        SELECT r.run_id,r.status FROM metron.metron.ingestion_run r
        LEFT JOIN metron.metron.source_artifact a USING(run_id)
        GROUP BY r.run_id,r.status
        HAVING r.status='running'
          OR (r.status='failed' AND count(a.artifact_id)>0)
          OR (r.status='succeeded' AND (count(a.artifact_id)<>1 OR min(a.ordinal)<>0))
    )""").fetchall()[0][0]
    return +issues


def verify() -> Counter[str]:
    root = storage_root()
    with own_directory(root), open_existing(root / DATABASE, read_only=True) as db:
        schema.validate(db)
        return _audit(root, db)
