"""One historical plan, one writer, one paced GET and one independent decode."""

import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from importlib.metadata import version
from itertools import zip_longest
from urllib.parse import urlencode
from uuid import UUID, uuid4

from metron.ingestion.garmin import connect, details, mapping
from metron.ingestion.garmin.personal import SEARCH, PilotError, Window
from metron.persistence import activities, backfill, garmin, history
from metron.persistence.backfill import DAY
from metron.persistence.requests import Budget, Resources
from metron.persistence.store import storage_root
from metron.persistence.verify import audit

POLICY = "children-v1/" + backfill.POLICY
LIMIT = 2750
PACE = 0.5
MINIMUM = 4_000_000_000


@dataclass(frozen=True)
class Scope:
    plan: UUID
    first: date
    last: date
    expected: int
    owner_id: str


def capacity(root):
    used = sum(p.stat().st_size for p in (root / "raw").rglob("*") if p.is_file())
    used += sum(p.stat().st_size for p in root.glob("metron.duckdb*"))
    if shutil.disk_usage(root).free < max(MINIMUM, 2 * 1024**3 + 256 * 1024**2 + 4 * used):
        raise PilotError("disk_reserve")


def create(owner, first, last, expected, baseline):
    capacity(storage_root())
    plan = uuid4()
    with owner.write() as db:
        if db.execute("SELECT 1 FROM metron.metron.history_plan").fetchone():
            raise PilotError("resume_history_plan")
        [(account,)] = db.execute("SELECT account_id FROM metron.metron.garmin_account").fetchall()
        if not first <= baseline[0] <= baseline[1] <= last or last >= date.today():
            raise PilotError("invalid_range")
        db.execute(
            "INSERT INTO metron.metron.history_plan VALUES (?,?,?,?,?,?,?,now())",
            [plan, account, first, last, expected, POLICY, LIMIT],
        )
        history.event(db, plan, "plan", "created")
        ordinal = 0
        end = last
        # Preserve the accepted block boundaries and exact year checkpoints.
        while end >= first:
            start = max(first, end - 27 * DAY, date(end.year, 1, 1))
            for boundary in (baseline[0], baseline[1] + DAY):
                if start < boundary <= end:
                    start = boundary
            job = backfill.create_job(db, start, end)
            ordinal += 1
            db.execute("INSERT INTO metron.metron.history_job VALUES (?,?,?)", [plan, ordinal, job])
            history.event(db, plan, "child", "planned", job)
            end = start - DAY
    return plan


def load(db, plan):
    row = db.execute(
        """SELECT first_day,last_day,expected_rows,owner_id,policy,request_limit
        FROM metron.metron.history_plan JOIN metron.metron.garmin_account USING(account_id)
        WHERE plan_id=?""",
        [plan],
    ).fetchone()
    if not row or row[4:] != (POLICY, LIMIT):
        raise PilotError("incompatible_plan")
    scope = Scope(plan, *row[:4])
    jobs = db.execute(
        """SELECT j.job_id,j.first_day,j.last_day FROM metron.metron.history_job h
        JOIN metron.metron.backfill_job j USING(job_id)
        JOIN metron.metron.history_plan p USING(plan_id)
        WHERE h.plan_id=? AND j.account_id=p.account_id ORDER BY ordinal""",
        [plan],
    ).fetchall()
    end = scope.last
    for _, a, b in jobs:
        if end != b:
            raise PilotError("invalid_partition")
        end = a - DAY
    if end != scope.first - DAY:
        raise PilotError("invalid_partition")
    return scope, jobs


@dataclass(frozen=True)
class Inclusive(Window):
    def path(self, kind, locator):
        if kind == "search" and locator.startswith("edge:"):
            _, order, offset = locator.split(":")
            return (
                SEARCH
                + "?"
                + urlencode(
                    dict(
                        activityType="running",
                        endDate=self.last,
                        sortBy="startLocal",
                        sortOrder=order,
                        excludeChildren="false",
                        start=offset,
                        limit=1,
                    )
                )
            )
        return super().path(kind, locator).replace("excludeChildren=true", "excludeChildren=false")


class PlanBudget(Budget):
    next_start = 0.0


class Source(Resources):
    budget: PlanBudget

    def _plan(self, kind, locator):
        delay = self.budget.next_start - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        run = super()._plan(kind, locator)
        self.budget.next_start = time.monotonic() + PACE
        return run

    def fetch(self, kind, locator):
        self.token = self.budget.token
        return super().fetch(kind, locator)


def anchor(db, job):
    # Dense splitting replaces the newest leaf. The original root retains the edge probes.
    return db.execute(
        """SELECT batch_id FROM metron.metron.backfill_window
        JOIN metron.metron.backfill_attempt USING(window_id)
        WHERE job_id=? AND parent_id IS NULL AND generation=1
        ORDER BY last_day DESC LIMIT 1""",
        [job],
    ).fetchall()[0][0]


def edges(owner, scope, batch, budget, offline):
    r = Source(
        owner,
        batch,
        Inclusive(str(scope.first), str(scope.last)),
        offline=offline,
        budget=budget,
    )

    def edge(order, index):
        page, data = r.fetch("search", f"edge:{order}:{index}")
        rows = connect.decode(data, list)
        if not rows:
            return None
        if len(rows) != 1 or not isinstance(rows[0], dict):
            raise PilotError("invalid_page")
        e = connect.Entry(page, 0, rows[0])
        if e.owner() != scope.owner_id:
            raise PilotError("owner_conflict")
        return e.check(r.window), e.row["startTimeLocal"][:10]

    oldest = edge("asc", 0)
    newest = edge("desc", 0)
    tail = edge("asc", scope.expected - 1)
    if (
        not oldest
        or oldest[1] != str(scope.first)
        or not newest
        or newest[1] != str(scope.last)
        or not tail
        or tail[1] != newest[1]
        or edge("asc", scope.expected)
    ):
        raise PilotError("boundary_drift")


def source(owner, p, budget, offline=False):
    return Source(
        owner, p.batch, Inclusive(str(p.first), str(p.last)), offline=offline, budget=budget
    )


def reuse(db, owner, entry, external, item):
    # Reuse only an exact search row from an already selected personal observation.
    row = db.execute(
        """SELECT o.observation_id,o.page_id,o.position FROM metron.metron.source_identity s
        JOIN metron.metron.connect_selection c USING(activity_id)
        JOIN metron.metron.connect_observation o USING(observation_id)
        WHERE s.external_id=? AND c.selection_no=(SELECT max(selection_no)
            FROM metron.metron.activity_selection WHERE activity_id=s.activity_id)""",
        [external],
    ).fetchone()
    if not row:
        return False
    prior = connect.decode(owner.payload(activities.artifact(db, row[1])), list)[row[2]]
    if entry.row != prior:
        return False
    db.execute(
        """UPDATE metron.metron.api_item SET state='duplicate',observation_id=?
        WHERE item_id=?""",
        [row[0], item],
    )
    return True


def discover(owner, p, budget, scope):
    r = source(owner, p, budget)
    try:
        entries = garmin._window_entries(r)
    except PilotError as exc:
        if str(exc) != "dense_window" or p.first == p.last:
            raise
        with owner.write() as db:
            backfill._split(db, budget.job, p)
        return None
    if any(e.owner() != scope.owner_id for e in entries.values()):
        raise PilotError("owner_conflict")
    with owner.read() as db:
        previous = db.execute(
            """SELECT external_id FROM metron.metron.api_item
            JOIN metron.metron.backfill_attempt USING(batch_id)
            JOIN metron.metron.backfill_window USING(window_id)
            JOIN metron.metron.history_job USING(job_id)
            WHERE plan_id=? AND batch_id<>?""",
            [scope.plan, p.batch],
        ).fetchall()
        if any(x in entries for (x,) in previous):
            raise PilotError("overlapping_ids")
    items = garmin._plan_items(owner, p.batch, entries)
    queue = []
    with owner.write() as db:
        for external, entry in entries.items():
            item, state = items[external]
            if state == "queued" and not reuse(db, owner, entry, external, item):
                queue.append((r, item, external, entry))
        history.capture(db, "api_item", p.batch)
    return r, entries, queue


def issue(owner, item, reason):
    state = "unavailable" if reason in ("unavailable", "original_404", "detail_404") else "failed"
    if reason == "identity_review":
        state = reason
    with owner.write() as db:
        db.execute(
            "UPDATE metron.metron.api_item SET state=?,issue=? WHERE item_id=?",
            [state, reason, item],
        )
        history.capture(db, "api_item")


def commit(owner, pending):
    if not pending:
        return
    item, external, account, bundle, future = pending
    try:
        garmin._store(
            owner, item, external, account, bundle, new=False, target=None, decoded=future.result()
        )
    except PilotError as error:
        if str(error) not in ("identity_review", "identity_conflict"):
            raise
        issue(owner, item, str(error))
    except mapping.MappingError as error:
        if str(error) in ("replay_drift", "missing_summary"):
            raise
        issue(owner, item, str(error))


def cached_processing(db, account, external, digest):
    # A FIT hash alone cannot establish the owner or the processing contract.
    return db.execute(
        """SELECT s.activity_id,p.processing_id FROM metron.metron.source_identity s
        JOIN metron.metron.source_revision r USING(activity_id)
        JOIN metron.metron.processing_run p USING(revision_id)
        JOIN metron.metron.detail_coverage USING(processing_id)
        WHERE s.provider='garmin' AND s.account_id=? AND s.external_id=? AND r.fit_sha256=?
        AND p.status='succeeded' AND p.decoder_name=? AND p.decoder_version=?
        AND p.mapping_version=?""",
        [
            account,
            external,
            digest,
            activities.DECODER,
            version(activities.DECODER),
            details.VERSION,
        ],
    ).fetchone()


def process(owner, queues):
    # Interleave two windows in stable order. Only bytes cross the worker boundary.
    pending = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        for group in zip_longest(*queues):
            for work in group:
                if work is None:
                    continue
                r, item, external, entry = work
                try:
                    try:
                        account, bundle = garmin.prepare(r, entry, external, 1, False)
                    finally:
                        commit(owner, pending)
                        pending = None
                    with owner.read() as db:
                        member = owner.read_member(activities.artifact(db, bundle.original))
                        cached = (
                            cached_processing(db, account, external, member.digest)
                            if r.budget.sync
                            else None
                        )
                    if cached:
                        garmin._store(
                            owner,
                            item,
                            external,
                            account,
                            bundle,
                            new=False,
                            target=None,
                            cached=cached,
                        )
                    else:
                        pending = (
                            item,
                            external,
                            account,
                            bundle,
                            pool.submit(details.decode, member.data),
                        )
                except (PilotError, mapping.MappingError) as exc:
                    if isinstance(exc, PilotError) and str(exc) not in (
                        "multisport_review",
                        "sport_review",
                        "identity_review",
                        "identity_conflict",
                        "unavailable",
                        "invalid_detail",
                        "invalid_measurement",
                    ):
                        raise
                    if str(exc) in ("replay_drift", "missing_summary"):
                        raise
                    reason = str(exc)
                    if reason == "unavailable" and r.budget.sync:
                        with owner.read() as db:
                            kind = db.execute(
                                """SELECT kind FROM metron.metron.api_attempt WHERE batch_id=?
                                AND locator=? ORDER BY ordinal DESC LIMIT 1""",
                                [r.batch, external],
                            ).fetchall()[0][0]
                        reason = kind + "_404"
                    issue(owner, item, reason)
        commit(owner, pending)


def state(db, op, kind):
    return db.execute(
        """SELECT state FROM metron.metron.import_status_event
        WHERE operation_id=? AND kind=? ORDER BY event_no DESC LIMIT 1""",
        [op, kind],
    ).fetchall()[0][0]


def run_job(owner, scope, job, budget):
    budget.job = job
    while True:
        capacity(budget.root)
        with owner.read() as db:
            parts = backfill.parts(db, job)
        pending = [p for p in parts if p.state not in ("verified", "review")]
        if not pending:
            result = "verified" if all(p.state == "verified" for p in parts) else "review"
            with owner.write() as db:
                history.event(db, job, "job", result)
                history.event(db, scope.plan, "child", result, job)
            return
        active = []
        for p in pending[:2]:
            with owner.write() as db:
                history.event(db, job, "window", "running", p.id)
            discovered = discover(owner, p, budget, scope)
            if discovered is None:
                break
            active.append((p, *discovered))
        process(owner, [q for _, _, _, q in active])
        for p, r, entries, _ in active:
            backfill._compare(r, entries)
            with owner.write() as db:
                result = "verified" if backfill._clean(db, p.batch) else "review"
                history.event(db, job, "window", result, p.id)


def recover(db, pending):
    for run, batch, artifact in pending:
        outcome = "archived" if artifact else "interrupted"
        db.execute("UPDATE metron.metron.api_attempt SET result=? WHERE run_id=?", [outcome, run])
        history.event(db, batch, "request", outcome, run)


def execute(owner, plan):
    root = storage_root()
    capacity(root)
    with owner.read() as db:
        scope, jobs = load(db, plan)
        if audit(root, db):
            raise PilotError("audit_failed")
        first = anchor(db, jobs[0][0])
    budget = PlanBudget(jobs[0][0], root, plan=plan)
    with owner.write() as db:
        # Exclusive ownership guarantees no earlier requester is still in flight.
        # Keep its slot even when no response was received before interruption.
        pending = db.execute(
            """SELECT t.run_id,t.batch_id,a.artifact_id
            FROM metron.metron.history_reservation r JOIN metron.metron.api_attempt t USING(run_id)
            LEFT JOIN metron.metron.source_artifact a USING(run_id)
            WHERE plan_id=? AND result='planned'""",
            [plan],
        ).fetchall()
        recover(db, pending)
        history.event(db, plan, "plan", "running")
    try:
        edges(owner, scope, first, budget, False)
        for job, a, _ in jobs:
            with owner.read() as db:
                done = state(db, job, "job") in ("verified", "review")
                snapshot = db.execute(
                    """SELECT 1 FROM metron.metron.import_status_event
                    WHERE operation_id=? AND subject_id=? AND kind='snapshot'
                    AND state='verified'""",
                    [plan, job],
                ).fetchone()
            if not done:
                with owner.write() as db:
                    history.event(db, job, "job", "running")
                run_job(owner, scope, job, budget)
            if not snapshot and (a == scope.first or (a.month, a.day) == (1, 1)):
                with owner.write() as db:
                    history.event(db, plan, "plan", "checkpoint", job)
                return job
        return None
    except (Exception, KeyboardInterrupt) as exc:
        code = str(exc) if isinstance(exc, PilotError) else "interrupted"
        with owner.write() as db:
            history.event(db, plan, "plan", "paused", reason=code)
        raise


def progress(db, plan):
    scope, jobs = load(db, plan)
    count = db.execute(
        "SELECT count(*) FROM metron.metron.history_reservation WHERE plan_id=?", [plan]
    ).fetchall()[0][0]
    completed = sum(state(db, j, "job") in ("verified", "review") for j, _, _ in jobs)
    rows = db.execute(
        """SELECT state,issue,count(*) FROM metron.metron.api_item
        JOIN metron.metron.backfill_attempt USING(batch_id)
        JOIN metron.metron.backfill_window USING(window_id)
        JOIN metron.metron.history_job USING(job_id) WHERE plan_id=? GROUP BY ALL""",
        [plan],
    ).fetchall()
    status = state(db, plan, "plan")
    print(
        f"plan={plan} {status} jobs={completed}/{len(jobs)} attempts={count}/{LIMIT}",
        f"items={sum(r[2] for r in rows)}/{scope.expected}",
        flush=True,
    )
    for outcome, reason, total in rows:
        print(outcome, reason or "", total)
    return 0 if status == "verified" else 2


def verify(owner, plan, *, replay=False):
    """Reconcile the pinned range and every leaf without requiring a live session."""
    root = storage_root()
    with owner.read() as db:
        scope, jobs = load(db, plan)
        if audit(root, db):
            raise PilotError("audit_failed")
        first = anchor(db, jobs[0][0])
        leaves = [p for job, _, _ in jobs for p in backfill.parts(db, job)]
        if any(p.state not in ("verified", "review") for p in leaves):
            raise PilotError("unfinished_plan")
        reserved = db.execute(
            """SELECT count(*),coalesce(max(slot),0)
            FROM metron.metron.history_reservation WHERE plan_id=?""",
            [plan],
        ).fetchall()[0]
        linked = db.execute(
            """SELECT count(*), count(r.run_id)
            FROM metron.metron.api_attempt t
            JOIN metron.metron.backfill_attempt USING(batch_id)
            JOIN metron.metron.backfill_window USING(window_id)
            JOIN metron.metron.history_job h USING(job_id)
            LEFT JOIN metron.metron.history_reservation r
                ON t.run_id=r.run_id AND h.plan_id=r.plan_id
            WHERE h.plan_id=?""",
            [plan],
        ).fetchall()[0]
        if linked != reserved or linked[0] != linked[1] or linked[0] > LIMIT:
            raise PilotError("reservation_drift")
    budget = PlanBudget(jobs[0][0], root, plan=plan)
    edges(owner, scope, first, budget, True)
    seen = set()
    clean = True
    for p in leaves:
        r = source(owner, p, budget, offline=True)
        entries = garmin._window_entries(r)
        backfill._compare(r, entries)
        if seen.intersection(entries):
            raise PilotError("overlapping_ids")
        if any(e.owner() != scope.owner_id for e in entries.values()):
            raise PilotError("owner_conflict")
        seen.update(entries)
        with owner.read() as db:
            items = db.execute(
                """SELECT external_id,state,observation_id
               FROM metron.metron.api_item WHERE batch_id=?""",
                [p.batch],
            ).fetchall()
        if {x for x, _, _ in items} != entries.keys():
            raise PilotError("incomplete_items")
        observed = 0
        for _, result, obs in items:
            if result in ("approved", "duplicate", "new_recording"):
                if not obs:
                    raise PilotError("missing_observation")
            else:
                clean = False
            observed += int(obs is not None)
        if replay and garmin.replay(owner, p.batch) != observed:
            raise PilotError("incomplete_replay")
    print(
        f"days={(scope.last - scope.first).days + 1} windows={len(leaves)}",
        f"distinct={len(seen)} expected={scope.expected}",
    )
    return 0 if clean and len(seen) == scope.expected else 2
