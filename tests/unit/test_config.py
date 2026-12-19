from pathlib import Path

import pytest

from metron.config import data_dir


@pytest.mark.parametrize("configured", [None, "", "~/runs"], ids=["unset", "empty", "home"])
def test_home_paths(monkeypatch: pytest.MonkeyPatch, configured: str | None) -> None:
    if configured is None:
        monkeypatch.delenv("METRON_DATA_DIR")
    else:
        monkeypatch.setenv("METRON_DATA_DIR", configured)
    assert data_dir() == Path.home() / ("runs" if configured else "metron-data")


def test_isolated_storage(tmp_path: Path) -> None:
    assert data_dir() == tmp_path / "metron-data"
    assert not data_dir().exists()


def test_relative_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("METRON_DATA_DIR", "data")
    with pytest.raises(ValueError, match="^METRON_DATA_DIR must be an absolute path$"):
        data_dir()
