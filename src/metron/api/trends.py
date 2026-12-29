"""Bounded training trends from one consistent archive snapshot."""

from collections import defaultdict
from datetime import date
from threading import Lock
from typing import Literal

import duckdb
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, TypeAdapter, ValidationError

from metron.api.explorer import reading
from metron.api.intensity import Timezone
from metron.api.load import Contribution, Totals, contributions, totals
from metron.api.sessions import catalogue
from metron.api.training_summary import read_summary, reporting_window
from metron.domain import load, trends
from metron.domain import training_summary as training
from metron.persistence import load as profiles
from metron.persistence import trend_history, zone_preview_cache
from metron.persistence.database import StorageError

router = APIRouter()
Metric = Literal["distance", "timer", "rpe", "trimp"]
Mode = Literal["calendar", "rolling"]
LOAD_METRICS = ("rpe", "trimp")
METRICS: tuple[Metric, ...] = ("distance", "timer", *LOAD_METRICS)
VERSION = "daily-training-trends-v1"
HISTORY_FORMAT = "daily-training-history-v1"
History = dict[Metric, dict[date, trends.Daily]]
history_json = TypeAdapter(History)
history_lock = Lock()


class Comparison(BaseModel):
    recent: trends.Point
    baseline: trends.Point
    recent_mean: float | None
    baseline_mean: float | None
    ratio: float | None


class Report(BaseModel):
    version: str = VERSION
    input_method: str
    metric: Metric
    as_of: date
    timezone: str
    points: list[trends.Point]
    comparison: Comparison | None = None
    weeks: list[trends.Week] = []


def daily(
    period: training.Period, metric: Metric, values: list[Contribution], total: Totals
) -> trends.Daily:
    coverage = period.coverage
    checked = coverage.checked == 1 and not coverage.unresolved
    field = period.distance_m if metric == "distance" else period.timer_s
    if metric not in LOAD_METRICS or period.recordings == 0:
        value = field.value
        return trends.Daily(
            value,
            checked and value is not None and field.known == field.eligible,
            rest=period.recordings == 0 and value == 0,
        )
    measure = total.rpe if metric == "rpe" else total.trimp
    revisions = (
        tuple(sorted({v.trimp.profile_revision for v in values if v.trimp.profile_revision}))
        if metric == "trimp"
        else ()
    )
    return trends.Daily(
        measure.value,
        checked and measure.complete,
        measure.covered_s,
        measure.timer_s if field.known == field.eligible else None,
        revisions,
    )


def calculate_history(owner, db, today: date, timezone: str) -> History:
    cat = catalogue(db, owner)
    selected = [
        row for row in cat.recordings.values() if row.local_date and row.local_date <= today
    ]
    discovery = db.execute("SELECT min(first_day) FROM metron.metron.backfill_window").fetchone()
    first = min(
        [today, *(row.local_date for row in selected if row.local_date)]
        + ([discovery[0]] if discovery and discovery[0] else [])
    )
    bounds = [
        trends.trailing(today - offset * training.DAY, 1)
        for offset in range((today - first).days + 1)
    ]
    volumes = read_summary(
        owner, db, bounds, today, timezone, "week", today, recordings=cat.recordings.values()
    )
    by_day = defaultdict(list)
    for value in contributions(db, cat, selected, profiles.history(db)):
        by_day[value.day].append(value)
    history: History = {metric: {} for metric in METRICS}
    for period in volumes.periods:
        values = by_day[period.first]
        total = totals(values)
        for metric in METRICS:
            history[metric][period.first] = daily(period, metric, values, total)
    return history


def read_history(request: Request, response: Response, today: date, timezone: str) -> History:
    methods = (HISTORY_FORMAT, VERSION, training.VERSION, load.RPE_METHOD, load.TRIMP_METHOD)
    # Keep simultaneous chart requests from each rebuilding the same archive.
    with history_lock:
        with reading(request, response) as (owner, db):
            key = trend_history.key(db, today, methods)
            cached = zone_preview_cache.load(db, key)
            if cached:
                try:
                    history = history_json.validate_json(cached)
                    if set(history) == set(METRICS):
                        return history
                except ValidationError:
                    pass  # Derived data can always be rebuilt from the archive.
            history = calculate_history(owner, db, today, timezone)
        try:
            with owner.write() as db:
                zone_preview_cache.save(db, key, history_json.dump_json(history).decode())
        except StorageError, duckdb.Error:
            # A busy or temporarily unwritable cache cannot hide an available calculation.
            pass
        return history


@router.get("/training/trends")
def training_trends(
    request: Request,
    response: Response,
    as_of: date,
    timezone: Timezone,
    method: training.Method = "week",
    mode: Mode = "calendar",
    metric: Metric = "distance",
    width: int = 7,
) -> Report:
    if width not in (7, 28, 90):
        raise HTTPException(422, "invalid_trend_width")
    today, periods = reporting_window(as_of, timezone, method, 12)
    try:
        comparison_end = min(as_of, today - training.DAY)
        spans = (
            list(reversed(periods))
            if mode == "calendar"
            else [
                trends.trailing(as_of - offset * training.DAY, width)
                for offset in reversed(range(90))
            ]
        )
        selected_start = periods[0].first
        week_start = training.start_of(selected_start, "week")
    except OverflowError:
        raise HTTPException(422, "invalid_reporting_date_or_timezone") from None
    try:
        ledger = read_history(request, response, today, timezone)[metric]
    except duckdb.Error:
        raise HTTPException(503, "training_trends_unavailable") from None

    comparison = None
    weeks = []
    if metric in LOAD_METRICS:
        recent = trends.aggregate(ledger, trends.trailing(comparison_end, 7), comparison_end)
        baseline = trends.aggregate(ledger, trends.trailing(comparison_end, 28), comparison_end)
        short, long = trends.mean(recent), trends.mean(baseline)
        comparison = Comparison(
            recent=recent,
            baseline=baseline,
            recent_mean=short,
            baseline_mean=long,
            ratio=short / long if short is not None and long else None,
        )
        while week_start <= as_of:
            span = training.Bounds(week_start, week_start + 7 * training.DAY)
            weeks.append(trends.variability(ledger, trends.aggregate(ledger, span, as_of)))
            week_start = span.end
    return Report(
        metric=metric,
        as_of=as_of,
        timezone=timezone,
        input_method={"rpe": load.RPE_METHOD, "trimp": load.TRIMP_METHOD}.get(
            metric, training.VERSION
        ),
        points=[trends.aggregate(ledger, span, as_of) for span in spans],
        comparison=comparison,
        weeks=weeks,
    )
