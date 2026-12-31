"""Dated references and observations. No conversion from reps to race predictions."""

from datetime import date
from math import log
from uuid import UUID

from pydantic import BaseModel

from metron.domain.training_insights import Prescription, similarity
from metron.performance import reference
from metron.persistence.performance import Result

BANDS = dict(
    zip(
        reference.LADDER,
        [(45, 180), (90, 300), (150, 480), (240, 1500), (480, 3600), (2400, 10800)],
        strict=True,
    )
)


class Effort(BaseModel):
    id: UUID
    session: UUID
    day: date
    environment: str
    seconds: tuple[float, ...]
    recovery: tuple[float, ...]
    pace: float
    hr: float | None
    rpe: float
    corrected: bool

    def prescription(self) -> Prescription:
        return Prescription(
            "repeats", "pooled", "timed", self.seconds, "seconds", self.recovery, "moving"
        )


class Row(BaseModel):
    distance_m: float
    anchor: Result | None
    reference_s: float | None
    latest: Effort | None
    previous: Effort | None
    change: float | None


class Shape(BaseModel):
    version: str = "work-evidence-v1"
    through: date
    rows: list[Row]


def comparable(a: Effort, b: Effort) -> bool:
    if a.hr is None or b.hr is None or abs(a.hr - b.hr) > 5 or abs(a.rpe - b.rpe) > 1:
        return False
    for left, right in ((a, b), (b, a)):
        match = similarity(left.prescription(), right.prescription())
        if not match or not match.close:
            return False
    return True


def build(day: date, results: list[Result], work: list[Effort], excluded: set[str]) -> Shape:
    anchors = [
        r
        for r in results
        if r.event_day <= day
        and r.relevance == "Representative"
        and r.effort == "Maximal"
        and r.timing != "unknown"
    ]
    recent = sorted((e for e in work if e.day <= day), key=lambda e: (e.day, e.id), reverse=True)
    rows = []
    for distance, (low, high) in BANDS.items():
        anchor = min(
            anchors,
            key=lambda r: (
                abs(log(r.mark().distance_m / distance)),
                -r.event_day.toordinal(),
                r.result_id,
            ),
            default=None,
        )
        # Marathon support needs sustained work. Never join separated repeats.
        candidates = [
            e
            for e in recent
            if distance != 42195 and low <= sum(e.seconds) / len(e.seconds) <= high
        ]
        latest = next(iter(candidates), None)
        previous = None
        if latest:
            previous = next(
                (
                    e
                    for e in candidates
                    if e.day < latest.day
                    and e.session != latest.session
                    and f"pair:{latest.session}:{e.session}" not in excluded
                    and comparable(latest, e)
                ),
                None,
            )
        rows.append(
            Row(
                distance_m=distance,
                anchor=anchor,
                reference_s=reference.equivalent(anchor.mark(), distance).time_s
                if anchor
                else None,
                latest=latest,
                previous=previous,
                change=latest.pace - previous.pace if latest and previous else None,
            )
        )
    return Shape(through=day, rows=rows)
