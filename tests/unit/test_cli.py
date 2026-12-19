import asyncio
import signal
import sys
from unittest.mock import AsyncMock, Mock, call

import pytest

from metron import cli


@pytest.mark.parametrize(("name", "colour"), [("api", 36), ("web", 35), ("web", None)])
def test_terminal_labels(
    name: str,
    colour: int | None,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.delenv("NO_COLOR", raising=False)
    if colour is None:
        monkeypatch.setenv("NO_COLOR", "1")
    cli.log(name, "ready")
    prefix = f"[{name}]"
    if colour:
        prefix = f"\033[{colour}m{prefix}\033[0m"
    assert capsys.readouterr().out == f"{prefix} ready\n"


def test_hung_child_forces_group_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    process = Mock(pid=123, wait=AsyncMock(side_effect=[TimeoutError, 0]))
    kill = Mock()
    monkeypatch.setattr(cli.os, "killpg", kill)
    asyncio.run(cli.stop(process))
    assert kill.call_args_list == [call(123, signal.SIGTERM), call(123, signal.SIGKILL)]
    assert process.wait.await_count == 2


def test_interrupt_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["metron", "dev"])
    monkeypatch.setattr(cli, "run", AsyncMock(side_effect=KeyboardInterrupt))
    assert cli.main() == 130
