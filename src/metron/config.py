"""Local storage configuration. Resolving a path never creates files."""

import os
from pathlib import Path


def data_dir() -> Path:
    configured = os.getenv("METRON_DATA_DIR")
    if not configured:
        return Path.home() / "metron-data"
    path = Path(configured).expanduser()
    if not path.is_absolute():
        raise ValueError("METRON_DATA_DIR must be an absolute path")
    return path
