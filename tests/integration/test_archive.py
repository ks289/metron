from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from threading import Barrier
from zipfile import ZipFile

from metron.config import data_dir
from metron.persistence.archive import Receipt
from metron.persistence.database import Database
from metron.persistence.store import initialise


def wrapped(comment: bytes) -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("synthetic.fit", b"fixture")
        archive.comment = comment
    return stream.getvalue()


def test_retry_after_restart_and_repacked_zip() -> None:
    initialise()
    root = data_dir()
    inbox = root / "inbox" / "garmin"
    inbox.mkdir(parents=True)
    source = inbox / "sample.zip"
    original = wrapped(b"first")
    source.write_bytes(original)
    digest = sha256(original).hexdigest()
    with closing(Database.start()) as owner, source.open("rb") as stream:
        first = owner.archive(stream, expected_size=len(original), expected_sha256=digest)
        assert first == Receipt(
            (root / "raw" / "garmin" / "sha256" / digest[:2] / digest).relative_to(root),
            digest,
            len(original),
            "installed",
        )
    assert source.read_bytes() == original
    source.unlink()
    saved = root / first.relative_path
    inode = saved.stat().st_ino
    assert saved.read_bytes() == original
    assert saved.stat().st_mode & 0o777 == 0o400
    assert all(p.stat().st_mode & 0o777 == 0o700 for p in saved.parents if p.is_relative_to(root))
    with closing(Database.start()) as owner:
        again = owner.archive(BytesIO(original))
        assert again == Receipt(first.relative_path, digest, len(original), "reused")
        changed = wrapped(b"second")
        other = owner.archive(BytesIO(changed))
    assert other.outcome == "installed"
    assert (root / other.relative_path).read_bytes() == changed
    assert saved.stat().st_ino == inode and saved.read_bytes() == original
    assert not list((root / "tmp").iterdir())


def test_two_publishers() -> None:
    initialise()
    ready = Barrier(2)

    class Together(BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            chunk = super().read(size)
            if not chunk:
                ready.wait(timeout=5)
            return chunk

    with closing(Database.start()) as owner, ThreadPoolExecutor(2) as pool:
        receipts = list(pool.map(owner.archive, [Together(b"same"), Together(b"same")]))
    assert sorted(r.outcome for r in receipts) == ["installed", "reused"]
    assert receipts[0].relative_path == receipts[1].relative_path
    assert (data_dir() / receipts[0].relative_path).stat().st_nlink == 1
