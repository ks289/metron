import subprocess
from pathlib import Path


def test_git_excludes_local_files() -> None:
    paths = [
        "data/raw/activity.json",
        "metron-data/backups/archive",
        "test.duckdb.wal",
        "example.fit",
        ".env.local",
        ".garth/oauth.json",
        "frontend/node_modules/package",
    ]
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", *paths],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == paths
