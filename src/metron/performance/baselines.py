"""Deterministic pre-race baseline selection and signed comparisons."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, TypeAdapter

from metron.performance import reference, shape
from metron.performance.preparation import eligible
from metron.persistence.performance import Result

METHOD = "race-baselines-v1"


class Baseline(BaseModel):
    kind: Literal["exact_distance", "fixed_reference"]
    source: Result
    source_age_days: int
    time_s: float
    pace_s_km: float
    goal_gap_s: float | None
    goal_gap_s_km: float | None


ENTRIES = TypeAdapter(list[Baseline])


class Error(BaseModel):
    kind: Literal["exact_distance", "fixed_reference"]
    signed_s: float
    absolute_s: float
    signed_s_km: float


class Comparison(BaseModel):
    revision: int
    compared_at: datetime
    result: Result
    errors: list[Error]


class Snapshot(BaseModel):
    snapshot_id: UUID
    saved_at: datetime
    saved_day: date
    timezone: str
    event_day: date
    distance_mm: int
    goal_ms: int | None
    method: str
    baselines: list[Baseline]
    comparisons: list[Comparison]


def choose(results: list[Result], day: date, distance_m: float, goal_ms: int | None):
    qualified = [r for r in results if r.event_day <= day and eligible(r)]
    fixed = shape.nearest(qualified, distance_m, day)
    exact = fixed if fixed and fixed.mark().distance_m == distance_m else None
    rows = []
    for kind, source in (("exact_distance", exact), ("fixed_reference", fixed)):
        if source is None:
            continue
        mark = reference.equivalent(source.mark(), distance_m)
        gap = mark.time_s - goal_ms / 1000 if goal_ms is not None else None
        rows.append(
            Baseline(
                kind=kind,
                source=source,
                source_age_days=(day - source.event_day).days,
                time_s=mark.time_s,
                pace_s_km=mark.pace,
                goal_gap_s=gap,
                goal_gap_s_km=gap * 1000 / distance_m if gap is not None else None,
            )
        )
    return rows


def errors(rows: list[Baseline], actual: Result) -> list[Error]:
    mark = actual.mark()
    return [
        Error(
            kind=row.kind,
            signed_s=mark.time_s - row.time_s,
            absolute_s=abs(mark.time_s - row.time_s),
            signed_s_km=mark.pace - row.pace_s_km,
        )
        for row in rows
    ]
