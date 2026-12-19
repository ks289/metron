from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("METRON_DATA_DIR", str(tmp_path / "metron-data"))
