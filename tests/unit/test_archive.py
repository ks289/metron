from io import BytesIO
from pathlib import Path

import pytest

from metron.persistence.archive import ArchiveError, _stage


@pytest.mark.parametrize(
    ("payload", "size", "digest"), [(b"", None, None), (b"x", 2, None), (b"x", None, "0" * 64)]
)
def test_reject_incomplete(
    tmp_path: Path, payload: bytes, size: int | None, digest: str | None
) -> None:
    with pytest.raises(ArchiveError, match="invalid_payload"):
        _stage(BytesIO(payload), tmp_path / "staged", size, digest)


def test_bounded_copy(tmp_path: Path) -> None:
    class Bounded(BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            assert size is not None and 0 < size < 1_000_000
            return super().read(size)

    staged = tmp_path / "payload"
    assert _stage(Bounded(b"a" * 1_000_000), staged, None, None) == (
        "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0",
        1_000_000,
    )
