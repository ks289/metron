"""Dated race evidence, distinct from predictions and reference conversions."""

from calendar import monthrange
from datetime import date
from uuid import UUID

from pydantic import BaseModel

from metron.performance import reference
from metron.persistence.performance import Result


class Point(BaseModel):
    result: Result
    personal_best: bool
    recent: bool
    representative: bool


class Rung(BaseModel):
    distance_m: float
    history: list[Point]
    best: Result | None
    selected: Result | None
    best_gap: float | None
    selected_gap: float | None
    equivalents: list[float]
    difference_pct: list[float | None]


class Ladder(BaseModel):
    version: str = "race-ladder-v2"
    reference_version: str = reference.VERSION
    exponent: float = reference.EXPONENT
    first: date
    through: date
    anchors: list[Result]
    rows: list[Rung]
    unknown_timing: int


def window_start(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    if year < 1:
        return date.min
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def build(results: list[Result], day: date, months: int, trials: bool) -> Ladder:
    first = window_start(day, months)
    category = [r for r in results if (r.kind == "trial" or r.timing == "self_timed") == trials]
    eligible = [r for r in category if r.timing != "unknown"]
    # Prefer reviewed anchors, then recency. Never imply an unreviewed anchor is current.
    anchors = sorted(
        eligible,
        key=lambda r: (r.relevance == "Representative", r.relevance != "Context only", r.event_day),
        reverse=True,
    )
    rows = []
    previous_best = previous_selected = None
    for distance in reference.LADDER:
        best = selected = None
        history = []
        # Persistence orders by event day then fastest finish. Equal times retain first PB.
        for result in eligible:
            if result.distance_mm != distance * 1000:
                continue
            improved = best is None or result.finish_ms < best.finish_ms
            if improved:
                best = result
            recent = result.event_day >= first
            representative = recent and result.relevance == "Representative"
            if representative and (selected is None or result.event_day > selected.event_day):
                selected = result
            history.append(
                Point(
                    result=result,
                    personal_best=improved,
                    recent=recent,
                    representative=representative,
                )
            )
        best_mark = best.mark() if best else None
        selected_mark = selected.mark() if selected else None
        equivalents = [reference.equivalent(a.mark(), distance).time_s for a in anchors]
        rows.append(
            Rung(
                distance_m=distance,
                history=history,
                best=best,
                selected=selected,
                best_gap=reference.gap(best_mark, previous_best),
                selected_gap=reference.gap(selected_mark, previous_selected),
                equivalents=equivalents,
                difference_pct=[
                    100 * (seconds / best_mark.time_s - 1) if best_mark else None
                    for seconds in equivalents
                ],
            )
        )
        previous_best, previous_selected = best_mark, selected_mark
    return Ladder(
        first=first,
        through=day,
        anchors=anchors,
        rows=rows,
        unknown_timing=len(category) - len(eligible),
    )


class Candidate(BaseModel):
    activity_id: UUID
    day: date | None
    name: str
    kind: str
    distance_m: float | None
    elapsed_s: float | None
    dismissed: bool
    matches: list[Result]


def discover(recordings, results: list[Result], hidden: set[UUID]) -> list[Candidate]:
    linked = {r.activity_id for r in results}
    candidates = []
    for row in recordings:
        purpose = row.purpose.effective
        if row.id in linked or purpose not in ("Race", "Time trial"):
            continue
        metres = row.summary.distance_m
        # A GPS tolerance is only for suggesting links, never for assigning a rung.
        matches = [
            r
            for r in results
            if not r.activity_id
            and r.event_day == row.local_date
            and metres
            and abs(metres * 1000 - r.distance_mm) <= 0.03 * r.distance_mm
        ]
        candidates.append(
            Candidate(
                activity_id=row.id,
                day=row.local_date,
                name=row.source_title or row.title,
                kind="race" if purpose == "Race" else "trial",
                distance_m=metres,
                elapsed_s=row.summary.elapsed_duration_s,
                dismissed=row.id in hidden,
                matches=matches,
            )
        )
    return candidates
