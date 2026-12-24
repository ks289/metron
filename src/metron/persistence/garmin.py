"""Bounded Personal API discovery, immutable replay and recording decisions."""

from dataclasses import dataclass
from importlib.metadata import version
from uuid import UUID, uuid4

from metron.ingestion.garmin import connect, details, mapping
from metron.ingestion.garmin.personal import PilotError, Window
from metron.persistence import activities, history, imports, selection
from metron.persistence.database import Database
from metron.persistence.requests import Resources


def discover(resources: Resources, number: int) -> dict[str, connect.Entry]:
    entries = {}
    offset = 0
    for _ in range(5):
        page, body = resources.fetch("search", f"{number}:{offset}")
        rows = connect.decode(body, list)
        if not rows:
            return entries
        if len(rows) > 5:
            raise PilotError("page_limit")
        before = len(entries)
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise PilotError("invalid_entry")
            entry = connect.Entry(page, index, row)
            external = entry.check(resources.window)
            if external in entries and entries[external].row != row:
                raise PilotError("conflicting_page")
            entries[external] = entry
        if resources.budget and number < 3 and len(entries) > 10:
            raise PilotError("dense_window")
        if len(entries) > 10 or len(entries) == before:
            raise PilotError("activity_cap_or_repeated_page")
        if not resources.offline:
            with resources.owner.write() as db:
                db.executemany(
                    """INSERT INTO metron.metron.api_member VALUES (?,?,?)
                    ON CONFLICT DO NOTHING""",
                    [(page, i, str(row["activityId"])) for i, row in enumerate(rows)],
                )
        offset += len(rows)
    raise PilotError("page_cap")


def _plan_items(owner, batch, entries):
    # Plan all candidates together so an interruption never hides later siblings.
    with owner.write() as db:
        return plan_items(db, batch, entries)


def plan_items(db, batch, entries):
    if not entries:
        db.execute(
            """UPDATE metron.metron.api_attempt SET result='empty_window'
            WHERE batch_id=? AND kind='search' AND locator='2:0' AND result='archived'""",
            [batch],
        )
        return {}
    db.executemany(
        """INSERT INTO metron.metron.api_item
        VALUES (?,?,?,'queued',NULL,NULL) ON CONFLICT DO NOTHING""",
        [(uuid4(), batch, external) for external in entries],
    )
    history.capture(db, "api_item", batch)
    return {
        external: (item, state)
        for external, item, state in db.execute(
            "SELECT external_id,item_id,state FROM metron.metron.api_item WHERE batch_id=?",
            [batch],
        ).fetchall()
    }


def _account(owner, owner_id, confirmed):
    with owner.write() as db:
        rows = db.execute("SELECT account_id,owner_id FROM metron.metron.garmin_account").fetchall()
        if rows:
            if len(rows) != 1 or rows[0][1] != owner_id:
                raise PilotError("owner_conflict")
            return rows[0][0]
        if not confirmed:
            raise PilotError("confirm_account")
        account = uuid4()
        db.execute(
            "INSERT INTO metron.metron.garmin_account VALUES (?,?,now())", [account, owner_id]
        )
        return account


@dataclass(frozen=True, slots=True)
class Evidence:
    entry: connect.Entry
    detail_id: UUID
    original: UUID
    workout_id: UUID | None
    metadata: dict
    values: str


def _store(
    owner: Database,
    item: UUID,
    external: str,
    account: UUID,
    data: Evidence,
    *,
    new: bool,
    target: UUID | None,
    decoded=None,
    cached=None,
):
    evidence = data.values
    with owner.read() as db:
        source = activities.artifact(db, data.original)
    member = owner.read_member(source)
    recording = (
        None if cached else (decoded if decoded is not None else details.decode(member.data))
    )
    with owner.write() as db:
        # Recognised FIT digests and provider links must agree, in either import order.
        matched = db.execute(
            """SELECT activity_id FROM metron.metron.source_revision
            WHERE fit_sha256=? UNION SELECT activity_id FROM metron.metron.source_identity
            WHERE provider='garmin' AND account_id=? AND external_id=?""",
            [member.digest, account, external],
        ).fetchall()
        unlinked = db.execute("""SELECT 1 FROM metron.metron.activity
            ANTI JOIN metron.metron.source_identity USING(activity_id) LIMIT 1""").fetchone()
        if matched and (new or target):
            raise PilotError("stale_item")
        if not matched and unlinked and not (new or target):
            raise PilotError("identity_review")
        if target:
            if db.execute(
                """SELECT 1 FROM metron.metron.source_identity WHERE activity_id=?""", [target]
            ).fetchone():
                raise PilotError("identity_conflict")
            if not db.execute(
                "SELECT 1 FROM metron.metron.activity WHERE activity_id=?", [target]
            ).fetchone():
                raise PilotError("unknown_activity")
            db.execute(
                "INSERT INTO metron.metron.source_identity VALUES ('garmin',?,?,?)",
                [account, external, target],
            )
        initial = not matched and not target
        if cached:
            aid, pid = cached
            if matched != [(aid,)]:
                raise PilotError("identity_conflict")
        else:
            assert recording is not None
            result = activities._save(
                db,
                source,
                member,
                version(activities.DECODER),
                recording.summary,
                method=details.VERSION,
                new=initial,
            )
            imports._persist(db, result.processing_id, recording)
            aid, pid = result.activity_id, result.processing_id
        db.execute(
            """INSERT INTO metron.metron.source_identity VALUES ('garmin',?,?,?)
            ON CONFLICT DO NOTHING""",
            [account, external, aid],
        )
        observation = uuid4()
        db.execute(
            """INSERT INTO metron.metron.connect_observation
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,now())""",
            [
                observation,
                aid,
                pid,
                data.entry.page,
                data.entry.position,
                data.detail_id,
                data.original,
                data.workout_id,
                data.metadata.get("uploadedDate"),
                data.metadata.get("lastUpdateDate"),
                connect.VERSION,
                evidence,
            ],
        )
        seen = db.execute(
            """SELECT 1 FROM metron.metron.connect_selection c
            JOIN metron.metron.connect_observation o USING(observation_id)
            WHERE o.processing_id=? AND o.evidence=? AND o.mapping_version=?
            AND c.selection_no=(SELECT max(selection_no) FROM metron.metron.activity_selection
                WHERE activity_id=c.activity_id)""",
            [pid, evidence, connect.VERSION],
        ).fetchone()
        if initial:
            db.execute(
                "INSERT INTO metron.metron.connect_selection VALUES (?,1,?)", [aid, observation]
            )
            state = "new_recording"
        else:
            state = "duplicate" if seen else "revision_review"
            if not seen:
                pending = db.execute(
                    """SELECT i.item_id FROM metron.metron.api_item i
                    JOIN metron.metron.connect_observation o USING(observation_id)
                    WHERE state='revision_review' AND processing_id=? AND evidence=?
                    AND mapping_version=?
                    ORDER BY observed_at LIMIT 1""",
                    [pid, evidence, connect.VERSION],
                ).fetchone()
                if (
                    pending
                    and db.execute(
                        """UPDATE metron.metron.sync_member SET candidate_id=?
                    WHERE (batch_id,external_id) IN (SELECT batch_id,external_id
                        FROM metron.metron.api_item WHERE item_id=?)
                    RETURNING candidate_id""",
                        [pending[0], item],
                    ).fetchone()
                ):
                    state = "pending_review"
        db.execute(
            """UPDATE metron.metron.api_item SET state=?,issue=NULL,observation_id=?
            WHERE item_id=?""",
            [state, observation, item],
        )
        history.capture(db, "api_item")


def check_sport(entry, detail):
    search_type = entry.row.get("activityType") or {}
    detail_type = detail.get("activityTypeDTO") or {}
    for sport in (search_type, detail_type):
        if not isinstance(sport, dict):
            raise PilotError("invalid_detail")
        key = sport.get("typeKey")
        if key and (not isinstance(key, str) or key != "running" and not key.endswith("_running")):
            raise PilotError("sport_review")


def prepare(resources, entry, external, number, confirmed):
    detail_id, data = resources.fetch("detail", external)
    detail = connect.decode(data, dict)
    entry.validate(detail)
    if resources.budget and resources.budget.sync:
        check_sport(entry, detail)
    account = _account(resources.owner, entry.owner(), confirmed)
    original, _ = resources.fetch("original", external)
    workout_id = workouts = None
    if number == resources.window.workout:
        workout_id, data = resources.fetch("workouts", external)
        workouts = connect.decode(data, list)
    evidence = connect.evidence(entry.row, detail, workouts)
    bundle = Evidence(
        entry, detail_id, original, workout_id, detail.get("metadataDTO") or {}, evidence
    )
    return account, bundle


def _record(resources, item, entry, external, number, confirmed, new, target):
    account, bundle = prepare(resources, entry, external, number, confirmed)
    _store(resources.owner, item, external, account, bundle, new=new, target=target)


def _window_entries(resources):
    first = discover(resources, 1)
    entries = discover(resources, 2)
    if first.keys() != entries.keys() or any(first[k].row != v.row for k, v in entries.items()):
        raise PilotError("unstable_search")
    if len({v.owner() for v in entries.values()}) > 1:
        raise PilotError("owner_conflict")
    if resources.window.workout > len(entries):
        raise PilotError("unknown_workout_input")
    return entries


def run(
    owner: Database,
    batch: UUID,
    *,
    confirmed=False,
    resolve=None,
    new=False,
    target=None,
    resources: Resources | None = None,
):
    window = load(owner, batch)
    resources = resources or Resources(owner, batch, window, offline=resolve is not None)
    entries = _window_entries(resources)
    if resources.budget:
        with owner.read() as db:
            bound = db.execute("SELECT owner_id FROM metron.metron.garmin_account").fetchone()
            if bound and any(e.owner() != bound[0] for e in entries.values()):
                raise PilotError("owner_conflict")
            siblings = db.execute(
                """SELECT DISTINCT external_id FROM metron.metron.api_item
                JOIN metron.metron.backfill_attempt USING(batch_id)
                JOIN metron.metron.backfill_window USING(window_id)
                WHERE job_id=? AND window_id<>(SELECT window_id FROM metron.metron.backfill_attempt
                WHERE batch_id=?)""",
                [resources.budget.job, batch],
            ).fetchall()
            if any(row[0] in entries for row in siblings):
                raise PilotError("overlapping_ids")
    jobs = _plan_items(owner, batch, entries)
    for number, (external, entry) in enumerate(entries.items(), 1):
        item, state = jobs[external]
        if resolve is not None:
            if item != resolve:
                continue
            if state != "identity_review":
                raise PilotError("stale_item")
        elif state not in ("queued", "failed", "unavailable", "identity_review"):
            continue
        try:
            _record(resources, item, entry, external, number, confirmed, new, target)
        except (PilotError, mapping.MappingError) as exc:
            issue = str(exc)
            if resolve or issue in (
                "owner_conflict",
                "confirm_account",
                "paused",
                "deadline",
                "request_cap",
                "job_cap",
                "disk_reserve",
                "resume_parent_job",
                "request_rejected",
                "auth_failed",
                "replay_drift",
                "missing_summary",
                "unsafe_key_file",
                "key_file_unavailable",
                "invalid_key",
            ):
                raise
            state = issue if issue in ("unavailable", "identity_review") else "failed"
            with owner.write() as db:
                db.execute(
                    "UPDATE metron.metron.api_item SET state=?,issue=? WHERE item_id=?",
                    [state, issue, item],
                )
                history.capture(db, "api_item", batch)
    return entries


def start(owner: Database, window: Window) -> UUID:
    batch = uuid4()
    with owner.write() as db:
        db.execute(
            "INSERT INTO metron.metron.api_batch VALUES (?,?,?,?,now())",
            [batch, window.first, window.last, window.workout],
        )
    return batch


def load(owner, batch) -> Window:
    with owner.read() as db:
        row = db.execute(
            """SELECT first_day,last_day,workout FROM metron.metron.api_batch
            WHERE batch_id=?""",
            [batch],
        ).fetchone()
        if not row:
            raise PilotError("unknown_batch")
        return Window(row[0].isoformat(), row[1].isoformat(), row[2])


def approve(owner, item, expected):
    with owner.write() as db:
        row = db.execute(
            """SELECT i.state,o.activity_id,o.processing_id,o.observation_id,o.evidence
            FROM metron.metron.api_item i JOIN metron.metron.connect_observation o
            USING(observation_id) WHERE i.item_id=?""",
            [item],
        ).fetchone()
        if not row:
            raise PilotError("invalid_candidate")
        state, aid, pid, obs, evidence = row
        current = selection.review(db, aid)
        if (
            state == "approved"
            and db.execute(
                """SELECT 1 FROM metron.metron.connect_selection
            WHERE activity_id=? AND selection_no=? AND observation_id=?""",
                [aid, current.number, obs],
            ).fetchone()
        ):
            return
        if current.number != expected or state != "revision_review":
            raise PilotError("stale_selection")
        db.execute(
            """INSERT INTO metron.metron.activity_selection
            VALUES (?,?,?,now(),'connect')""",
            [aid, expected + 1, pid],
        )
        db.execute(
            "INSERT INTO metron.metron.connect_selection VALUES (?,?,?)", [aid, expected + 1, obs]
        )
        db.execute("""UPDATE metron.metron.api_item SET state='approved' WHERE item_id=?""", [item])
        db.execute(
            """UPDATE metron.metron.api_item SET state='duplicate'
            WHERE state IN ('revision_review','pending_review') AND observation_id IN
            (SELECT observation_id FROM metron.metron.connect_observation
            WHERE processing_id=? AND evidence=?)""",
            [pid, evidence],
        )
        history.capture(db, "api_item")


def replay(owner, batch):
    resources = Resources(owner, batch, load(owner, batch), offline=True)
    entries = _window_entries(resources)
    with owner.read() as db:
        rows = db.execute(
            """SELECT i.external_id,o.processing_id,o.detail_id,o.original_id,
            o.workout_id,o.evidence,o.activity_id FROM metron.metron.api_item i
            JOIN metron.metron.connect_observation o USING(observation_id)
            WHERE batch_id=?""",
            [batch],
        ).fetchall()
        for external, pid, detail_id, original, workout_id, expected, aid in rows:

            def read(artifact, kind):
                return connect.decode(owner.payload(activities.artifact(db, artifact)), kind)

            detail = read(detail_id, dict)
            if external not in entries:
                raise PilotError("replay_drift")
            entry = entries[external]
            entry.validate(detail)
            evidence = connect.evidence(
                entry.row, detail, read(workout_id, list) if workout_id else None
            )
            recording = details.decode(owner.read_member(activities.artifact(db, original)).data)
            summaries = {r.processing_id: r.summary for r in activities.summaries(db, aid)}
            if (
                expected != evidence
                or summaries.get(pid) != recording.summary
                or not imports._persist(db, pid, recording)
            ):
                raise PilotError("replay_drift")
    return len(rows)


def item_batch(owner, item):
    with owner.read() as db:
        row = db.execute(
            "SELECT batch_id FROM metron.metron.api_item WHERE item_id=?", [item]
        ).fetchone()
        return row[0] if row else None


def report(owner, batch=None, *, private=False):
    import json
    from collections import Counter

    counts = Counter()
    with owner.read() as db:
        incomplete = db.execute(
            """SELECT b.batch_id FROM metron.metron.api_batch b
            WHERE (? IS NULL OR b.batch_id=?)
            AND NOT EXISTS (SELECT 1 FROM metron.metron.backfill_attempt WHERE batch_id=b.batch_id)
            AND NOT EXISTS (SELECT 1 FROM metron.metron.api_item WHERE batch_id=b.batch_id)
            AND NOT EXISTS (SELECT 1 FROM metron.metron.api_attempt
                WHERE batch_id=b.batch_id AND result='empty_window')""",
            [batch, batch],
        ).fetchall()
        for (bid,) in incomplete:
            print(f"batch={bid} incomplete_discovery")
            counts["incomplete_discovery"] += 1
        rows = db.execute(
            """SELECT i.batch_id,item_id,state,issue,o.activity_id,o.processing_id,
            o.evidence FROM metron.metron.api_item i LEFT JOIN metron.metron.connect_observation o
            USING(observation_id) WHERE (? IS NULL OR i.batch_id=?)""",
            [batch, batch],
        ).fetchall()
        for bid, item, state, issue, aid, pid, evidence in rows:
            counts[state] += 1
            print(f"batch={bid} item={item} {state}", issue or "")
            if private and state == "identity_review":
                source = db.execute(
                    """SELECT a.artifact_id FROM metron.metron.api_attempt t
                    JOIN metron.metron.source_artifact a USING(run_id)
                    JOIN metron.metron.api_item i USING(batch_id)
                    WHERE i.item_id=? AND t.kind='original' AND i.external_id=t.locator""",
                    [item],
                ).fetchall()[0][0]
                candidate = details.decode(owner.read_member(activities.artifact(db, source)).data)
                print(f"{candidate.summary.start_at_utc} {candidate.summary.distance_m} m")
            if private and state == "revision_review":
                current = selection.review(db, aid)
                before = db.execute(
                    """SELECT evidence FROM metron.metron.connect_selection c
                    JOIN metron.metron.connect_observation o USING(observation_id)
                    WHERE c.activity_id=? AND selection_no=?""",
                    [aid, current.number],
                ).fetchone()
                prior = json.loads(before[0]) if before else {}
                changes = {
                    k: (prior.get(k), v)
                    for k, v in json.loads(evidence).items()
                    if v != prior.get(k)
                }
                print(f"activity={aid} selection={current.number} changes={changes!a}")
                if current.current and pid != current.current.processing_id:
                    print(owner.compare_summaries(aid, current.current.processing_id, pid))
                    print(imports._detail_changes(db, current.current.processing_id, pid))
        if batch:
            n = db.execute(
                "SELECT count(*) FROM metron.metron.api_attempt WHERE batch_id=?", [batch]
            ).fetchall()[0][0]
            print(f"attempts={n} activities={len(rows)}")
    if counts:
        print(*(f"{k}={v}" for k, v in sorted(counts.items())))
    return 2 if set(counts) - {"duplicate", "new_recording", "approved"} else 0
