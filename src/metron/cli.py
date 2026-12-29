"""Run the development servers from a Metron checkout on macOS or Linux."""

import argparse
import asyncio
import os
import signal
import sys
from contextlib import suppress
from pathlib import Path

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


async def stop(process: asyncio.subprocess.Process, *, api: bool = False) -> None:
    # npm spawns Vite. Signal the whole session so stopping npm also frees the port.
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), timeout=5)
    except TimeoutError:
        if api:
            log("api", "Waiting for storage shutdown. Press Ctrl+C again to force exit.")
            loop = asyncio.get_running_loop()
            previous = signal.getsignal(signal.SIGINT)
            loop.add_signal_handler(signal.SIGINT, process.kill)
            try:
                await process.wait()
            finally:
                loop.remove_signal_handler(signal.SIGINT)
                signal.signal(signal.SIGINT, previous)
        else:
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
        env={
            key: value for key, value in os.environ.items() if key != "METRON_GARMIN_API_KEY_FILE"
        },
        umask=0o077,
    )
    assert process.stdout is not None

    async def stream(output: asyncio.StreamReader) -> None:
        async for line in output:
            log(name, line.decode(errors="replace").rstrip("\r\n"))

    # Drain the pipe during shutdown as well, so final logs cannot block a child.
    reader = asyncio.create_task(stream(process.stdout))
    try:
        code = await process.wait()
        await reader
        log(name, f"Exited with status {code}")
        return code
    finally:
        await stop(process, api=name == "api")
        await reader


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
    modes = parser.add_subparsers(dest="mode", required=True)
    for name in ("dev", *COMMANDS):
        modes.add_parser(name)
    start = modes.add_parser("start", help="Prepare storage, sync Garmin and start both servers")
    start.add_argument("--offline", action="store_true", help="Start without contacting Garmin")
    from metron import backfill_cli, classify_cli, import_cli, reconcile_cli, sync_cli

    reconcile_cli.configure(modes.add_parser("reconcile"))
    sync_cli.configure(modes.add_parser("sync"))
    backfill_cli.configure(modes.add_parser("backfill"))

    import_cli.configure(modes.add_parser("import"))
    classify_cli.configure(modes.add_parser("classify"))
    storage = modes.add_parser("storage", help="Offline storage maintenance")
    actions = storage.add_subparsers(dest="action", required=True)
    actions.add_parser("init")
    actions.add_parser("verify")
    actions.add_parser("migrate").add_argument("--adopt-empty", action="store_true")
    actions.add_parser("backup").add_argument("--destination", type=Path)
    actions.add_parser("verify-backup").add_argument("snapshot", type=Path)
    restore = actions.add_parser("restore")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("--to", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.mode == "start":
            from metron import start_cli

            status = start_cli.prepare(offline=args.offline, log=lambda msg: log("start", msg))
            return status if status else asyncio.run(run("dev"))
        if args.mode == "reconcile":
            return reconcile_cli.command(args)
        if args.mode in ("backfill", "sync"):
            return backfill_cli.command(args)
        if args.mode == "import":
            return import_cli.command(args)
        if args.mode == "classify":
            return classify_cli.command(args)
        if args.mode == "storage":
            return _storage(parser, args)
        return asyncio.run(run(args.mode))
    except KeyboardInterrupt:
        return 130
    except OSError as error:
        parser.exit(1, f"metron: {error}\n")


def _confirm_empty(root: Path) -> bool:
    if (root / "raw").exists():
        print("Existing archive needs reconciliation. Run storage verify after adoption.")
    return input(f"Type the full path to adopt the empty database in {root}: ") == str(root)


def _storage(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    import duckdb

    from metron.persistence.backup import BackupError, backup, restore, verify_backup
    from metron.persistence.store import StorageError, initialise, migrate
    from metron.persistence.verify import verify

    try:
        if args.action == "init":
            initialise(announce=lambda root: print(f"Initialising storage in {root}", flush=True))
            print("Storage initialised.")
        elif args.action == "migrate":
            migrate(confirm_empty=_confirm_empty if args.adopt_empty else None)
            print("Storage schema is current.")
        elif args.action == "backup":
            print(f"Backup complete {backup(args.destination).name}")
        elif args.action == "verify-backup":
            verify_backup(args.snapshot)
            print("Backup verified.")
        elif args.action == "restore":
            restore(args.snapshot, args.to)
            print("Restore verified. Select the new root explicitly to use it.")
        else:
            issues = verify()
            if issues:
                for name, count in sorted(issues.items()):
                    print(f"{name}={count}")
                return 1
            print("Storage verified.")
    except BackupError as error:
        parser.exit(1, f"Snapshot operation failed: {error}\n")
    except StorageError as error:
        parser.exit(1, f"Storage unavailable: {error.reason.value}\n")
    except FileExistsError:
        parser.exit(1, "Storage target already exists. No changes made.\n")
    except OSError, EOFError, duckdb.Error:
        parser.exit(1, "Storage operation incomplete. Check ownership and integrity.\n")
    return 0
