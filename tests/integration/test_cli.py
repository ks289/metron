import sys
from pathlib import Path

import pytest

from metron import cli
from metron.config import data_dir
from metron.persistence.store import initialise


@pytest.mark.parametrize("mode", ["api", "web", "dev", "start"])
def test_supervise_servers(
    mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exercise real child processes without a Node install, network or fixed ports."""
    if mode == "start":
        initialise()
        monkeypatch.setattr(sys, "argv", ["metron", "start", "--offline"])
        mode = "dev"
    else:
        monkeypatch.setattr(sys, "argv", ["metron", mode])
    ready = tmp_path / "web-ready"
    stub = """
import sys, time
from pathlib import Path
mode, name, path = sys.argv[1:]
print("ready", flush=True)
print("log", file=sys.stderr, flush=True)
if mode == "dev":
    marker = Path(path)
    if name == "web":
        marker.touch()
        time.sleep(10)
    for _ in range(500):
        if marker.exists():
            sys.exit(7)
        time.sleep(0.01)
    sys.exit(8)
"""
    for name in cli.COMMANDS:
        command = (sys.executable, "-c", stub, mode, name, str(ready))
        monkeypatch.setitem(cli.COMMANDS, name, command)
    assert cli.main() == (7 if mode == "dev" else 0)
    output = capsys.readouterr().out
    for name in cli.COMMANDS:
        for line in ("ready", "log"):
            assert (f"[{name}] {line}" in output) == (mode in ("dev", name))


def test_missing_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["metron", "web"])
    monkeypatch.setitem(cli.COMMANDS, "web", ("/missing/metron-test-only",))
    with pytest.raises(SystemExit, match="1"):
        cli.main()


def test_initialise_inbox_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = data_dir()
    root.mkdir(mode=0o700)
    inbox = root / "inbox"
    inbox.mkdir()
    original = inbox / "original.fit"
    original.write_bytes(b"original")
    monkeypatch.setattr(sys, "argv", ["metron", "storage", "init"])
    assert cli.main() == 0
    target = root / "metron.duckdb"
    assert target.stat().st_mode & 0o777 == 0o600
    identity = target.stat().st_ino
    with pytest.raises(SystemExit, match="1"):
        cli.main()
    assert "already exists" in capsys.readouterr().err
    assert original.read_bytes() == b"original"
    assert target.stat().st_ino == identity


@pytest.mark.parametrize(
    "layout", ["missing_parent", "raw", "backups", "metron.duckdb.wal", "other"]
)
def test_init_refuses_unsafe_layout(
    layout: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "store"
    if layout != "missing_parent":
        root.mkdir(mode=0o700)
        (root / layout).touch()
    else:
        root = root / "missing"
    monkeypatch.setenv("METRON_DATA_DIR", str(root))
    monkeypatch.setattr(sys, "argv", ["metron", "storage", "init"])
    with pytest.raises(SystemExit, match="1"):
        cli.main()
    assert not (root / "metron.duckdb").exists()
