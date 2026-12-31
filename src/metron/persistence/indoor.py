"""Recording-specific actuals. A new selection must never inherit old lap numbers."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from metron.persistence.explorer import Recording
from metron.persistence.schema import Connection

Pace = Annotated[float, Field(strict=True, ge=60, le=3600, allow_inf_nan=False)]


class Edit(BaseModel, extra="forbid"):
    selection: int
    processing: UUID
    revision: int
    paces: dict[int, Pace]


class Rep(BaseModel):
    seq: int
    seconds: float
    metres: float
    hr: int | None

    def distance(self, paces: dict[int, float]) -> float:
        return self.seconds * 1000 / paces[self.seq] if self.seq in paces else self.metres


class View(Edit):
    stale: bool
    reps: list[Rep]
    calibrated_m: float | None
    lap_total_m: float | None
    marked: bool


def is_treadmill(row: Recording) -> bool:
    return row.summary.subtype == "treadmill" or row.listing_environment == "treadmill"


def current(db: Connection, row: Recording) -> Edit | None:
    head = db.execute(
        """SELECT selection_no, processing_id, revision, laps, seconds_per_km
        FROM metron.metron.indoor_pace_revision WHERE activity_id=? ORDER BY revision DESC LIMIT 1""",
        [row.id],
    ).fetchone()
    if not head:
        return None
    selection, processing, revision, laps, paces = head
    return Edit(
        selection=selection,
        processing=processing,
        revision=revision,
        paces=dict(zip(laps, paces, strict=True)),
    )


def matches(edit: Edit, row: Recording) -> bool:
    return edit.selection == row.selection and edit.processing == row.processing


def view(db: Connection, row: Recording) -> View:
    head = current(db, row)
    stale = bool(head and head.paces and not matches(head, row))
    laps = db.execute(
        """SELECT seq,timer_s,distance_m,avg_hr_bpm,intensity
        FROM metron.metron.activity_lap WHERE processing_id=? ORDER BY seq""",
        [row.processing],
    ).fetchall()
    marked = any(l[4] == "active" for l in laps)
    reps = [
        Rep(seq=i, seconds=t, metres=d, hr=h)
        for i, t, d, h, label in laps
        if label == ("active" if marked else "interval") and t and t > 0 and d and d > 0
    ]
    return View(
        selection=row.selection,
        processing=row.processing,
        revision=head.revision if head else 0,
        paces=head.paces if head and not stale else {},
        stale=stale,
        reps=reps,
        marked=marked,
        calibrated_m=row.summary.distance_m,
        lap_total_m=sum(l[2] for l in laps)
        if laps and all(l[2] is not None for l in laps)
        else None,
    )


def append(db: Connection, identifier: UUID, edit: Edit) -> None:
    db.execute(
        """INSERT INTO metron.metron.indoor_pace_revision
        VALUES (?,?,?,?,?,?,now())""",
        [
            identifier,
            edit.revision + 1,
            edit.selection,
            edit.processing,
            list(edit.paces),
            list(edit.paces.values()),
        ],
    )
