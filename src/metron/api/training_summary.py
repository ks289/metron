"""Read the selected volume and Garmin discovery evidence in one snapshot."""

from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import duckdb
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel

from metron.api.explorer import reading
from metron.domain import training_summary as training
from metron.persistence import explorer, reconcile

router = APIRouter()


class Summary(BaseModel):
    method: training.Method
    version: str
    as_of: date
    timezone: str
    read_at: datetime
    undated_recordings: int
    undated_issues: int
    unpublished_operations: int
    periods: list[training.Period]


@router.get("/training/summary")
def summary(
    request: Request,
    response: Response,
    as_of: date,
    timezone: Annotated[str, Query(min_length=1, max_length=100)],
    method: training.Method = "week",
    count: Annotated[int, Query(ge=1, le=36)] = 12,
) -> Summary:
    today, periods = reporting_window(as_of, timezone, method, count)

    try:
        with reading(request, response) as (owner, db):
            return read_summary(owner, db, periods, as_of, timezone, method, today)
    except duckdb.Error:
        raise HTTPException(503, "training_summary_unavailable") from None


def reporting_window(as_of: date, timezone: str, method: training.Method, count: int):
    try:
        clock = ZoneInfo(timezone)
        today = datetime.now(clock).date()
        if as_of > today:
            raise ValueError
        periods = training.periods(as_of, method, count)
    except ZoneInfoNotFoundError, ValueError, OverflowError:
        raise HTTPException(422, "invalid_reporting_date_or_timezone") from None
    return today, periods


def read_summary(owner, db, periods, as_of, timezone, method, today, *, recordings=None):
    report = reconcile.Report()
    first = periods[-1].first
    inventory = reconcile.inventory(owner, db, reconcile.Scope(first, as_of), report)
    links = {
        aid: external
        for aid, external in db.execute(
            "SELECT activity_id,external_id FROM metron.metron.source_identity "
            "WHERE provider='garmin'"
        ).fetchall()
    }
    dated = []
    selected = {}
    undated = 0
    for row in recordings if recordings is not None else explorer.read_recordings(db, owner):
        day = row.local_date
        if row.id in links:
            selected[links[row.id]] = day
        if day is None:
            undated += 1
        elif first <= day <= as_of:
            values = row.summary
            dated.append(
                training.Contribution(
                    day,
                    values.distance_m,
                    values.timer_duration_s,
                    values.elapsed_duration_s,
                    values.elevation_gain_m,
                )
            )

    issues = defaultdict(set)
    unknown = sum(value for key, value in report.issues.items() if key.startswith("offline_"))
    affected = inventory.unresolved | (inventory.known.keys() ^ selected.keys())
    affected |= {
        external
        for external in inventory.known.keys() & selected.keys()
        if inventory.known[external] != selected[external]
    }
    for external in affected:
        days = {inventory.known.get(external), selected.get(external)} - {None}
        if not days:
            unknown += 1
        for day in days:
            issues[day].add(external)
    unpublished = report.issues["unpublished_plan"] + report.issues["unpublished_sync"]
    return Summary(
        method=method,
        version=training.VERSION,
        as_of=as_of,
        timezone=timezone,
        read_at=datetime.now(UTC),
        undated_recordings=undated,
        undated_issues=unknown,
        unpublished_operations=unpublished,
        periods=training.summarise(
            periods,
            as_of,
            dated,
            inventory.days,
            issues,
            today=today,
            open_unknown=bool(undated or unknown or unpublished),
        ),
    )
