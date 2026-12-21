"""Explicit decisions over successful interpretations of a recording."""

from dataclasses import dataclass, replace
from uuid import UUID

from metron.ingestion.garmin.connect import overlay
from metron.persistence.activities import Interpretation, summaries
from metron.persistence.schema import Connection


class SelectionError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Selection:
    number: int
    current: Interpretation | None
    pending: tuple[UUID, ...]


def review(db: Connection, activity: UUID) -> Selection:
    results = {item.processing_id: item for item in summaries(db, activity)}
    history = db.execute(
        """SELECT selection_no,processing_id FROM metron.metron.activity_selection
        WHERE activity_id=? ORDER BY selection_no""",
        [activity],
    ).fetchall()
    for number, (stored, processing) in enumerate(history, 1):
        if stored != number or processing not in results:
            raise SelectionError("invalid_selection")
    current = results[history[-1][1]] if history else None
    if current:
        extra = db.execute(
            """SELECT o.evidence FROM metron.metron.connect_selection c
          JOIN metron.metron.connect_observation o USING(observation_id)
          WHERE c.activity_id=? AND c.selection_no=? AND o.processing_id=?""",
            [activity, len(history), current.processing_id],
        ).fetchone()
        if extra:
            current = replace(current, summary=overlay(current.summary, extra[0]))
    # One candidate per source and method, regardless of how often it was wrapped.
    rows = db.execute(
        """SELECT p.processing_id,p.revision_id,p.decoder_name,
        p.decoder_version,p.mapping_version FROM metron.metron.processing_run p
        JOIN metron.metron.source_revision r USING(revision_id)
        WHERE r.activity_id=? AND p.status='succeeded' ORDER BY p.processed_at,p.processing_id""",
        [activity],
    ).fetchall()
    keys = {pid: tuple(key) for pid, *key in rows}
    seen = {keys[pid] for _, pid in history}
    pending = []
    for pid in results:
        if keys[pid] not in seen:
            pending.append(pid)
            seen.add(keys[pid])
    return Selection(len(history), current, tuple(pending))


def approve(db: Connection, activity: UUID, processing: UUID, expected: int) -> Selection:
    state = review(db, activity)
    if state.current and state.current.processing_id == processing:
        return state
    if state.number != expected:
        raise SelectionError("stale_selection")
    if not any(i.processing_id == processing for i in summaries(db, activity)):
        raise SelectionError("invalid_candidate")
    previous = db.execute(
        """SELECT 1 FROM metron.metron.activity_selection
        WHERE activity_id=? AND processing_id=?""",
        [activity, processing],
    ).fetchone()
    db.execute(
        """INSERT INTO metron.metron.activity_selection VALUES (?,?,?,current_timestamp,?)""",
        [activity, state.number + 1, processing, "reverted" if previous else "accepted_change"],
    )
    return review(db, activity)
