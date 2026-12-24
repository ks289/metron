"""Durable offline items. The CLI holds one exclusive Database owner for a batch."""

import os
import stat
from importlib.metadata import version
from io import BytesIO
from itertools import batched
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from metron.ingestion.garmin import details, fit, mapping
from metron.persistence import activities, history, selection
from metron.persistence.database import Database
from metron.persistence.manifest import Export
from metron.persistence.schema import Connection


class ImportProblem(Exception):
    pass


def begin(owner: Database, count: int) -> UUID:
    batch = uuid4()
    with owner.write() as db:
        db.execute("INSERT INTO metron.metron.import_batch VALUES (?,now())", [batch])
        db.executemany(
            """INSERT INTO metron.metron.import_item
            VALUES (?,?,?,1,NULL,?,NULL,NULL,'queued',NULL,now())""",
            [(uuid4(), batch, i, uuid4()) for i in range(count)],
        )
        history.capture(db, "offline_item", batch)
    return batch


def items(owner: Database, batch: UUID | None = None):
    with owner.read() as db:
        return db.execute(
            """SELECT i.item_id,i.ordinal,i.run_id,i.state,r.status,a.artifact_id,
            i.issue,i.batch_id FROM metron.metron.import_item i
            LEFT JOIN metron.metron.ingestion_run r USING(run_id)
            LEFT JOIN metron.metron.source_artifact a ON a.run_id=i.run_id
            WHERE (? IS NULL OR i.batch_id=?)
            QUALIFY row_number() OVER(PARTITION BY i.batch_id,i.ordinal ORDER BY i.attempt DESC)=1
            ORDER BY i.batch_id,i.ordinal""",
            [batch, batch],
        ).fetchall()


def retry(owner: Database, item: UUID) -> tuple[UUID, int]:
    with owner.write() as db:
        row = db.execute(
            """SELECT batch_id,ordinal,attempt FROM metron.metron.import_item
            WHERE item_id=? AND state IN ('failed','resupply')""",
            [item],
        ).fetchone()
        if row is None:
            raise ImportProblem("invalid_retry")
        batch, ordinal, attempt = row
        db.execute(
            """UPDATE metron.metron.import_item SET state='superseded',updated_at=now()
            WHERE item_id=?""",
            [item],
        )
        db.execute(
            """INSERT INTO metron.metron.import_item
            VALUES (?,?,?,?,?,?,NULL,NULL,'queued',NULL,now())""",
            [uuid4(), batch, ordinal, attempt + 1, item, uuid4()],
        )

        history.capture(db, "offline_item", batch)
    return batch, ordinal


def _status(db: Connection, item: UUID, state: str, issue=None, artifact=None, processing=None):
    db.execute(
        """UPDATE metron.metron.import_item SET state=?,issue=?,artifact_id=?,
        processing_id=?,updated_at=now() WHERE item_id=?""",
        [state, issue, artifact, processing, item],
    )
    history.capture(db, "offline_item")


def _persist(db: Connection, pid: UUID, record: details.Recording) -> bool:
    counts = (len(record.laps), len(record.samples), len(record.events), record.offset)
    old = db.execute(
        """SELECT laps,samples,events,local_offset_s
        FROM metron.metron.detail_coverage WHERE processing_id=?""",
        [pid],
    ).fetchone()
    if old and old != counts:
        raise mapping.MappingError("replay_drift")
    for table, rows in record.sections().items():
        if old:
            actual = db.execute(
                f"SELECT * EXCLUDE(processing_id) FROM metron.metron.{table} "
                "WHERE processing_id=? ORDER BY ALL",
                [pid],
            ).fetchall()
            expected = sorted(rows) if table == "processing_issue" else rows
            if actual != expected:
                raise mapping.MappingError("replay_drift")
        else:
            for group in batched(rows, 512, strict=False):
                columns = zip(*group, strict=True)
                fields = ",".join("unnest(?)" for _ in group[0])
                db.execute(
                    f"INSERT INTO metron.metron.{table} SELECT ?,{fields}",
                    [pid, *map(list, columns)],
                )
    if not old:
        db.execute("INSERT INTO metron.metron.detail_coverage VALUES (?,?,?,?,?)", [pid, *counts])
    return bool(old)


def _decision(db, item, digest, decision, activity, evidence):
    db.execute(
        """INSERT INTO metron.metron.identity_decision
        VALUES (uuid(),?,?,?,?,now(),?)""",
        [item, digest, decision, activity, evidence],
    )


def process(owner: Database, item: UUID, *, new=False, target: UUID | None = None) -> str:
    resolving = new or target is not None
    with owner.read() as db:
        row = db.execute(
            """SELECT i.state,a.artifact_id FROM metron.metron.import_item i
            JOIN metron.metron.source_artifact a USING(run_id) WHERE item_id=?""",
            [item],
        ).fetchone()
        if resolving and row:
            prior = db.execute(
                """SELECT decision,activity_id FROM metron.metron.identity_decision
                WHERE item_id=? AND evidence='athlete'""",
                [item],
            ).fetchone()
            if prior and (
                (new and prior[0] == "new_recording")
                or (target == prior[1] and prior[0] == "revision_review")
            ):
                return row[0]
        if not row or row[0] != ("identity_review" if resolving else "queued"):
            raise ImportProblem("stale_item")
        source = activities.artifact(db, row[1])
    member = owner.read_member(source)
    decoder = version(activities.DECODER)
    try:
        record = details.decode(member.data)
        with owner.write() as db:
            if db.execute(
                "SELECT state FROM metron.metron.import_item WHERE item_id=?", [item]
            ).fetchone() != (row[0],):
                raise ImportProblem("stale_item")
            result = activities._save(
                db,
                source,
                member,
                decoder,
                record.summary,
                method=details.VERSION,
                new=new,
                target=target,
            )
            duplicate = _persist(db, result.processing_id, record)
            current = selection.review(db, result.activity_id)
            state = "duplicate" if duplicate else "new_recording"
            if result.processing_id in current.pending:
                state = "revision_review"
            _decision(
                db,
                item,
                member.digest,
                state,
                result.activity_id,
                "athlete" if resolving else "source",
            )
            _status(db, item, state, None, source.artifact_id, result.processing_id)
            # Other held wrappers of the exact same FIT now have conclusive evidence.
            if resolving:
                db.execute(
                    """UPDATE metron.metron.import_item SET state=?,issue=NULL,
                    processing_id=?,updated_at=now() WHERE state='identity_review'
                    AND item_id IN (SELECT item_id FROM metron.metron.identity_decision
                        WHERE fit_sha256=?)""",
                    ["duplicate" if new else state, result.processing_id, member.digest],
                )
                history.capture(db, "offline_item")
            return state
    except mapping.MappingError as error:
        if resolving or str(error) in ("missing_summary", "replay_drift"):
            raise ImportProblem(str(error)) from None
        state = "identity_review" if str(error) == "identity_review" else "failed"
        with owner.write() as db:
            _decision(db, item, member.digest, state, None, "source")
            _status(db, item, state, str(error), source.artifact_id)
            activities._record(
                db, source, decoder, member.index, error=str(error), method=details.VERSION
            )
        return state


def _input(path: Path) -> tuple[Literal["zip", "fit"], bytes]:
    # Check the exact bytes we will archive. A directory may contain unrelated ZIPs.
    def open_regular(name, flags):
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

    with open(path, "rb", opener=open_regular) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > fit.MAX_BYTES:
            raise mapping.MappingError("invalid_size")
        data = stream.read(fit.MAX_BYTES + 1)
    if len(data) != info.st_size:
        raise mapping.MappingError("changed_input")
    fmt = "zip" if path.suffix.lower() == ".zip" else "fit"
    if fit.member(data, fmt).data[8:12] != b".FIT":
        raise mapping.MappingError("invalid_fit")
    return fmt, data


def run(owner: Database, batch: UUID, paths: dict[int, Path]) -> None:
    jobs = items(owner, batch)
    if not jobs:
        raise ImportProblem("unknown_batch")
    for item, ordinal, run_id, state, status, artifact, _, _ in jobs:
        if state != "queued":
            continue
        if not artifact:
            if status or ordinal not in paths:
                with owner.write() as db:
                    if status == "running":
                        db.execute(
                            """UPDATE metron.metron.ingestion_run SET status='failed',
                            error_code='interrupted',finished_at=now() WHERE run_id=?""",
                            [run_id],
                        )
                    _status(db, item, "resupply", "interrupted")
                continue
            path = paths[ordinal]
            try:
                fmt, data = _input(path)
            except (OSError, mapping.MappingError) as error:
                code = "unreadable_input" if isinstance(error, OSError) else str(error)
                with owner.write() as db:
                    _status(db, item, "failed", code)
                continue
            owner.ingest(Export(run_id, fmt, expected_size=len(data)), BytesIO(data))
            del data
        process(owner, item)


def _detail_changes(db: Connection, before: UUID, after: UUID) -> dict:
    # Compare on source order, including missing rows and NULL transitions.
    changes = {}
    for table, row_type in (
        ("activity_sample", details.Sample),
        ("activity_lap", details.Lap),
        ("timer_event", details.TimerEvent),
    ):
        fields = row_type._fields
        counts = ", ".join(
            f"count(*) FILTER (WHERE a.{field} IS DISTINCT FROM b.{field})" for field in fields
        )
        result = db.execute(
            f"""SELECT {counts}
            FROM (SELECT * FROM metron.metron.{table} WHERE processing_id=?) a
            FULL JOIN (SELECT * FROM metron.metron.{table} WHERE processing_id=?) b
            USING(seq)""",
            [before, after],
        ).fetchall()[0]
        changes[table] = {key: n for key, n in zip(fields, result, strict=True) if n}
    return changes


def preview(owner: Database):
    """Private comparisons for interactive review only."""
    with owner.read() as db:
        for (aid,) in db.execute("SELECT activity_id FROM metron.metron.activity").fetchall():
            state = selection.review(db, aid)
            if state.current:
                row = state.current.summary
                yield (
                    f"activity={aid} selection={state.number} {row.start_at_utc} {row.distance_m} m"
                )
        for item, artifact_id, pid in db.execute("""SELECT item_id,artifact_id,processing_id
            FROM metron.metron.import_item
            WHERE state IN ('identity_review','revision_review')""").fetchall():
            if pid:
                aid = db.execute(
                    """SELECT activity_id FROM metron.metron.processing_run
                    JOIN metron.metron.source_revision USING(revision_id) WHERE processing_id=?""",
                    [pid],
                ).fetchall()[0][0]
                current = selection.review(db, aid)
                if current.current:
                    diff = owner.compare_summaries(aid, current.current.processing_id, pid)
                    counts = _detail_changes(db, current.current.processing_id, pid)
                    yield (
                        f"item={item} activity={aid} summary_changes={diff} "
                        f"changed_rows_by_field={counts}"
                    )
                else:
                    yield f"item={item} activity={aid} selection=0 no_current_selection"
            else:
                row = fit.decode(owner.read_member(activities.artifact(db, artifact_id)).data)
                yield f"item={item} {row.start_at_utc} {row.distance_m} m"


def approve(owner: Database, item: UUID, expected: int) -> None:
    with owner.write() as db:
        row = db.execute(
            """SELECT activity_id,processing_id,state FROM metron.metron.import_item
            JOIN metron.metron.processing_run USING(processing_id)
            JOIN metron.metron.source_revision USING(revision_id)
            WHERE item_id=? AND state IN ('revision_review','approved')""",
            [item],
        ).fetchone()
        if row is None:
            raise ImportProblem("invalid_candidate")
        if row[2] == "approved":
            current = selection.review(db, row[0]).current
            if current and current.processing_id == row[1]:
                return
            raise ImportProblem("stale_item")
        selection.approve(db, row[0], row[1], expected)
        db.execute(
            """UPDATE metron.metron.import_item SET state='approved',updated_at=now()
            WHERE processing_id=? AND state='revision_review'""",
            [row[1]],
        )
        history.capture(db, "offline_item")
