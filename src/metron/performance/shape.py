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


class Point(BaseModel):
    day: date
    reference_s: float | None
    race_s: float | None
    sets: int


class GoalGap(BaseModel):
    target_s: float | None
    target_pace: float | None
    deficit: float | None
    reference_gap: float | None
    target_gap: float | None
    gap_difference: float | None


class Row(BaseModel):
    best: Result | None
    history: list[Point]
    four_week_delta_s: float | None
    anchor_age_days: int | None
    recent_sets: int
    matches: list[Effort]
    goal: GoalGap

    distance_m: float
    rep_band_s: tuple[int, int] | None
    anchor: Result | None
    reference_s: float | None
    latest: Effort | None
    previous: Effort | None
    change: float | None


class Shape(BaseModel):
    exponent: float = reference.EXPONENT
    version: str = "work-evidence-v2"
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


def nearest(anchors: list[Result], distance: float, day: date) -> Result | None:
    return min(
        (r for r in anchors if r.event_day <= day),
        key=lambda r: (
            abs(log(r.mark().distance_m / distance)),
            -r.event_day.toordinal(),
            r.result_id,
        ),
        default=None,
    )


def series(
    day: date, distance: float, anchors: list[Result], races: list[Result], sets: list[Effort]
) -> list[Point]:
    # Include actual race dates between Sundays. Counts always refer to trailing seven days.
    dates = {day}
    dates.update(r.event_day for r in races + anchors)
    first = min(dates | {e.day for e in sets})
    dates.update(
        date.fromordinal(i)
        for i in range(day.toordinal() - (day.weekday() + 1) % 7, first.toordinal() - 1, -7)
    )
    points = []
    for cutoff in sorted(dates):
        source = nearest(anchors, distance, cutoff)
        points.append(
            Point(
                day=cutoff,
                reference_s=reference.equivalent(source.mark(), distance).time_s
                if source
                else None,
                race_s=min((r.mark().time_s for r in races if r.event_day == cutoff), default=None),
                sets=sum(0 <= (cutoff - e.day).days < 7 for e in sets),
            )
        )
    return points


def build(
    day: date,
    results: list[Result],
    work: list[Effort],
    excluded: set[str],
    target: reference.Mark | None = None,
) -> Shape:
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
    sources = {d: nearest(anchors, d, day) for d in BANDS}
    marks = {d: reference.equivalent(r.mark(), d) for d, r in sources.items() if r}
    goals = reference.compare(None, target, marks)
    prior = date.fromordinal(max(1, day.toordinal() - 28))
    for (distance, (low, high)), goal in zip(BANDS.items(), goals, strict=True):
        anchor = sources[distance]
        old = nearest(anchors, distance, prior)
        races = [
            r
            for r in results
            if r.event_day <= day and r.timing != "unknown" and r.distance_mm == distance * 1000
        ]
        # Marathon support needs sustained work. Never join separated repeats.
        candidates = [
            e
            for e in recent
            if distance != 42195 and low <= sum(e.seconds) / len(e.seconds) <= high
        ]
        latest = next(iter(candidates), None)
        matches = [
            e
            for e in candidates
            if latest
            and e.day < latest.day
            and e.session != latest.session
            and f"pair:{latest.session}:{e.session}" not in excluded
            and comparable(latest, e)
        ]
        previous = next(iter(matches), None)
        rows.append(
            Row(
                best=min(
                    races, key=lambda r: (r.finish_ms, r.event_day, r.result_id), default=None
                ),
                goal=GoalGap(
                    target_s=goal.target_s,
                    target_pace=goal.target_pace,
                    deficit=goal.deficit,
                    reference_gap=goal.actual_gap,
                    target_gap=goal.target_gap,
                    gap_difference=goal.gap_difference,
                ),
                history=series(day, distance, anchors, races, candidates),
                matches=matches,
                recent_sets=sum(e.day > prior for e in candidates),
                anchor_age_days=(day - anchor.event_day).days if anchor else None,
                four_week_delta_s=marks[distance].time_s
                - reference.equivalent(old.mark(), distance).time_s
                if old and anchor
                else None,
                distance_m=distance,
                rep_band_s=(low, high) if distance != 42195 else None,
                anchor=anchor,
                reference_s=marks[distance].time_s if anchor else None,
                latest=latest,
                previous=previous,
                change=latest.pace - previous.pace if latest and previous else None,
            )
        )
    return Shape(through=day, rows=rows)
