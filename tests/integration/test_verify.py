from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import duckdb
import pytest

from metron.config import data_dir
from metron.persistence.database import Database
from metron.persistence.manifest import Export
from metron.persistence.store import initialise
from metron.persistence.verify import verify


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        ("corrupt", {"hash_mismatch": 1}),
        ("truncate", {"hash_mismatch": 1, "size_mismatch": 1}),
        ("missing", {"missing": 1}),
        ("path", {"invalid_path": 1}),
        ("redirect", {"unreadable": 1, "missing": 1}),
        ("unsafe", {"unsafe": 1, "missing": 1}),
        ("stray", {"unsafe": 1, "staging": 1}),
        ("orphan", {"orphan_object": 1, "invalid_run": 1}),
    ],
)
def test_offline_inventory_never_repairs(
    fault: str, expected: dict[str, int], tmp_path: Path
) -> None:
    path = initialise()
    root = data_dir()
    with closing(Database.start()) as owner:
        result = owner.ingest(Export(uuid4(), "fit"), BytesIO(b"abc"))
        target = root / result.receipt.relative_path
        if fault == "path":
            # DuckDB protects referenced objects against indexed-column edits.
            with owner.write() as db:
                saved = db.execute("SELECT * FROM metron.metron.source_artifact").fetchall()[0]
                db.execute("DELETE FROM metron.metron.source_artifact")
            with owner.write() as db:
                db.execute("UPDATE metron.metron.raw_object SET relative_path='../outside'")
                db.execute(
                    "INSERT INTO metron.metron.source_artifact VALUES (?,?,?,?,?,?,?,?)", saved
                )
        with owner.write() as db:
            match fault:
                case "corrupt" | "truncate":
                    target.chmod(0o600)
                    target.write_bytes(b"xyz" if fault == "corrupt" else b"x")
                    target.chmod(0o400)
                case "missing":
                    target.unlink()
                case "redirect":
                    target.rename(tmp_path / "outside")
                    target.symlink_to(tmp_path / "outside")
                case "unsafe":
                    target.chmod(0o600)
                case "stray":
                    (target.parent / "stray").touch()
                    (root / "tmp" / "unfinished").mkdir()
                case "orphan":
                    db.execute("DELETE FROM metron.metron.source_artifact")

    def snapshot():
        files = {
            p: (p.lstat().st_mode, p.readlink() if p.is_symlink() else p.read_bytes())
            for p in root.rglob("*")
            if p.is_file() and p != path
        }
        with duckdb.connect(str(path), read_only=True) as db:
            rows = [
                db.execute(query).fetchall()
                for query in (
                    "SELECT * FROM metron.metron.raw_object",
                    "SELECT * FROM metron.metron.source_artifact",
                    "SELECT * FROM metron.metron.ingestion_run",
                )
            ]
        return files, rows

    before = snapshot()
    assert verify() == expected
    assert snapshot() == before
