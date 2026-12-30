"""Long-run history, execution comparisons and versioned membership review."""

from datetime import date, datetime
from threading import Lock
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import duckdb
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from metron.analytics import long_runs
from metron.api import load, trends
from metron.api.explorer import reading
from metron.api.intensity import Timezone
from metron.api.sessions import catalogue
from metron.api.training_summary import reporting_window
from metron.domain import long_runs as rules
from metron.domain import training_summary as training
from metron.domain import trends as calendar
from metron.persistence import load as profiles
from metron.persistence import trend_history, zone_preview_cache
from metron.persistence.errors import StorageError

router = APIRouter()
bundle_json = TypeAdapter(list[long_runs.Detail])
history_lock = Lock()


class Window(BaseModel):
    distance: calendar.Point
    rpe: calendar.Point
    trimp: calendar.Point


class Match(BaseModel):
    workout: long_runs.Overview
    differences: tuple[str, ...]
    drift_pct: float | None


class Page(BaseModel):
    version: str = rules.VERSION
    as_of: date
    items: list[long_runs.Overview]
    tags: list[str]
    total: int


class Report(BaseModel):
    version: str = rules.VERSION
    run: long_runs.Detail
    close: list[Match]
    qualified: list[Match]
    preceding_7: Window
    preceding_28: Window
    week: Window
    session_rpe_load: float | None
    session_rpe_complete: bool
    session_trimp: float | None
    session_trimp_complete: bool
    week_distance_share: float | None


class Edit(BaseModel):
    include: bool | None
    expected_revision: Annotated[int, Field(ge=0, strict=True)]
    note: Annotated[str | None, Field(max_length=500)] = None


def current_day(as_of: date, timezone: str) -> date:
    today, _ = reporting_window(as_of, timezone, "week", 1)
    if as_of.toordinal() <= 35:
        raise HTTPException(422, "invalid_reporting_date_or_timezone")
    return today


def archive(request, response, today):
    with history_lock:
        with reading(request, response) as (owner, db):
            revisions = db.execute(f"""
                SELECT (SELECT max(approved_at) FROM metron.metron.zone_revision),
                       (SELECT max(calculated_at) FROM metron.metron.workout_classification),
                       (SELECT count(*) FROM {long_runs.REVIEW} WHERE review_key LIKE 'long-run:%')
            """).fetchone()
            key = trend_history.key(db, today, (rules.VERSION, "archive-v4", repr(revisions)))
            payload = zone_preview_cache.load(db, key)
            if payload:
                try:
                    return bundle_json.validate_json(payload)
                except ValidationError:
                    pass
            cat = catalogue(db, owner)
            selected = [
                (scope, item)
                for scope, item in long_runs.catalogue(db, cat, today).values()
                if item.reasons
            ]
            contributions = {
                row.activity_id: row
                for row in load.contributions(
                    db,
                    cat,
                    [r for scope, _ in selected for r in scope.members],
                    profiles.history(db),
                )
            }
            for scope, item in selected:
                totals = load.totals([contributions[recording.id] for recording in scope.members])
                item.rpe_load, item.rpe_complete = totals.rpe.value, totals.rpe.complete
                item.trimp, item.trimp_complete = totals.trimp.value, totals.trimp.complete
            result = list(long_runs.analyses(db, selected))
        try:
            with owner.write() as db:
                zone_preview_cache.save(db, key, bundle_json.dump_json(result).decode())
        except StorageError, duckdb.Error:
            pass  # A measured report remains usable when the rebuildable cache cannot be saved.
        return result


@router.get("/training/long-runs")
def list_runs(
    request: Request,
    response: Response,
    as_of: date,
    timezone: Timezone,
    include_races: bool = False,
    tag: Annotated[str | None, Query(max_length=40)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page:
    today = current_day(as_of, timezone)
    try:
        rows = [
            row.item
            for row in archive(request, response, today)
            if row.item.day <= as_of
            and (include_races or not row.item.race or "athlete_included" in row.item.reasons)
        ]
    except duckdb.Error:
        raise HTTPException(503, "long_runs_unavailable") from None
    tags = sorted({item for row in rows for item in row.tags})
    selected = sorted(
        (row for row in rows if not tag or tag in row.tags),
        key=lambda row: (row.day, row.id),
        reverse=True,
    )
    return Page(as_of=as_of, items=selected[offset : offset + 25], tags=tags, total=len(selected))


def matches(
    focus: long_runs.Detail,
    prior: list[long_runs.Detail],
) -> tuple[list[Match], list[Match]]:
    ranked = []
    a = focus.item
    if not a.main_timer_s:
        return [], []
    for b in prior:
        item = b.item
        if item.day >= a.day or item.race != a.race or not item.main_timer_s:
            continue
        duration = abs(a.main_timer_s - item.main_timer_s) / a.main_timer_s
        differences = []
        if {"unknown", "mixed"} & {a.environment, item.environment}:
            differences.append("environment_unknown")
        elif a.environment != item.environment:
            differences.append("different_environment")
        if duration > 0.2:
            differences.append("different_duration")
        if not a.tags or not item.tags:
            differences.append("composition_unknown")
        elif a.tags != item.tags:
            differences.append("different_composition")
        if (focus.marathon_revision, focus.pace_revision, focus.hr_revision) != (
            b.marathon_revision,
            b.pace_revision,
            b.hr_revision,
        ):
            differences.append("different_reference")
        # Review a known quality prescription before pooling superficially similar tags.
        a_work = [s.end - s.first for s in focus.blocks if s.kind == "work"]
        b_work = [s.end - s.first for s in b.blocks if s.kind == "work"]
        if len(a_work) != len(b_work) or any(
            abs(x - y) > 0.2 * x for x, y in zip(a_work, b_work, strict=False)
        ):
            differences.append("different_work_blocks")
        ranked.append(
            (
                duration,
                Match(
                    workout=item,
                    differences=tuple(differences),
                    drift_pct=b.drift.percent if not differences else None,
                ),
            )
        )
    ranked.sort(key=lambda row: (len(row[1].differences), row[0], -row[1].workout.day.toordinal()))
    return (
        [m for _, m in ranked if not m.differences][:5],
        [m for _, m in ranked if m.differences][:5],
    )


def window(history: trends.History, span: training.Bounds, cutoff: date) -> Window:
    return Window(
        distance=calendar.aggregate(history["distance"], span, cutoff),
        rpe=calendar.aggregate(history["rpe"], span, cutoff),
        trimp=calendar.aggregate(history["trimp"], span, cutoff),
    )


@router.get("/activities/{identifier}/long-run")
def detail(identifier: UUID, request: Request, response: Response, timezone: Timezone) -> Report:
    try:
        today = datetime.now(ZoneInfo(timezone)).date()
    except ZoneInfoNotFoundError, ValueError:
        raise HTTPException(422, "invalid_reporting_date_or_timezone") from None
    try:
        with reading(request, response) as (owner, db):
            cat = catalogue(db, owner)
            anchor = cat.owner_ids.get(identifier, identifier)
            record = cat.recordings.get(anchor)
            if not record:
                raise HTTPException(404, "unknown_activity")
            found = long_runs.catalogue(db, cat, today).get(anchor)
            if found is None:
                raise HTTPException(404, "long_run_scope_unavailable")
            scope, item = found
            actual = load.totals(
                load.contributions(db, cat, list(scope.members), profiles.history(db))
            )
        archive_rows = archive(request, response, today)
        selected = next((result for result in archive_rows if result.item.id == anchor), None)
        if selected is None:
            # Keep the evidence and manual membership control usable for an unqualified run.
            with reading(request, response) as (_, db):
                selected = next(long_runs.analyses(db, [found]))
        close, qualified = matches(selected, archive_rows)
        history = trends.read_history(request, response, today, timezone)
        day = scope.day
        previous = day - training.DAY
        week_start = training.start_of(day, "week")
        week = window(history, training.Bounds(week_start, week_start + 7 * training.DAY), today)
        same_week = all(
            r.local_date and week_start <= r.local_date < week_start + 7 * training.DAY
            for r in scope.members
        )
        return Report(
            run=selected,
            close=close,
            qualified=qualified,
            preceding_7=window(history, calendar.trailing(previous, 7), previous),
            preceding_28=window(history, calendar.trailing(previous, 28), previous),
            week=week,
            session_rpe_load=actual.rpe.value,
            session_rpe_complete=actual.rpe.complete,
            session_trimp=actual.trimp.value,
            session_trimp_complete=actual.trimp.complete,
            week_distance_share=item.whole_distance_m / week.distance.value
            if same_week
            and item.whole_distance_m is not None
            and not week.distance.partial
            and week.distance.value
            else None,
        )
    except duckdb.Error, OverflowError:
        raise HTTPException(503, "long_runs_unavailable") from None


@router.put("/activities/{identifier}/long-run")
def review(identifier: UUID, body: Edit, request: Request, response: Response) -> long_runs.Review:
    owner = request.app.state.database
    response.headers["Cache-Control"] = "no-store"
    try:
        with owner.write() as db:
            cat = catalogue(db, owner)
            anchor = cat.owner_ids.get(identifier, identifier)
            if anchor not in cat.facts or long_runs.scope(db, cat, anchor) is None:
                raise HTTPException(404, "long_run_scope_unavailable")
            previous = long_runs.review_choices(db).get(anchor)
            revision = previous.revision if previous else 0
            choice = {None: "long_run_auto", True: "long_run_included", False: "long_run_excluded"}[
                body.include
            ]
            if previous and (previous.choice, previous.note) == (choice, body.note):
                return previous
            if revision != body.expected_revision:
                raise HTTPException(409, "long_run_review_changed")
            db.execute(
                f"INSERT INTO {long_runs.REVIEW} VALUES (?,?,?,?,now())",
                [f"long-run:{anchor}", revision + 1, choice, body.note],
            )
            return long_runs.Review(revision=revision + 1, choice=choice, note=body.note)
    except StorageError, duckdb.Error:
        raise HTTPException(503, "long_runs_unavailable") from None
