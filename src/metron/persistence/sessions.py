"""Append-only session definitions and selected lap boundaries."""

from datetime import datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, TypeAdapter

from metron.domain import sessions
from metron.persistence import explorer
from metron.persistence.schema import Connection

TABLE = "metron.metron.logical_session_revision"
MEMBERS = TypeAdapter(tuple[sessions.Member, ...])


class Revision(BaseModel):
    revision: int
    members: tuple[sessions.Member, ...]
    saved_at: datetime | None = None


def decode(row) -> Revision:
    revision, members, saved_at = row
    return Revision(revision=revision, members=MEMBERS.validate_json(members), saved_at=saved_at)


def latest(db: Connection) -> dict[UUID, Revision]:
    return {
        identifier: decode(row)
        for identifier, *row in db.execute(
            f"""SELECT session_id,revision,members,saved_at FROM {TABLE}
            QUALIFY row_number() OVER (PARTITION BY session_id ORDER BY revision DESC)=1"""
        ).fetchall()
    }


def history(db: Connection, identifier: UUID, before: int | None, limit: int) -> list[Revision]:
    return [
        decode(row)
        for row in db.execute(
            f"""SELECT revision,members,saved_at FROM {TABLE}
            WHERE session_id=? AND (? IS NULL OR revision<?)
            ORDER BY revision DESC LIMIT ?""",
            [identifier, before, before, limit],
        ).fetchall()
    ]


def append(
    db: Connection, identifier: UUID, revision: int, members: tuple[sessions.Member, ...]
) -> None:
    db.execute(
        f"INSERT INTO {TABLE} VALUES (?,?,?,now())",
        [identifier, revision, MEMBERS.dump_json(members).decode()],
    )


def laps(db: Connection, recording: explorer.Recording) -> list[sessions.Lap]:
    reference = recording.summary.start_at_utc
    rows = db.execute(
        """SELECT seq,start_at,end_at,timer_s,distance_m,intensity,workout_step_index,elapsed_s,
                  lead(start_at) OVER (ORDER BY seq) next_start,
                  row_number() OVER (ORDER BY seq DESC)=1 is_last
           FROM metron.metron.activity_lap WHERE processing_id=? ORDER BY seq""",
        [recording.processing],
    ).fetchall()
    result = []
    for seq, first, last, timer, distance, label, step, elapsed, following, is_last in rows:
        if first is None or first < reference:
            continue
        start = (first - reference).total_seconds()
        end = (last - reference).total_seconds() if last is not None else None
        limit = (
            (following - reference).total_seconds()
            if following is not None
            else (recording.summary.elapsed_duration_s if is_last else None)
        )
        bound = sessions.lap_bound(start, end, elapsed, limit)
        if bound is not None:
            finish, source = bound
            result.append(sessions.Lap(seq, start, finish, timer, distance, label, step, source))
    return result


def nearest_sample(db: Connection, recording: explorer.Recording, offset: float) -> float | None:
    start = recording.summary.start_at_utc
    target = start + timedelta(seconds=offset)
    match = db.execute(
        """SELECT recorded_at FROM metron.metron.activity_sample
           WHERE processing_id=? AND recorded_at BETWEEN ? AND ?
           ORDER BY abs(epoch(recorded_at)-epoch(?)),recorded_at LIMIT 1""",
        [
            recording.processing,
            max(start, target - timedelta(seconds=2)),
            target + timedelta(seconds=2),
            target,
        ],
    ).fetchone()
    return (match[0] - start).total_seconds() if match else None
