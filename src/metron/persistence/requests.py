"""Request ledger. The run UUID joins an attempt to its immutable response."""

import random
import re
import time
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Literal
from uuid import UUID, uuid4

from metron.ingestion.garmin import personal
from metron.ingestion.garmin.personal import PilotError, Window
from metron.persistence import activities
from metron.persistence.database import Database
from metron.persistence.manifest import Export


class Resources:
    def __init__(self, owner: Database, batch: UUID, window: Window, *, offline: bool):
        self.owner = owner
        self.batch = batch
        self.window = window
        self.offline = offline
        self.token = None
        self.renewed = False
        self.deadline = time.monotonic() + 180

    def _plan(self, kind: str, locator: str) -> UUID:
        now = datetime.now(UTC)
        with self.owner.write() as db:
            count, until = db.execute(
                """SELECT count(*),max(retry_at) FROM metron.metron.api_attempt
                WHERE batch_id=?""",
                [self.batch],
            ).fetchall()[0]
            if count >= 50:
                raise PilotError("request_cap")
            if time.monotonic() >= self.deadline or (until and until > now):
                raise PilotError("paused")
            last = db.execute(
                """SELECT run_id FROM metron.metron.api_attempt
                WHERE batch_id=? AND kind=? AND locator=? ORDER BY ordinal DESC LIMIT 1""",
                [self.batch, kind, locator],
            ).fetchone()
            run = uuid4()
            db.execute(
                """INSERT INTO metron.metron.api_attempt
                VALUES (?,?,?,?,?,?,'planned',now(),NULL)""",
                [run, self.batch, count + 1, kind, locator, last[0] if last else None],
            )
            return run

    def _finish(self, run: UUID, result: str, delay: float = 0):
        with self.owner.write() as db:
            db.execute(
                """UPDATE metron.metron.api_attempt SET result=?,retry_at=?
                WHERE run_id=?""",
                [result, datetime.now(UTC) + timedelta(seconds=delay) if delay else None, run],
            )

    def _send(self, kind: str, locator: str, path: str):
        run = self._plan(kind, locator)
        try:
            reply = personal.request(path, self.token, self.deadline)
        except PilotError as error:
            self._finish(run, str(error))
            raise
        return run, reply

    def _login(self):
        run, response = self._send("token", "", personal.TOKEN)
        if response.status != 200 or not re.fullmatch(rb"[!-~]{1,16384}", response.data.strip()):
            self._finish(run, "auth_failed", response.delay)
            raise PilotError("auth_failed")
        self.token = response.data.strip().decode("ascii")
        self._finish(run, "issued")

    def fetch(
        self, kind: Literal["search", "original", "workouts", "detail"], locator: str
    ) -> tuple[UUID, bytes]:
        with self.owner.read() as db:
            prior = db.execute(
                """SELECT t.run_id,t.result,a.artifact_id,r.status
                FROM metron.metron.api_attempt t
                LEFT JOIN metron.metron.source_artifact a USING(run_id)
                LEFT JOIN metron.metron.ingestion_run r USING(run_id)
                WHERE batch_id=? AND kind=? AND locator=? ORDER BY t.ordinal DESC LIMIT 1""",
                [self.batch, kind, locator],
            ).fetchone()
            if prior and prior[2]:
                source = activities.artifact(db, prior[2])
                return source.artifact_id, self.owner.payload(source)
        if self.offline:
            raise PilotError(
                "unavailable" if prior and prior[1] == "http_404" else "missing_archive"
            )
        if prior and prior[3] == "running":
            # Exclusive ownership and a missing artifact establish an abandoned run.
            with self.owner.write() as db:
                db.execute(
                    """UPDATE metron.metron.ingestion_run SET status='failed',
                    finished_at=now(),error_code='interrupted' WHERE run_id=? AND status='running'
                    AND NOT EXISTS(SELECT 1 FROM metron.metron.source_artifact WHERE run_id=?)""",
                    [prior[0], prior[0]],
                )
        retries = 0
        while True:
            if not self.token:
                self._login()
            run, response = self._send(kind, locator, self.window.path(kind, locator))
            code = response.status
            if code == 200:
                spec = Export(
                    run,
                    "zip" if kind == "original" else "json",
                    None if kind == "search" else locator,
                    len(response.data),
                    kind=kind,
                )
                result = self.owner.ingest(spec, BytesIO(response.data))
                self._finish(run, "archived")
                return result.artifact_id, response.data
            if code == 401 and not self.renewed:
                self._finish(run, "http_401")
                self.token = None
                self.renewed = True
                continue
            if code == 429 or code == 0 or 500 <= code < 600:
                wait = max(response.delay, 2**retries + random.random())
                self._finish(run, f"http_{code}", wait)
                if (
                    retries >= 2
                    or (code == 429 and retries)
                    or time.monotonic() + wait >= self.deadline
                ):
                    raise PilotError("paused")
                time.sleep(wait)
                retries += 1
                continue
            self._finish(run, f"http_{code}")
            if code == 404 and kind != "search":
                raise PilotError("unavailable")
            raise PilotError("request_rejected")
