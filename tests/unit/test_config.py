from pathlib import Path

import pytest

from metron.config import data_dir


def test_isolated_storage(tmp_path: Path) -> None:
    assert data_dir() == tmp_path / "metron-data"
    assert not data_dir().exists()


def test_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("METRON_DATA_DIR")
    assert data_dir() == Path.home() / "metron-data"


def test_relative_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("METRON_DATA_DIR", "data")
    with pytest.raises(ValueError, match="absolute"):
        data_dir()
