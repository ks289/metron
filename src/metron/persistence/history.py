"""Operation handles and append-only transitions. Writers supply the transaction."""

from uuid import UUID

from metron.ingestion.garmin.personal import PilotError
from metron.persistence.schema import Connection

COLUMNS = "operation_id,subject_id,kind,state,reason"
EVENTS = "metron.metron.import_status_event"


def event(
    db: Connection,
    operation: UUID,
    kind: str,
    state: str,
    subject: UUID | None = None,
    reason: str | None = None,
):
    db.execute(
        f"INSERT INTO {EVENTS} ({COLUMNS}) VALUES (?,?,?,?,?)",
        [operation, subject or operation, kind, state, reason],
    )


def capture(db: Connection, kind: str, batch: UUID | None = None):
    """Record changed items only, including sibling wrappers resolved together."""
    table = {"offline_item": "import_item", "api_item": "api_item"}[kind]
    db.execute(
        f"""INSERT INTO {EVENTS} ({COLUMNS})
        SELECT i.batch_id,i.item_id,?,i.state,i.issue FROM metron.metron.{table} i
        LEFT JOIN (SELECT subject_id,arg_max(state,event_no) AS last_state
            FROM {EVENTS} WHERE kind=? GROUP BY subject_id) e ON i.item_id=e.subject_id
        WHERE (? IS NULL OR i.batch_id=?) AND i.state IS DISTINCT FROM e.last_state""",
        [kind, kind, batch, batch],
    )


def operations(db: Connection):
    return db.execute("""WITH batches AS (
        SELECT batch_id AS id,'offline' AS kind,started_at AS created
        FROM metron.metron.import_batch
        UNION ALL SELECT batch_id,'api',created_at FROM metron.metron.api_batch
        UNION ALL SELECT job_id,'backfill',created_at FROM metron.metron.backfill_job
        UNION ALL SELECT sync_id,'sync',created_at FROM metron.metron.sync_run
        UNION ALL SELECT plan_id,'history',created_at FROM metron.metron.history_plan
    ), items AS (
        SELECT batch_id,state FROM metron.metron.import_item WHERE state<>'superseded'
        UNION ALL SELECT batch_id,state FROM metron.metron.api_item
    ), counts AS (
        SELECT batch_id,count(*) AS total,count(*) FILTER(
            WHERE state IN ('approved','duplicate','new_recording')) AS done
        FROM items GROUP BY batch_id
    ), jobs AS (
        SELECT operation_id,arg_max(state,event_no) AS status
        FROM metron.metron.import_status_event WHERE kind IN ('job','plan','sync')
        GROUP BY operation_id
    )
    SELECT id,kind,created,CASE WHEN kind IN ('backfill','history','sync') THEN status
       WHEN EXISTS (SELECT 1 FROM metron.metron.backfill_attempt a
           JOIN metron.metron.backfill_window child ON child.parent_id=a.window_id
           WHERE a.batch_id=id) THEN 'split'
       WHEN EXISTS (SELECT 1 FROM metron.metron.backfill_attempt a
           JOIN metron.metron.backfill_attempt newer USING(window_id)
           WHERE a.batch_id=id AND a.generation<newer.generation) THEN 'superseded'
       WHEN EXISTS(SELECT 1 FROM metron.metron.api_attempt t
          WHERE t.batch_id=id AND t.kind='hr_zones' AND t.result='archived') THEN 'complete'
       WHEN total=done THEN 'complete' WHEN total>0 THEN 'incomplete'
       WHEN EXISTS(SELECT 1 FROM metron.metron.api_attempt t
          WHERE t.batch_id=id AND t.result='empty_window') THEN 'empty'
       ELSE 'incomplete' END,done,total
    FROM batches LEFT JOIN counts ON batch_id=id LEFT JOIN jobs ON operation_id=id
    ORDER BY created DESC,id""").fetchall()


def resolve(db: Connection, ref: str | None, kind=None, *, unfinished=False) -> UUID:
    rows = operations(db)
    if ref:
        key = ref.lower().replace("-", "")
        matches = [r for r in rows if key and r[0].hex.startswith(key)]
        if len(matches) != 1 or (kind and matches[0][1] != kind):
            raise PilotError("unknown_or_ambiguous_id")
        return matches[0][0]
    jobs = [
        r[0]
        for r in rows
        if r[1] == kind
        and (
            not unfinished
            or (r[3] in ("created", "running", "paused") if kind == "sync" else r[3] != "verified")
        )
    ]
    if not jobs or (unfinished and len(jobs) != 1):
        raise PilotError("specify_operation_id")
    return jobs[0]


def listing(db: Connection, kind=None):
    spans = {
        key: (first, last)
        for key, first, last in db.execute("""SELECT batch_id,first_day,last_day
        FROM metron.metron.api_batch UNION ALL SELECT job_id,first_day,last_day
        FROM metron.metron.backfill_job
        UNION ALL SELECT sync_id,first_day,last_day FROM metron.metron.sync_run
        UNION ALL SELECT plan_id,first_day,last_day FROM metron.metron.history_plan""").fetchall()
    }
    for identifier, category, created, status, done, total in operations(db):
        if not kind or category == kind:
            progress = f" items={done}/{total}" if total else ""
            span = " to ".join(map(str, spans.get(identifier, ())))
            print(f"{identifier} {category} {created:%Y-%m-%d %H:%M} UTC {status}{progress}", span)


def timeline(db: Connection, operation: UUID):
    for when, kind, subject, state, reason in db.execute(
        f"""WITH related AS (
            SELECT ? AS id UNION ALL
            SELECT job_id FROM metron.metron.history_job WHERE plan_id=?
            UNION ALL SELECT job_id FROM metron.metron.sync_job WHERE sync_id=?
        )
        SELECT occurred_at,kind,subject_id,state,reason FROM {EVENTS}
        WHERE operation_id IN (SELECT id FROM related) OR operation_id IN (
            SELECT batch_id FROM metron.metron.backfill_attempt
            JOIN metron.metron.backfill_window USING(window_id)
            WHERE job_id IN (SELECT id FROM related))
        ORDER BY event_no""",
        [operation, operation, operation],
    ).fetchall():
        print(f"{when:%Y-%m-%d %H:%M:%S} UTC {kind} {subject} {state}", reason or "")
