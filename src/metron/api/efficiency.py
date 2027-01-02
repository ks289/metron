"""Bounded reports for the Training efficiency and durability views."""

from collections import Counter
from datetime import date
from typing import Literal, cast
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel

from metron.analytics import aerobic_progress, efficiency, long_runs, preparation
from metron.api.explorer import reading
from metron.api.intensity import Timezone
from metron.api.long_runs import current_day
from metron.api.sessions import catalogue
from metron.domain import efficiency as rules
from metron.persistence import assessments

router = APIRouter(prefix="/training/aerobic-efficiency")
type Setting = Literal["outdoor", "treadmill", "other"]


class Milestone(BaseModel):
    id: UUID
    day: date
    name: str
    family: str
    protocol: str | None
    revision: int


class Report(BaseModel):
    version: str = rules.VERSION
    periods: rules.Periods
    milestones: list[Milestone]
    window_s: int = rules.WINDOW_S
    environment: Setting
    terrain: rules.Terrain
    axis: rules.Axis
    previous: list[rules.Point] = []
    recent: list[rules.Point] = []
    bands: list[rules.Band] = []
    curves: list[list[tuple[float, float]]] = []
    excluded: dict[str, int] = {}
    other_terrain: int = 0
    runs: list[efficiency.LongPoint] = []
    matches: dict[UUID, list[UUID]] = {}
    progress: aerobic_progress.Progress | None = None


@router.get("")
def report(
    request: Request,
    response: Response,
    through: date,
    timezone: Timezone,
    view: Literal["efficiency", "durability", "progress"] = "efficiency",
    days: int = 56,
    environment: Setting = "outdoor",
    terrain: rules.Terrain = "lower_climbing",
    axis: rules.Axis = "hr",
    corrected: bool = False,
    duration: int | None = Query(None, ge=0, multiple_of=30),
) -> Report:
    if days not in (28, 56, 84):
        raise HTTPException(422, "invalid_efficiency_period")
    today = current_day(through, timezone)
    span = rules.periods(through, days)
    with reading(request, response) as (owner, db):
        key = (preparation.revision_key(db, today), through, span.previous_first)
        cache = getattr(request.app.state, "aerobic_cache", {})
        evidence = {}
        views = ("efficiency", "durability") if view == "progress" else (view,)
        cat = None
        for name in views:
            cached = cache.get(name)
            if cached and cached[0] == key:
                evidence[name] = cached[1]
                continue
            if cat is None:
                cat = catalogue(db, owner)
            evidence[name] = (
                efficiency.collect(db, cat, through, span.previous_first, (rules.WINDOW_S,))
                if name == "efficiency"
                else list(efficiency.long_points(db, cat, span.previous_first, through))
            )
            request.app.state.aerobic_cache = {
                **getattr(request.app.state, "aerobic_cache", {}),
                name: (key, evidence[name]),
            }
        milestones = [
            Milestone(
                id=r.assessment_id,
                day=r.day,
                name=r.name,
                family=r.family,
                protocol=r.protocol,
                revision=r.revision,
            )
            for family in ("efficiency", "durability")
            for r in assessments.page(db, family, "all", 0, 50)
            if span.previous_first <= r.day <= through
        ]
    selection: rules.Terrain = "treadmill" if environment == "treadmill" else terrain
    result = Report(
        periods=span, milestones=milestones, environment=environment, terrain=selection, axis=axis
    )
    if "efficiency" in evidence:
        windows, reasons = cast(
            tuple[dict[int, list[rules.Point]], dict[int, Counter[tuple[str, str]]]],
            evidence["efficiency"],
        )
        same = [p for p in windows[rules.WINDOW_S] if p.environment == environment]
        points = [
            p
            for p in same
            if p.terrain == selection
            and (p.override_revision is not None) == (environment == "treadmill" and corrected)
        ]
        if view == "progress":
            runs = [
                run
                for run in cast(list[efficiency.LongPoint], evidence["durability"])
                if run.environment == environment and run.terrain == selection
            ]
            result.progress = aerobic_progress.calculate(points, runs, span, duration)
            return result
        result.other_terrain = sum(p.terrain != selection for p in same)
        result.excluded = {
            reason: count
            for (env, reason), count in reasons[rules.WINDOW_S].items()
            if env == environment
        }
        result.previous = [p for p in points if p.day < span.recent_first]
        result.recent = [p for p in points if p.day >= span.recent_first]
        width = 10 if axis == "hr" else 15
        result.bands = rules.summaries(result.previous, result.recent, axis, width)
        if selection != "unknown":
            result.curves = rules.shared_curves(result.previous, result.recent, axis, width)
    else:
        result.runs = sorted(
            (
                r
                for r in cast(list[efficiency.LongPoint], evidence["durability"])
                if r.environment == environment
            ),
            key=lambda r: r.day,
            reverse=True,
        )
        result.matches = {
            row.id: [
                candidate.id
                for candidate in result.runs
                if candidate.day < row.day and efficiency.comparable(row, candidate)
            ]
            for row in result.runs
        }
    return result


@router.get("/{identifier}/trace")
def drill(
    identifier: UUID,
    recording: UUID,
    request: Request,
    response: Response,
) -> efficiency.Trace:
    with reading(request, response) as (owner, db):
        cat = catalogue(db, owner)
        anchor = cat.owner_ids.get(identifier, identifier)
        scope = long_runs.scope(db, cat, anchor) if anchor in cat.recordings else None
        measured = efficiency.trace(db, cat, scope, recording) if scope else None
        if measured is None:
            raise HTTPException(404, "durability_trace_unavailable")
        return measured
