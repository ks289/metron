"""Run the development servers from a Metron checkout on macOS or Linux."""

import argparse
import asyncio
import os
import signal
import sys
from contextlib import suppress

COMMANDS = {
    "api": (
        sys.executable,
        "-m",
        "uvicorn",
        "metron.api.main:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
        "--workers",
        "1",
    ),
    "web": ("npm", "--prefix", "frontend", "run", "dev"),
}


def log(name: str, message: str) -> None:
    prefix = f"[{name}]"
    if sys.stdout.isatty() and "NO_COLOR" not in os.environ:
        colour = 36 if name == "api" else 35
        prefix = f"\033[{colour}m{prefix}\033[0m"
    print(prefix, message, flush=True)


async def stop(process: asyncio.subprocess.Process) -> None:
    # npm spawns Vite. Signal the whole session so stopping npm also frees the port.
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), timeout=5)
    except TimeoutError:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()


async def serve(name: str, command: tuple[str, ...]) -> int:
    process = await asyncio.create_subprocess_exec(
        *command,
        start_new_session=True,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        assert process.stdout is not None
        async for line in process.stdout:
            log(name, line.decode(errors="replace").rstrip("\r\n"))
        code = await process.wait()
        log(name, f"Exited with status {code}")
        return code
    finally:
        await stop(process)


async def run(mode: str) -> int:
    loop = asyncio.get_running_loop()
    shutdown = asyncio.Event()
    loop.add_signal_handler(signal.SIGTERM, shutdown.set)
    servers = [
        asyncio.create_task(serve(name, cmd))
        for name, cmd in COMMANDS.items()
        if mode in ("dev", name)
    ]
    terminate = asyncio.create_task(shutdown.wait())
    tasks = [*servers, terminate]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        return max((abs(task.result()) for task in servers if task in done), default=0)
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def main() -> int:
    parser = argparse.ArgumentParser(prog="metron")
    parser.add_argument("mode", choices=("dev", *COMMANDS), help="dev starts both servers")
    try:
        return asyncio.run(run(parser.parse_args().mode))
    except KeyboardInterrupt:
        return 130
    except OSError as error:
        parser.exit(1, f"metron: {error}\n")
