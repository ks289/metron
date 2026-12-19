import sys
from pathlib import Path

import pytest

from metron import cli


@pytest.mark.parametrize("mode", ["api", "web", "dev"])
def test_supervise_servers(
    mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exercise real child processes without a Node install, network or fixed ports."""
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
