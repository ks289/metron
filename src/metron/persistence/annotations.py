"""Athlete-owned snapshots keyed by recording, independent of source revisions."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from metron.domain.recording_purpose import CHOICES
from metron.persistence.schema import Connection


class Fields(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    note: Annotated[str, Field(max_length=4000)] | None
    purpose: Annotated[str, Field(max_length=120)] | None
    rpe: Annotated[int, Field(strict=True, ge=1, le=10)] | None

    @field_validator("note", "purpose", mode="before")
    @classmethod
    def normalise_text(cls, value):
        return value.strip() or None if isinstance(value, str) else value


class Revision(Fields):
    revision: int
    saved_at: datetime | None


class UnknownPurpose(Exception):
    pass


class Conflict(Exception):
    def __init__(self, current: Revision):
        self.current = current


EMPTY = Revision(revision=0, saved_at=None, note=None, purpose=None, rpe=None)
COLUMNS = "revision,note,purpose,rpe,saved_at"
TABLE = "metron.metron.activity_annotation"


def history(db: Connection, activity: UUID, before: int | None, limit: int) -> list[Revision]:
    rows = db.execute(
        f"""SELECT {COLUMNS} FROM {TABLE}
        WHERE activity_id=? AND (? IS NULL OR revision<?)
        ORDER BY revision DESC LIMIT ?""",
        [activity, before, before, limit],
    ).fetchall()
    return [
        Revision(revision=rev, note=note, purpose=purpose, rpe=rpe, saved_at=at)
        for rev, note, purpose, rpe, at in rows
    ]


def current(db: Connection, activity: UUID) -> Revision:
    return next(iter(history(db, activity, None, 1)), EMPTY)


def save(db: Connection, activity: UUID, expected: int, fields: Fields) -> Revision:
    """Caller holds the single writer for both comparison and insert."""
    head = current(db, activity)
    values = fields.model_dump()
    if expected <= head.revision and values == head.model_dump(include=set(Fields.model_fields)):
        return head
    if head.revision != expected:
        raise Conflict(head)
    if fields.purpose is not None and fields.purpose not in CHOICES:
        prior = db.execute(
            f"SELECT 1 FROM {TABLE} WHERE activity_id=? AND purpose=? LIMIT 1",
            [activity, fields.purpose],
        ).fetchone()
        if not prior:
            raise UnknownPurpose
    inserted = db.execute(
        f"""INSERT INTO {TABLE} VALUES (?,?,?,?,?,now())
        RETURNING saved_at""",
        [activity, head.revision + 1, fields.note, fields.purpose, fields.rpe],
    ).fetchall()
    return Revision(revision=head.revision + 1, saved_at=inserted[0][0], **values)
