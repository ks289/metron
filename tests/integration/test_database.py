import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier, Event

import duckdb
import pytest

from metron.config import data_dir
from metron.persistence.database import Database
from metron.persistence.store import DATABASE, StorageError, initialise


@pytest.fixture
def db() -> Iterator[Database]:
    initialise()
    with closing(Database.start()) as owner:
        with owner.write() as connection:
            connection.execute("CREATE TABLE test_values (id INTEGER PRIMARY KEY)")
        yield owner


def count(db: Database) -> int:
    with db.read() as connection:
        return connection.execute("SELECT count(*) FROM test_values").fetchall()[0][0]


def test_rollback_and_restart(db: Database) -> None:
    with pytest.raises(duckdb.ConstraintException), db.write() as cursor:
        cursor.execute("INSERT INTO test_values VALUES (?)", [1])
        cursor.execute("INSERT INTO test_values VALUES (?)", [1])
    assert count(db) == 0
    with pytest.raises(duckdb.TransactionException), db.read() as cursor:
        cursor.execute("INSERT INTO test_values VALUES (2)")
    with db.write() as cursor:
        assert cursor.execute("SELECT current_setting('TimeZone')").fetchone() == ("UTC",)
        cursor.execute("INSERT INTO test_values VALUES (3)")
    db.close()
    with duckdb.connect(str(data_dir() / DATABASE), read_only=True) as connection:
        assert connection.execute("SELECT * FROM test_values").fetchall() == [(3,)]
    # Unexpected user tables are outside the recognised schema.
    with (
        closing(Database.start()) as restarted,
        pytest.raises(StorageError, match="schema_invalid"),
    ):
        restarted.check()


def test_writer_serialisation_and_snapshot(db: Database) -> None:
    waiting = Event()

    def second_write() -> None:
        waiting.set()
        with db.write() as cursor:
            cursor.execute("INSERT INTO test_values VALUES (2)")

    with ThreadPoolExecutor(max_workers=2) as pool, db.read() as snapshot:
        assert snapshot.execute("SELECT * FROM test_values").fetchall() == []
        with db.write() as cursor:
            cursor.execute("INSERT INTO test_values VALUES (1)")
            queued = pool.submit(second_write)
            assert waiting.wait(3)
            assert pool.submit(count, db).result(timeout=3) == 0
            assert not queued.done()
        queued.result(timeout=3)
        assert snapshot.execute("SELECT * FROM test_values").fetchall() == []
        assert count(db) == 2


def test_shutdown_drains_active_operation(db: Database) -> None:
    with ThreadPoolExecutor() as pool:
        with db.write() as cursor:
            closing_task = pool.submit(db.close)
            with db._state:
                assert db._state.wait_for(lambda: db._reason is not None, timeout=3)
            with pytest.raises(StorageError, match="stopping"):
                db.check()
            assert not closing_task.done()
            cursor.execute("INSERT INTO test_values VALUES (4)")
        closing_task.result(timeout=3)
    with duckdb.connect(str(data_dir() / DATABASE), read_only=True) as connection:
        assert connection.execute("SELECT * FROM test_values").fetchall() == [(4,)]


def test_second_process_cannot_open_or_reinitialise() -> None:
    path = initialise()
    with closing(Database.start()) as owner:
        owner.check()
        code = """
from metron.persistence.database import Database
from metron.persistence.store import StorageError, initialise
for operation in (Database.start().check, initialise):
    try:
        operation()
    except StorageError as error:
        print(error.reason.value)
"""
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=15
        )
        assert result.stdout.splitlines() == ["in_use", "in_use"]
    with closing(Database.start()) as next_owner:
        next_owner.check()
    assert path.exists()


def test_independent_duckdb_process_holds_native_lock() -> None:
    path = initialise()
    script = """
import duckdb, sys
with duckdb.connect(sys.argv[1]):
    print("locked", flush=True)
    sys.stdin.readline()
"""
    with subprocess.Popen(
        [sys.executable, "-c", script, str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "locked"
        try:
            with closing(Database.start()) as db, pytest.raises(StorageError, match="in_use"):
                db.check()
        finally:
            child.communicate(timeout=10)
    with closing(Database.start()) as db:
        db.check()


def test_competing_initialisers_publish_once() -> None:
    gate = Barrier(2, timeout=5)

    def attempt() -> bool:
        gate.wait()
        try:
            initialise()
        except FileExistsError:
            return False
        except StorageError as error:
            assert error.reason == "in_use"
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(attempt) for _ in range(2)]
        assert sum(task.result() for task in results) == 1
    with closing(Database.start()) as db:
        db.check()


def test_abandoned_operation_rolls_back(db: Database) -> None:
    with pytest.raises(KeyboardInterrupt), db.write() as cursor:
        cursor.execute("INSERT INTO test_values VALUES (1)")
        raise KeyboardInterrupt
    assert count(db) == 0
