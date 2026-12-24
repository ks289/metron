"""Explicit incremental runs over the verified personal inventory."""

import shutil
from dataclasses import dataclass
from datetime import date, datetime
from itertools import batched
from uuid import UUID, uuid4

from metron.ingestion.garmin import connect
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import activities, backfill, garmin, history
from metron.persistence import full_history as full
from metron.persistence.backfill import DAY
from metron.persistence.requests import JOB_LIMIT, Resources
from metron.persistence.store import storage_root
from metron.persistence.verify import audit

BATCHES = """metron.metron.sync_job JOIN metron.metron.backfill_window USING(job_id)
    JOIN metron.metron.backfill_attempt USING(window_id)"""
FINISHED = ("complete", "partial", "review_required")


@dataclass(frozen=True)
class Plan:
    history_id: UUID
    mode: str
    baseline: date
    today: date
    zone: str
    spans: list[tuple[date, date]]
    known: int

    @property
    def limit(self):
        return JOB_LIMIT * len(self.spans)


def inventory(db):
    """Latest published work for each ID, independent of selection approval."""
    return db.execute("""SELECT external_id,local_day,i.state,i.issue
        FROM metron.metron.sync_member m JOIN metron.metron.sync_run USING(sync_id)
        JOIN metron.metron.api_item i USING(batch_id,external_id)
        WHERE sync_id IN (SELECT operation_id FROM metron.metron.import_status_event
            WHERE kind='sync' AND state IN ('complete','partial','review_required'))
        QUALIFY row_number() OVER (PARTITION BY external_id ORDER BY created_at DESC)=1
        """).fetchall()


def baseline(db):
    row = db.execute("""SELECT plan_id,first_day,last_day,owner_id FROM metron.metron.history_plan
        JOIN metron.metron.garmin_account USING(account_id)""").fetchone()
    if not row or full.state(db, row[0], "plan") != "verified":
        raise PilotError("unverified_baseline")
    return row


def checkpoint(db, end):
    # A terminal event publishes all covered windows at once. A paused or
    # rejected run can never move the cursor, even after its final search.
    cursor = db.execute("""SELECT max(least(last_day,planned_day-1)) FROM metron.metron.sync_run
        WHERE mode='routine' AND sync_id IN (SELECT operation_id
        FROM metron.metron.import_status_event WHERE kind='sync'
        AND state IN ('complete','partial','review_required'))""").fetchone()[0]
    return max(end, cursor or end)


def plan(db, first=None, last=None, *, retry=False, now=None):
    now = now or datetime.now().astimezone()
    today = now.date()
    op, start, end, _ = baseline(db)
    cursor = checkpoint(db, end)
    if today <= cursor and first is None and not retry:
        raise PilotError("clock_rollback")
    previous = inventory(db)
    spans = []
    mode = "routine"
    if retry:
        mode = "retry"
        dates = {d for _, d, state, _ in previous if state in ("failed", "unavailable", "missing")}
        if not dates:
            raise PilotError("nothing_to_retry")
    else:
        if first is None and last is None:
            first, last = max(start, cursor - 6 * DAY), today
        elif first and last and start <= first <= last <= today:
            mode = "refresh"
        else:
            raise PilotError("invalid_range")
        dates = {
            d
            for _, d, state, issue in previous
            if (state == "missing" or issue == "detail_404") and d < first and mode == "routine"
        }
        while first <= last:
            stop = min(first + 27 * DAY, last)
            spans.append((first, stop))
            first = stop + DAY
    spans = sorted([(d, d) for d in dates] + spans)
    known = db.execute(
        """SELECT count(DISTINCT i.external_id) FROM metron.metron.api_item i
        JOIN metron.metron.api_batch b USING(batch_id)
        WHERE b.last_day>=? AND b.first_day<=?""",
        [spans[0][0], spans[-1][1]],
    ).fetchone()[0]
    return Plan(op, mode, cursor, today, now.strftime("%Z %z"), spans, known)


def describe(p):
    windows = sum(len(list(backfill.ranges(a, b))) for a, b in p.spans)
    print(
        p.mode,
        p.spans[0][0],
        "to",
        p.spans[-1][1],
        p.zone,
        f"through={p.baseline} windows={windows} jobs={len(p.spans)}",
        f"estimated_attempts={1 + windows * 3 + 2 * p.known} limit={p.limit}",
        f"free_bytes={shutil.disk_usage(storage_root()).free} floor={full.MINIMUM}",
    )


def create(owner, p):
    full.capacity(storage_root())
    op = uuid4()
    with owner.write() as db:
        if any(
            k == "sync" and state in ("created", "running", "paused")
            for _, k, _, state, *_ in history.operations(db)
        ):
            raise PilotError("resume_sync")
        db.execute(
            "INSERT INTO metron.metron.sync_run VALUES (?,?,?,?,?,?,?,?,?,now())",
            [
                op,
                p.history_id,
                p.mode,
                p.spans[0][0],
                p.spans[-1][1],
                p.baseline,
                p.today,
                p.zone,
                p.limit,
            ],
        )
        for n, (a, b) in enumerate(p.spans, 1):
            job = backfill.create_job(db, a, b)
            db.execute("INSERT INTO metron.metron.sync_job VALUES (?,?,?)", [op, n, job])
        history.event(db, op, "sync", "created")
    return op


def jobs(db, op):
    parent, _, _, _ = baseline(db)
    row = db.execute(
        """SELECT mode,first_day,last_day,request_limit,baseline FROM metron.metron.sync_run
        WHERE sync_id=? AND plan_id=?""",
        [op, parent],
    ).fetchone()
    children = db.execute(
        """SELECT job_id,first_day,last_day FROM metron.metron.sync_job
        JOIN metron.metron.backfill_job USING(job_id) WHERE sync_id=? ORDER BY ordinal""",
        [op],
    ).fetchall()
    if (
        not row
        or not children
        or len(children) * JOB_LIMIT != row[3]
        or children[0][1] != row[1]
        or children[-1][2] != row[2]
    ):
        raise PilotError("invalid_partition")
    for (_, _, a), (_, b, _) in zip(children, children[1:], strict=False):
        if a >= b or (a + DAY != b and row[0] != "retry" and a >= row[4] - 6 * DAY):
            raise PilotError("invalid_partition")
    return [j for j, _, _ in children]


def discover(owner, op, budget, part, owner_id):
    source = full.source(owner, part, budget)
    try:
        entries = garmin._window_entries(source)
        backfill._compare(source, entries)
    except PilotError as exc:
        if str(exc) == "dense_window" and part.first < part.last:
            with owner.write() as db:
                backfill._split(db, budget.job, part)
            return
        raise
    if any(e.owner() != owner_id for e in entries.values()):
        raise PilotError("owner_conflict")
    with owner.write() as db:
        seen = db.execute(
            "SELECT external_id FROM metron.metron.sync_member WHERE sync_id=?", [op]
        ).fetchall()
        if any(x in entries for (x,) in seen):
            raise PilotError("overlapping_ids")
        db.execute(
            "INSERT INTO metron.metron.sync_coverage VALUES (?,now(),?)", [part.batch, len(entries)]
        )
        for external, e in entries.items():
            db.execute(
                "INSERT INTO metron.metron.sync_member VALUES (?,?,?,?,true,NULL)",
                [op, external, part.batch, e.row["startTimeLocal"][:10]],
            )
        garmin.plan_items(db, part.batch, entries)
        history.event(db, budget.job, "window", "discovered", part.id)


def missing(owner, op):
    # Compare across the entire frozen scope so a date move is seen once.
    with owner.write() as db:
        spans = db.execute(
            f"""SELECT batch_id,first_day,last_day FROM {BATCHES}
            JOIN metron.metron.sync_coverage USING(batch_id) WHERE sync_id=?""",
            [op],
        ).fetchall()
        seen = {
            x
            for (x,) in db.execute(
                "SELECT external_id FROM metron.metron.sync_member WHERE sync_id=?", [op]
            ).fetchall()
        }
        known = {x: d for x, d, _, _ in inventory(db)}
        rows = db.execute("""SELECT external_id,page_id,position
            FROM metron.metron.connect_observation
            JOIN metron.metron.source_identity USING(activity_id)
            JOIN metron.metron.garmin_account USING(account_id)
            QUALIFY row_number() OVER(PARTITION BY external_id ORDER BY observed_at DESC)=1
            """).fetchall()
        # Earlier observations may lack detail dates. Read the archived listing.
        pages = {}
        for x, page, index in rows:
            if x in known or x in seen:
                continue
            if page not in pages:
                pages[page] = connect.decode(owner.payload(activities.artifact(db, page)), list)
            known[x] = date.fromisoformat(pages[page][index]["startTimeLocal"][:10])
        for x in known.keys() - seen:
            for batch, a, b in spans:
                if a <= known[x] <= b:
                    db.execute(
                        "INSERT INTO metron.metron.sync_member VALUES (?,?,?,?,false,NULL)",
                        [op, x, batch, known[x]],
                    )
                    db.execute(
                        "INSERT INTO metron.metron.api_item VALUES (?,?,?,'queued',NULL,NULL)",
                        [uuid4(), batch, x],
                    )
                    history.capture(db, "api_item", batch)
                    break


def recheck(source, external, owner_id):
    try:
        _, raw = source.fetch("detail", external)
    except PilotError as exc:
        if str(exc) != "unavailable":
            raise
        return "detail_404"
    detail = connect.decode(raw, dict)
    if connect.identifier(detail.get("userProfileId")) != owner_id:
        raise PilotError("owner_conflict")
    if connect.identifier(detail.get("activityId")) != external:
        raise PilotError("id_conflict")
    return "unlisted_detail_present"


def queue(owner, p, budget, owner_id, held):
    source = full.source(owner, p, budget)
    entries = garmin._window_entries(source)
    with owner.read() as db:
        rows = db.execute(
            """SELECT item_id,external_id,listed FROM metron.metron.sync_member
            JOIN metron.metron.api_item USING(batch_id,external_id)
            WHERE batch_id=? AND state='queued' ORDER BY external_id""",
            [p.batch],
        ).fetchall()
    result = []
    for item, x, listed in rows:
        if listed and x not in held:
            result.append((source, item, x, entries[x]))
            continue
        if listed:
            # Only the previously missing original is held. Validate fresh detail.
            try:
                _, raw = source.fetch("detail", x)
                entries[x].validate(connect.decode(raw, dict))
                state, reason = "unavailable", "original_404"
            except PilotError as exc:
                if str(exc) not in ("unavailable", "multisport_review"):
                    raise
                state, reason = (
                    ("unavailable", "detail_404")
                    if str(exc) == "unavailable"
                    else ("failed", str(exc))
                )
        else:
            state, reason = "missing", recheck(source, x, owner_id)
        with owner.write() as db:
            db.execute(
                "UPDATE metron.metron.api_item SET state=?,issue=? WHERE item_id=?",
                [state, reason, item],
            )
            history.capture(db, "api_item", p.batch)
    return result


def counts(db, op):
    return dict(
        db.execute(
            f"""SELECT state,count(*) FROM {BATCHES}
        JOIN metron.metron.api_item USING(batch_id) WHERE sync_id=? GROUP BY state""",
            [op],
        ).fetchall()
    )


def process_job(owner, job, budget, owner_id, held):
    budget.job = job
    full.capacity(budget.root)
    with owner.read() as db:
        parts = [p for p in backfill.parts(db, job) if p.state == "discovered"]
    for pair in batched(parts, 2, strict=False):
        full.process(owner, [queue(owner, p, budget, owner_id, held) for p in pair])
        with owner.write() as db:
            for p in pair:
                history.event(
                    db,
                    job,
                    "window",
                    "verified" if backfill._clean(db, p.batch) else "review",
                    p.id,
                )
    with owner.write() as db:
        if full.state(db, job, "job") == "created":
            clean = all(p.state == "verified" for p in backfill.parts(db, job))
            history.event(db, job, "job", "verified" if clean else "review")


def publish(owner, op):
    with owner.write() as db:
        # Require a covered leaf for every planned date, even an empty date.
        for job in jobs(db, op):
            for part in backfill.parts(db, job):
                row = db.execute(
                    """SELECT listed,(SELECT count(*) FROM metron.metron.sync_member
                    WHERE batch_id=? AND listed) FROM metron.metron.sync_coverage
                    WHERE batch_id=?""",
                    [part.batch, part.batch],
                ).fetchone()
                if part.state not in ("verified", "review") or not row or row[0] != row[1]:
                    raise PilotError("incomplete_coverage")
        states = counts(db, op).keys()
        if "queued" in states:
            raise PilotError("incomplete_items")
        result = "complete"
        if states & {"failed", "unavailable"}:
            result = "partial"
        elif states - {"new_recording", "duplicate", "approved"}:
            result = "review_required"
        history.event(db, op, "sync", result)
        return 0 if result == "complete" else 2


def execute(owner, op):
    root = storage_root()
    full.capacity(root)
    with owner.write() as db:
        children = jobs(db, op)
        if full.state(db, op, "sync") not in ("created", "paused", "running"):
            raise PilotError("closed_sync")
        if audit(root, db):
            raise PilotError("audit_failed")
        owner_id = baseline(db)[3]
        mode, planned_day = db.execute(
            "SELECT mode,planned_day FROM metron.metron.sync_run WHERE sync_id=?", [op]
        ).fetchone()
        if mode == "routine" and planned_day > date.today():
            raise PilotError("clock_rollback")
        held = {
            x for x, _, _, issue in inventory(db) if issue == "original_404" and mode == "routine"
        }
        pending = db.execute(
            f"""SELECT run_id,batch_id,artifact_id FROM {BATCHES}
            JOIN metron.metron.api_attempt USING(batch_id)
            LEFT JOIN metron.metron.source_artifact USING(run_id)
            WHERE sync_id=? AND result='planned'""",
            [op],
        ).fetchall()
        full.recover(db, pending)
        history.event(db, op, "sync", "running")
    budget = full.PlanBudget(children[0], root, sync=op)
    try:
        for job in children:
            budget.job = job
            while True:
                with owner.read() as db:
                    todo = [p for p in backfill.parts(db, job) if p.state == "planned"]
                if not todo:
                    break
                discover(owner, op, budget, todo[-1], owner_id)
        missing(owner, op)
        for job in children:
            process_job(owner, job, budget, owner_id, held)
        return publish(owner, op)
    except (Exception, KeyboardInterrupt) as exc:
        reason = str(exc) if isinstance(exc, PilotError) else "interrupted"
        blocked = reason in (
            "owner_conflict",
            "request_rejected",
            "unstable_search",
            "membership_changed",
            "id_conflict",
            "overlapping_ids",
            "conflicting_page",
            "invalid_json",
            "invalid_response",
            "invalid_entry",
            "invalid_id",
            "invalid_local_date",
            "outside_window",
            "page_limit",
            "page_cap",
            "activity_cap_or_repeated_page",
            "dense_window",
            "job_cap",
            "request_cap",
        )
        with owner.write() as db:
            history.event(db, op, "sync", "blocked" if blocked else "paused", reason=reason)
        raise


def status(db, op):
    state, reason = db.execute(
        """SELECT state,reason FROM metron.metron.import_status_event
        WHERE operation_id=? AND kind='sync' ORDER BY event_no DESC LIMIT 1""",
        [op],
    ).fetchone()
    mode, day, zone, limit = db.execute(
        """SELECT mode,planned_day,planning_zone,request_limit
        FROM metron.metron.sync_run WHERE sync_id=?""",
        [op],
    ).fetchone()
    until = db.execute(
        "SELECT max(retry_at) FROM metron.metron.api_attempt WHERE retry_at>now()"
    ).fetchone()[0]
    print(mode, day, zone, f"completed_through={checkpoint(db, baseline(db)[2])}", reason or "")
    if until:
        print("retry_after", until)
    attempts = db.execute(
        f"""SELECT count(*) FROM {BATCHES} JOIN metron.metron.api_attempt USING(batch_id)
        WHERE sync_id=?""",
        [op],
    ).fetchone()[0]
    print(
        f"sync={op} {state} attempts={attempts}/{limit}",
        *(f"{s}={n}" for s, n in sorted(counts(db, op).items())),
    )
    for job in jobs(db, op):
        for p in backfill.parts(db, job):
            checked = db.execute(
                "SELECT checked_at FROM metron.metron.sync_coverage WHERE batch_id=?", [p.batch]
            ).fetchone()
            print(p.first, p.last, p.state, checked[0] if checked else "unchecked")
    for (item,) in db.execute("""SELECT item_id FROM metron.metron.api_item
        WHERE state='revision_review' ORDER BY item_id""").fetchall():
        print("approval_required", item)
    for _, day, s, issue in inventory(db):
        if s in ("missing", "unavailable", "failed"):
            print(day, s, issue or "", "selection retained if present")
    return 0 if state == "complete" else 2


def replay(owner, op):
    with owner.read() as db:
        parts = [p for job in jobs(db, op) for p in backfill.parts(db, job)]
        if full.state(db, op, "sync") not in FINISHED or audit(storage_root(), db):
            raise PilotError("incomplete_replay")
        owner_id = baseline(db)[3]
    total = 0
    for p in parts:
        source = Resources(owner, p.batch, garmin.load(owner, p.batch), offline=True)
        entries = garmin._window_entries(source)
        backfill._compare(source, entries)
        with owner.read() as db:
            rows = db.execute(
                """SELECT external_id,listed,issue,observation_id FROM metron.metron.sync_member
                JOIN metron.metron.api_item USING(batch_id,external_id) WHERE batch_id=?""",
                [p.batch],
            ).fetchall()
        if any(entry.owner() != owner_id for entry in entries.values()):
            raise PilotError("owner_conflict")
        if entries.keys() != {x for x, listed, _, _ in rows if listed}:
            raise PilotError("membership_changed")
        for x, listed, issue, observation in rows:
            if observation:
                _, data = source.fetch("detail", x)
                garmin.check_sport(entries[x], connect.decode(data, dict))
            if not listed and recheck(source, x, owner_id) != issue:
                raise PilotError("replay_drift")
        n = garmin.replay(owner, p.batch)
        if n != sum(obs is not None for *_, obs in rows):
            raise PilotError("incomplete_replay")
        total += n
    print(f"replayed={total}")
