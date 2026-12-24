"""Historical jobs own the schedule. Child batches own requests and recording evidence."""

from dataclasses import dataclass, replace
from datetime import date, timedelta
from importlib.metadata import version
from uuid import UUID, uuid4

from metron.ingestion.garmin import connect, details
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import garmin, history
from metron.persistence.database import Database
from metron.persistence.requests import Budget, Resources
from metron.persistence.store import storage_root
from metron.persistence.verify import audit

DAY = timedelta(days=1)
POLICY = f"weekly-v1/{connect.VERSION}/{details.VERSION}/{version('garmin-fit-sdk')}"


@dataclass(frozen=True)
class Part:
    id: UUID
    first: date
    last: date
    batch: UUID
    generation: int
    state: str
    reason: str | None


def ranges(first: date, last: date):
    if not 0 <= (last - first).days < 28:
        raise PilotError("invalid_range")
    while True:
        start = last - min(last - first, 6 * DAY)
        yield start, last
        if start == first:
            return
        last = start - DAY


def _attempt(db, window, first, last, generation):
    batch = uuid4()
    db.execute("INSERT INTO metron.metron.api_batch VALUES (?,?,?,0,now())", [batch, first, last])
    db.execute(
        "INSERT INTO metron.metron.backfill_attempt VALUES (?,?,?,'load')",
        [window, batch, generation],
    )


def _window(db, job, first, last, parent=None):
    window = uuid4()
    db.execute(
        "INSERT INTO metron.metron.backfill_window VALUES (?,?,?,?,?)",
        [window, job, parent, first, last],
    )
    _attempt(db, window, first, last, 1)
    history.event(db, job, "window", "planned", window)


def create(owner: Database, first: date, last: date) -> UUID:
    with owner.write() as db:
        return create_job(db, first, last)


def create_job(db, first, last):
    windows = list(ranges(first, last))
    job = uuid4()
    db.execute(
        """INSERT INTO metron.metron.backfill_job
            VALUES (?,?,?,now(),?,(SELECT account_id FROM metron.metron.garmin_account))""",
        [job, first, last, POLICY],
    )
    history.event(db, job, "job", "created")
    for start, end in windows:
        _window(db, job, start, end)
    return job


def parts(db, job) -> list[Part]:
    scope = db.execute(
        """SELECT first_day,last_day,policy,account_id,
        (SELECT account_id FROM metron.metron.garmin_account)
        FROM metron.metron.backfill_job WHERE job_id=?""",
        [job],
    ).fetchone()
    if not scope or scope[2] != POLICY or (scope[3] and scope[3] != scope[4]):
        raise PilotError("incompatible_job")
    rows = db.execute(
        """SELECT w.window_id,first_day,last_day,batch_id,generation,state,reason
        FROM metron.metron.backfill_window w
        JOIN metron.metron.backfill_attempt a USING(window_id)
        JOIN metron.metron.import_status_event e ON e.subject_id=w.window_id
        WHERE w.job_id=? AND e.kind='window'
        QUALIFY row_number() OVER(PARTITION BY w.window_id
            ORDER BY generation DESC,event_no DESC)=1 ORDER BY first_day DESC""",
        [job],
    ).fetchall()
    leaves = [Part(*r) for r in rows if r[5] != "split"]
    if (
        not leaves
        or leaves[0].last != scope[1]
        or leaves[-1].first != scope[0]
        or any(a.first - b.last != DAY for a, b in zip(leaves, leaves[1:], strict=False))
    ):
        raise PilotError("invalid_partition")
    return leaves


def _split(db, job, p):
    middle = p.first + (p.last - p.first) // 2
    history.event(db, job, "window", "split", p.id, "dense_window")
    _window(db, job, p.first, middle, p.id)
    _window(db, job, middle + DAY, p.last, p.id)


def _compare(resources, entries, number=3):
    # Deliberately cross a page boundary on small real weeks. Allow an empty fifth page.
    count = len(entries)
    size = max(1, (count + 3) // 4)
    resources.window = replace(resources.window, page_size=size)
    check = garmin.discover(resources, number)
    if check.keys() != entries.keys() or any(e.row != check[k].row for k, e in entries.items()):
        raise PilotError("membership_changed")


def _counts(db, batch):
    return db.execute(
        """SELECT state,count(*) FROM metron.metron.api_item
        WHERE batch_id=? GROUP BY state ORDER BY state""",
        [batch],
    ).fetchall()


def _clean(db, batch):
    return all(s in ("new_recording", "approved", "duplicate") for s, _ in _counts(db, batch))


def _process(owner, budget, p, confirmed):
    job = budget.job
    with owner.write() as db:
        history.event(db, job, "window", "running", p.id)
    source = Resources(owner, p.batch, garmin.load(owner, p.batch), offline=False, budget=budget)
    try:
        entries = garmin.run(owner, p.batch, confirmed=confirmed, resources=source)
        _compare(source, entries)
        with owner.write() as db:
            db.execute(
                """UPDATE metron.metron.backfill_job SET account_id=
                (SELECT account_id FROM metron.metron.garmin_account)
                WHERE job_id=? AND account_id IS NULL""",
                [job],
            )
            state = "verified" if _clean(db, p.batch) else "incomplete"
            history.event(db, job, "window", state, p.id)
    except PilotError as exc:
        reason = str(exc)
        with owner.write() as db:
            if reason == "dense_window" and p.first < p.last:
                _split(db, job, p)
                return
            if reason == "unstable_search" and p.generation == 1:
                _attempt(db, p.id, p.first, p.last, 2)
                history.event(db, job, "window", "planned", p.id, reason)
            else:
                history.event(db, job, "window", "paused", p.id, reason)
        raise


def _members(owner, p):
    resources = Resources(owner, p.batch, garmin.load(owner, p.batch), offline=True)
    entries = garmin._window_entries(resources)
    _compare(resources, entries)
    with owner.read() as db:
        ids = {
            row[0]
            for row in db.execute(
                "SELECT external_id FROM metron.metron.api_item WHERE batch_id=?", [p.batch]
            ).fetchall()
        }
        if ids != entries.keys() or not _clean(db, p.batch):
            raise PilotError("incomplete_items")
    return entries


def verify(owner, job, *, replay=False):
    with owner.read() as db:
        windows = parts(db, job)
        if audit(storage_root(), db):
            raise PilotError("audit_failed")
    seen = set()
    for p in windows:
        if p.state != "verified":
            return 2
        entries = _members(owner, p)
        if seen.intersection(entries):
            raise PilotError("overlapping_ids")
        seen.update(entries)
        if replay and garmin.replay(owner, p.batch) != len(entries):
            raise PilotError("incomplete_replay")
    print(f"windows={len(windows)} activities={len(seen)} verified")
    return 0


def execute(owner, job, *, confirmed=False, stop_after=None, retry=False):
    budget = Budget(job, storage_root())
    with owner.write() as db:
        parts(db, job)
        if db.execute("SELECT 1 FROM metron.metron.history_job WHERE job_id=?", [job]).fetchone():
            raise PilotError("resume_history_plan")
        if db.execute("SELECT 1 FROM metron.metron.sync_job WHERE job_id=?", [job]).fetchone():
            raise PilotError("resume_sync")
        history.event(db, job, "job", "running")
    visited = set()
    try:
        while True:
            with owner.read() as db:
                pending = [
                    p
                    for p in parts(db, job)
                    if p.state != "verified"
                    and p.id not in visited
                    and (retry or p.state != "incomplete")
                ]
            if not pending:
                break
            if stop_after and len(visited) >= stop_after:
                raise PilotError("operator_pause")
            part = pending[0]
            _process(owner, budget, part, confirmed)
            visited.add(part.id)
        status = verify(owner, job)
        with owner.write() as db:
            history.event(db, job, "job", "incomplete" if status else "verified")
        return status
    except (Exception, KeyboardInterrupt) as exc:
        code = str(exc) if isinstance(exc, PilotError) else "interrupted"
        with owner.write() as db:
            history.event(db, job, "job", "paused", reason=code)
        if code in ("paused", "deadline", "operator_pause", "job_cap", "unstable_search"):
            return 2
        raise


def status(db, job):
    windows = parts(db, job)
    attempts = db.execute(
        """SELECT count(*) FROM metron.metron.api_attempt
        JOIN metron.metron.backfill_attempt USING(batch_id)
        JOIN metron.metron.backfill_window USING(window_id) WHERE job_id=?""",
        [job],
    ).fetchall()[0][0]
    state, reason = db.execute(
        """SELECT state,reason FROM metron.metron.import_status_event
        WHERE operation_id=? AND kind='job' ORDER BY event_no DESC LIMIT 1""",
        [job],
    ).fetchall()[0]
    print(f"job={job} {state} requests={attempts}", reason or "")
    for p in windows:
        print(
            p.first,
            p.last,
            p.batch,
            p.state,
            p.reason or "",
            *(f"{s}={n}" for s, n in _counts(db, p.batch)),
        )
    return 0 if state == "verified" else 2
