"""Request ledger. The run UUID joins an attempt to its immutable response."""

import random
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from metron.ingestion.garmin import hr_profile, personal
from metron.ingestion.garmin.personal import PilotError, Window
from metron.persistence import activities, history
from metron.persistence.database import Database
from metron.persistence.manifest import Export

RESERVE = 2 * 1024**3
JOB_LIMIT = 300
SESSION_LIMIT = 150


@dataclass
class Budget:
    job: UUID
    root: Path
    count: int = 0
    deadline: float = field(default_factory=lambda: time.monotonic() + 900)
    token: str | None = field(default=None, repr=False)
    plan: UUID | None = None
    renewed: bool = False
    sync: UUID | None = None

    def usage(self, db):
        return db.execute(
            """SELECT count(*),max(retry_at)
            FROM metron.metron.api_attempt JOIN metron.metron.backfill_attempt USING(batch_id)
            JOIN metron.metron.backfill_window USING(window_id) WHERE job_id=?""",
            [self.job],
        ).fetchall()[0]

    def check(self, db, now):
        count, until = self.usage(db)
        if count >= JOB_LIMIT:
            raise PilotError("job_cap")
        if (
            self.count >= SESSION_LIMIT
            or time.monotonic() >= self.deadline
            or (until and until > now)
        ):
            raise PilotError("paused")
        if shutil.disk_usage(self.root).free < RESERVE:
            raise PilotError("disk_reserve")


class Resources:
    def __init__(
        self,
        owner: Database,
        batch: UUID,
        window: Window,
        *,
        offline: bool,
        budget: Budget | None = None,
    ):
        self.owner = owner
        self.batch = batch
        self.window = window
        self.offline = offline
        self.budget = budget
        self.token = budget.token if budget else None
        self.renewed = False
        self.deadline = (
            min(time.monotonic() + 180, budget.deadline) if budget else time.monotonic() + 180
        )

    def _plan(self, kind: str, locator: str) -> UUID:
        now = datetime.now(UTC)
        with self.owner.write() as db:
            parent = db.execute(
                """SELECT job_id,plan_id,sync_id FROM metron.metron.backfill_attempt
                JOIN metron.metron.backfill_window USING(window_id)
                LEFT JOIN metron.metron.history_job USING(job_id)
                LEFT JOIN metron.metron.sync_job USING(job_id) WHERE batch_id=?""",
                [self.batch],
            ).fetchone()
            if parent and (not self.budget or self.budget.job != parent[0]):
                raise PilotError("resume_parent_job")
            if self.budget and (parent[1] if parent else None) != self.budget.plan:
                raise PilotError("resume_history_plan")
            if parent and self.budget and parent[2] != self.budget.sync:
                raise PilotError("resume_sync")
            cooldown = db.execute("SELECT max(retry_at) FROM metron.metron.api_attempt").fetchall()[
                0
            ][0]
            if cooldown and cooldown > now:
                raise PilotError("paused")
            if self.budget:
                self.budget.check(db, now)
                if self.budget.plan:
                    slot, limit, until = db.execute(
                        """SELECT count(r.run_id),p.request_limit,
                        max(t.retry_at) FROM metron.metron.history_plan p
                        LEFT JOIN metron.metron.history_reservation r USING(plan_id)
                        LEFT JOIN metron.metron.api_attempt t USING(run_id)
                        WHERE p.plan_id=? GROUP BY p.request_limit""",
                        [self.budget.plan],
                    ).fetchall()[0]
                    if slot >= limit:
                        raise PilotError("plan_cap")
                    if until and until > now:
                        raise PilotError("paused")
            elif db.execute(
                """SELECT 1 FROM metron.metron.import_status_event
                WHERE kind='calibration' AND operation_id=?""",
                [self.batch],
            ).fetchone():
                raise PilotError("resume_calibration")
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
            if self.budget and self.budget.plan:
                db.execute(
                    "INSERT INTO metron.metron.history_reservation VALUES (?,?,?)",
                    [self.budget.plan, run, slot + 1],
                )
            history.event(db, self.batch, "request", "planned", run, kind)
            if self.budget:
                self.budget.count += 1
            return run

    def _finish(self, run: UUID, result: str, delay: float = 0):
        with self.owner.write() as db:
            db.execute(
                """UPDATE metron.metron.api_attempt SET result=?,retry_at=?
                WHERE run_id=?""",
                [result, datetime.now(UTC) + timedelta(seconds=delay) if delay else None, run],
            )
            history.event(db, self.batch, "request", result, run)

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
        if self.budget:
            self.budget.token = self.token
        self._finish(run, "issued")

    def fetch_hr_settings(self) -> tuple[UUID, bytes]:
        # Never renew the token here. A new bearer requires another owner check.
        if self.offline or not self.token:
            raise PilotError("unverified_hr_account")
        run, response = self._send("hr_zones", "v2", hr_profile.PATH)
        if response.status != 200:
            self._finish(run, f"http_{response.status}", response.delay)
            raise PilotError("hr_settings_unavailable")
        return run, response.data

    def reject_hr_settings(self, run: UUID, reason: str) -> None:
        self._finish(run, reason)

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
            if code == 401 and not self.renewed and not (self.budget and self.budget.renewed):
                self._finish(run, "http_401")
                self.token = None
                if self.budget:
                    self.budget.token = None
                    self.budget.renewed = True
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
