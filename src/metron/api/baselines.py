"""Save pre-race comparisons and score explicit, versioned outcome links."""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from metron.api.performance import access, selected
from metron.performance import reference
from metron.performance.baselines import Snapshot
from metron.persistence import baselines, performance

router = APIRouter(prefix="/performance/baselines")
PAGE_SIZE = 20


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_day: date
    distance_mm: performance.Distance
    goal_ms: performance.Finish | None = None
    timezone: Annotated[str, Field(min_length=1, max_length=100)]


class Outcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result_id: UUID
    result_revision: Annotated[int, Field(ge=1, strict=True)]
    expected_revision: Annotated[int, Field(ge=0, strict=True)]


class Page(BaseModel):
    items: list[Snapshot]
    next_offset: int | None


def clock() -> datetime:
    return datetime.now(UTC)


def local_day(instant: datetime, timezone: str) -> date:
    try:
        return instant.astimezone(ZoneInfo(timezone)).date()
    except ZoneInfoNotFoundError, ValueError:
        raise HTTPException(422, "invalid_baseline_timezone") from None


@router.get("")
def history(request: Request, response: Response, offset: Annotated[int, Query(ge=0)] = 0) -> Page:
    with access(request, response) as db:
        rows = baselines.page(db, offset, PAGE_SIZE + 1)
    return Page(
        items=rows[:PAGE_SIZE], next_offset=offset + PAGE_SIZE if len(rows) > PAGE_SIZE else None
    )


@router.put("/{identifier}")
def save(identifier: UUID, plan: Plan, request: Request, response: Response) -> Snapshot:
    if plan.distance_mm / 1000 not in reference.LADDER:
        raise HTTPException(422, "invalid_baseline_distance")
    with access(request, response, write=True) as db:
        if existing := baselines.find(db, identifier):
            if any(getattr(existing, key) != value for key, value in plan.model_dump().items()):
                raise HTTPException(409, "baseline_snapshot_exists")
            return existing
        instant = clock()
        today = local_day(instant, plan.timezone)
        if plan.event_day <= today:
            raise HTTPException(422, "baseline_requires_future_event")
        return baselines.insert(
            db,
            identifier,
            instant,
            today,
            plan.timezone,
            plan.event_day,
            plan.distance_mm,
            plan.goal_ms,
        )


@router.put("/{identifier}/outcome")
def score(identifier: UUID, link: Outcome, request: Request, response: Response) -> Snapshot:
    with access(request, response, write=True) as db:
        snapshot = baselines.find(db, identifier)
        if snapshot is None:
            raise HTTPException(404, "unknown_baseline_snapshot")
        head = next(iter(snapshot.comparisons), None)
        if (
            head
            and head.result.result_id == link.result_id
            and head.result.revision == link.result_revision
        ):
            return snapshot
        if link.expected_revision != (head.revision if head else 0):
            raise HTTPException(409, "baseline_outcome_changed")
        result = selected(db, link.result_id)
        if result.revision != link.result_revision:
            raise HTTPException(409, "baseline_result_changed")
        instant = clock()
        if snapshot.event_day > local_day(instant, snapshot.timezone):
            raise HTTPException(422, "baseline_event_pending")
        if (
            result.distance_mm != snapshot.distance_mm
            or result.event_day != snapshot.event_day
            or result.kind != "race"
            or result.timing not in {"chip", "gun"}
            or not result.effort
            or not result.relevance
        ):
            raise HTTPException(422, "baseline_requires_matching_reviewed_result")
        return baselines.compare(db, snapshot, result, instant)
