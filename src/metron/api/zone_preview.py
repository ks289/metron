"""Provisional preview and its rebuildable cache, separate from approved zones."""

import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from itertools import batched
from typing import Literal

import duckdb
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ValidationError

from metron.api.explorer import reading
from metron.api.intensity import Timezone, streams
from metron.api.training_summary import reporting_window
from metron.api.zone_evidence import matches
from metron.domain import intensity, recording_purpose, training_summary, zone_evidence
from metron.domain import zone_preview as preview
from metron.performance import reference as race_reference
from metron.persistence import explorer, performance, zone_preview_cache, zones
from metron.persistence.database import Database
from metron.persistence.errors import StorageError
from metron.persistence.schema import Connection

router = APIRouter()
CALENDAR_METHOD = "current-zone-calendar-v1"
RACE_DISTANCES = (21_097_500, 42_195_000)
INPUT_METHODS = (
    preview.VERSION,
    intensity.VERSION,
    zone_evidence.VERSION,
    recording_purpose.VERSION,
    race_reference.VERSION,
)
EASY_NAME = re.compile(r"\b(easy|recovery)\b", re.IGNORECASE)


class Axis(BaseModel):
    status: Literal["provisional", "partial", "approved"]
    approved: zones.Version | None = None
    lt1: preview.Reference | None = None
    lt2: preview.Reference | None = None
    observed_seconds: float = 0
    distribution: preview.Distribution | None = None


class Report(BaseModel):
    method: str = preview.VERSION
    half_life_days: int = preview.HALF_LIFE
    history_first: date | None
    as_of: date
    period_first: date
    examined: int
    steady_recordings: int
    undated: int
    excluded: dict[str, int]
    active_seconds: float
    races: list[preview.RaceAnchor]
    pace: Axis
    hr: Axis
    calculated_at: datetime | None = None
    cached: bool = False


class Bundle(BaseModel):
    week: Report
    month: Report

    def for_period(self, method: training_summary.Method) -> Report:
        return self.week if method == "week" else self.month


class PeriodAxis(BaseModel):
    observed_seconds: float
    distribution: preview.Distribution | None


class Period(BaseModel):
    first: date
    last: date
    through: date
    active_seconds: float
    pace: PeriodAxis
    hr: PeriodAxis


class Calendar(BaseModel):
    method: str = CALENDAR_METHOD
    reference: Report
    weeks: list[Period]
    months: list[Period]
    cached: bool = False


def race_inputs(results: list[performance.Result], recordings: list[explorer.Recording]):
    seen = set()
    excluded = set()
    anchors = []
    for race in results:
        candidates = (
            [race.activity_id]
            if race.activity_id
            else [row.id for row in recordings if matches(race, row)]
        )
        excluded.update(candidates)
        if race.event_day in seen:
            continue
        seen.add(race.event_day)
        seconds = race.finish_ms / 1000
        anchors.append(
            preview.RaceAnchor(
                race.result_id,
                race.revision,
                race.event_name,
                race.event_day,
                race.distance_mm / 1000,
                seconds,
                race.mark().pace * (3600 / seconds) ** (1 - 1 / race_reference.EXPONENT),
            )
        )
    return anchors, excluded


def screen(db: Connection, history: list[explorer.Recording], excluded, first: date):
    selected = []
    reasons = Counter()
    daily: dict[date, preview.Coverage] = defaultdict(empty_coverage)
    for batch in batched(history, 24, strict=False):
        samples, events = streams(db, [row.processing for row in batch])
        for row in batch:
            data = samples.get(row.processing, [])
            timers = events.get(row.processing, [])
            day = row.local_date
            assert day is not None
            if day >= first:
                daily[day].add(data, timers, row.summary.timer_duration_s)
            if row.id in excluded:
                reasons["race_recording"] += 1
                continue
            windows, reason = intensity.active_windows(timers, row.summary.timer_duration_s)
            if reason:
                reasons[reason] += 1
                continue
            steady = list(zone_evidence.steady_windows(data, windows))
            if not steady:
                reasons["no_steady_window"] += 1
                continue
            easy = row.purpose.effective in ("Easy", "Recovery") or bool(
                EASY_NAME.search(row.source_title or "")
            )
            selected.extend(
                preview.Effort(row.id, row.selection, day, row.summary.indoor, easy, window)
                for window in steady
            )
    return selected, reasons, daily


def empty_coverage() -> preview.Coverage:
    return preview.Coverage(0, {"pace": defaultdict(float), "hr": defaultdict(float)})


def merge_coverage(coverage: preview.Coverage, values: preview.Coverage) -> None:
    coverage.active_s += values.active_s
    for signal in ("pace", "hr"):
        for value, seconds in values.histograms[signal].items():
            coverage.histograms[signal][value] += seconds


def for_period(daily: dict[date, preview.Coverage], first: date) -> preview.Coverage:
    coverage = empty_coverage()
    for day, values in daily.items():
        if day >= first:
            merge_coverage(coverage, values)
    return coverage


def axis(
    signal: preview.Signal,
    approved: zones.Version | None,
    references: tuple[preview.Reference, preview.Reference],
    coverage: preview.Coverage,
    *,
    classify_approved: bool = False,
) -> Axis:
    histogram = coverage.histograms[signal]
    if approved:
        approved_boundary = approved.boundary()
        view = (
            preview.approved_distribution(histogram, approved_boundary, signal)
            if classify_approved and approved_boundary
            else None
        )
        return Axis(
            status="approved",
            approved=approved,
            distribution=view,
            observed_seconds=sum(histogram.values()) if classify_approved else 0,
        )
    view = preview.distribution(histogram, *references, signal)
    return Axis(
        status="provisional" if all(item.range is not None for item in references) else "partial",
        lt1=references[0],
        lt2=references[1],
        observed_seconds=sum(histogram.values()),
        distribution=view,
    )


def calculate_bundle(
    db: Connection,
    rows: list[explorer.Recording],
    results: list[performance.Result],
    as_of: date,
    first_week: date,
    first_month: date,
    pace: zones.Version | None,
    hr: zones.Version | None,
) -> Bundle:
    history = [row for row in rows if row.local_date is not None and row.local_date <= as_of]
    races, excluded = race_inputs(results, rows)
    efforts, reasons, daily = screen(db, history, excluded, min(first_week, first_month))
    pace_refs, hr_refs = preview.references(efforts, races, as_of)
    history_first = min((r.local_date for r in history if r.local_date), default=None)
    steady_recordings = len({e.id for e in efforts})
    undated = sum(r.local_date is None for r in rows)
    now = datetime.now(UTC)

    def view(first: date) -> Report:
        coverage = for_period(daily, first)
        return Report(
            history_first=history_first,
            as_of=as_of,
            period_first=first,
            examined=len(history),
            steady_recordings=steady_recordings,
            undated=undated,
            excluded=dict(reasons),
            active_seconds=coverage.active_s,
            races=races,
            pace=axis("pace", pace, pace_refs, coverage),
            hr=axis("hr", hr, hr_refs, coverage),
            calculated_at=now,
        )

    return Bundle(week=view(first_week), month=view(first_month))


@router.get("/training/zones/preview")
def training_preview(
    as_of: date,
    timezone: Timezone,
    method: training_summary.Method,
    request: Request,
    response: Response,
) -> Report:
    _, periods = reporting_window(as_of, timezone, method, 1)
    first_week = training_summary.start_of(as_of, "week")
    first_month = training_summary.start_of(as_of, "month")
    try:
        with reading(request, response) as (owner, db):
            versions = zones.history(db)
            pace = zones.effective(versions, "pace", as_of)
            hr = zones.effective(versions, "hr", as_of)
            if pace and hr:
                return Report(
                    history_first=None,
                    as_of=as_of,
                    period_first=periods[0].first,
                    examined=0,
                    steady_recordings=0,
                    undated=0,
                    excluded={},
                    active_seconds=0,
                    races=[],
                    pace=Axis(status="approved", approved=pace),
                    hr=Axis(status="approved", approved=hr),
                )
            results = performance.race_history(db, as_of, RACE_DISTANCES)
            cache_key = zone_preview_cache.key(db, INPUT_METHODS, as_of, results, (pace, hr))
            cached = zone_preview_cache.load(db, cache_key)
            if cached:
                try:
                    return (
                        Bundle.model_validate_json(cached)
                        .for_period(method)
                        .model_copy(update={"cached": True})
                    )
                except ValidationError:
                    # Rebuild an unreadable or incompatible derived value.
                    pass
            rows = list(explorer.read_recordings(db, owner))
            bundle = calculate_bundle(db, rows, results, as_of, first_week, first_month, pace, hr)

        save_preview(owner, cache_key, bundle.model_dump_json())
        return bundle.for_period(method)
    except duckdb.Error:
        raise HTTPException(503, "zone_preview_unavailable") from None


def save_preview(owner: Database, cache_key: str, payload: str) -> None:
    try:
        with owner.write() as db:
            zone_preview_cache.save(db, cache_key, payload)
    except StorageError, duckdb.Error:
        # The computation is still useful if the optional cache cannot be written.
        pass


def calendar_periods(
    daily: dict[date, preview.Coverage],
    first: date,
    as_of: date,
    method: training_summary.Method,
    pace: zones.Version | None,
    hr: zones.Version | None,
    pace_refs: tuple[preview.Reference, preview.Reference],
    hr_refs: tuple[preview.Reference, preview.Reference],
) -> list[Period]:
    grouped: dict[date, preview.Coverage] = defaultdict(empty_coverage)
    for day, coverage in daily.items():
        merge_coverage(grouped[training_summary.start_of(day, method)], coverage)
    result = []
    start = training_summary.start_of(first, method)
    while start <= as_of:
        end = start + timedelta(days=7) if method == "week" else training_summary.month_after(start)
        last = end - training_summary.DAY
        values = grouped[start]
        pace_axis = axis("pace", pace, pace_refs, values, classify_approved=True)
        hr_axis = axis("hr", hr, hr_refs, values, classify_approved=True)
        result.append(
            Period(
                first=start,
                last=last,
                through=min(last, as_of),
                active_seconds=values.active_s,
                pace=PeriodAxis(
                    observed_seconds=pace_axis.observed_seconds, distribution=pace_axis.distribution
                ),
                hr=PeriodAxis(
                    observed_seconds=hr_axis.observed_seconds, distribution=hr_axis.distribution
                ),
            )
        )
        start = end
    return result


def calculate_calendar(
    db: Connection,
    rows: list[explorer.Recording],
    results: list[performance.Result],
    as_of: date,
    pace: zones.Version | None,
    hr: zones.Version | None,
) -> Calendar:
    history = [row for row in rows if row.local_date is not None and row.local_date <= as_of]
    first = min((r.local_date for r in history if r.local_date), default=as_of)
    races, excluded = race_inputs(results, rows)
    efforts, reasons, daily = screen(db, history, excluded, first)
    pace_refs, hr_refs = preview.references(efforts, races, as_of)
    empty = empty_coverage()
    reference = Report(
        history_first=first if history else None,
        as_of=as_of,
        period_first=as_of,
        examined=len(history),
        steady_recordings=len({e.id for e in efforts}),
        undated=sum(row.local_date is None for row in rows),
        excluded=dict(reasons),
        active_seconds=0,
        races=races,
        pace=axis("pace", pace, pace_refs, empty),
        hr=axis("hr", hr, hr_refs, empty),
        calculated_at=datetime.now(UTC),
    )
    return Calendar(
        reference=reference,
        weeks=calendar_periods(daily, first, as_of, "week", pace, hr, pace_refs, hr_refs),
        months=calendar_periods(daily, first, as_of, "month", pace, hr, pace_refs, hr_refs),
    )


@router.get("/training/zones/reanalysis")
def reanalysis(as_of: date, timezone: Timezone, request: Request, response: Response) -> Calendar:
    reporting_window(as_of, timezone, "week", 1)
    try:
        with reading(request, response) as (owner, db):
            versions = zones.history(db)
            pace = zones.effective(versions, "pace", as_of)
            hr = zones.effective(versions, "hr", as_of)
            races = performance.race_history(db, as_of, RACE_DISTANCES)
            cache_key = zone_preview_cache.key(
                db, (*INPUT_METHODS, CALENDAR_METHOD), as_of, races, (pace, hr)
            )
            cached = zone_preview_cache.load(db, cache_key)
            if cached:
                try:
                    return Calendar.model_validate_json(cached).model_copy(update={"cached": True})
                except ValidationError:
                    pass
            calendar = calculate_calendar(
                db,
                list(explorer.read_recordings(db, owner)),
                races,
                as_of,
                pace,
                hr,
            )
        save_preview(owner, cache_key, calendar.model_dump_json())
        return calendar
    except duckdb.Error:
        raise HTTPException(503, "zone_reanalysis_unavailable") from None
