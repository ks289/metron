import os
from collections.abc import Iterator
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, mock_open

import pytest

from metron.config import data_dir
from metron.persistence import archive
from metron.persistence.archive import ArchiveError
from metron.persistence.database import Database
from metron.persistence.store import initialise


@pytest.fixture
def owner() -> Iterator[Database]:
    initialise()
    with closing(Database.start()) as db:
        yield db


@pytest.mark.parametrize("fault", ["different", "longer", "linked", "writable", "symlink"])
def test_preserve_conflict(owner: Database, fault: str) -> None:
    payload = b"original"
    target = data_dir() / owner.archive(BytesIO(payload)).relative_path
    if fault == "linked":
        os.link(target, data_dir() / "extra")
    elif fault == "symlink":
        target.rename(data_dir() / "actual")
        target.symlink_to(data_dir() / "actual")
    else:
        target.chmod(0o600)
        if fault != "writable":
            target.write_bytes(b"modified" if fault == "different" else payload + b"x")
            target.chmod(0o400)
    before = target.read_bytes()
    with pytest.raises(ArchiveError, match="content_mismatch|unsafe_object|unsafe_path"):
        owner.archive(BytesIO(payload))
    assert target.read_bytes() == before and target.is_symlink() == (fault == "symlink")
    assert not list((data_dir() / "tmp").iterdir())


@pytest.mark.parametrize("folder", ["tmp", "raw"])
def test_reject_redirect(owner: Database, folder: str, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    (data_dir() / folder).symlink_to(outside)
    with pytest.raises(ArchiveError, match="unsafe_path"):
        owner.archive(BytesIO(b"private"))
    assert not list(outside.iterdir())


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("read", "staging_failed"),
        ("write", "staging_failed"),
        ("flush", "staging_failed"),
        ("verify", "staging_mismatch"),
        ("link", "publication_uncertain"),
        ("sync", "publication_uncertain"),
    ],
)
def test_failure_boundary(
    owner: Database, fault: str, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"private"
    source = BytesIO(payload)
    failure = OSError("private details")
    with monkeypatch.context() as patch:
        if fault == "read":
            patch.setattr(source, "read", Mock(side_effect=[payload, RuntimeError("private")]))
        elif fault == "verify":
            patch.setattr(
                archive.hashlib, "file_digest", Mock(return_value=archive.hashlib.sha256())
            )
        elif fault == "sync":
            patch.setattr(archive, "_sync_directory", Mock(side_effect=failure))
        elif fault == "write":
            output = mock_open()
            output.return_value.write.side_effect = failure
            patch.setattr(archive, "open", output, raising=False)
        elif fault == "flush":
            patch.setattr(os, "fsync", Mock(side_effect=failure))
        else:
            patch.setattr(os, "link", Mock(side_effect=failure))
        with pytest.raises(ArchiveError) as caught:
            owner.archive(source)
    assert str(caught.value) == reason
    assert not list((data_dir() / "tmp").iterdir())
    files = [p for p in (data_dir() / "raw").rglob("*") if p.is_file()]
    assert [p.read_bytes() for p in files] == ([payload] if fault == "sync" else [])
    assert owner.archive(BytesIO(payload)).outcome == ("reused" if fault == "sync" else "installed")
