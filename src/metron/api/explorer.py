"""Typed read-only explorer endpoints served by the local database owner."""

import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel

from metron.domain import classification, recording_purpose
from metron.domain.summary import Summary
from metron.ingestion.garmin.mapping import MappingError
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import explorer
from metron.persistence.archive import ArchiveError
from metron.persistence.indoor import is_treadmill
from metron.persistence.store import StorageError

router = APIRouter(prefix="/activities")
Environment = Literal["all", "indoor", "outdoor", "unknown"]
Signal = Literal["hr", "pace"]
Selection = Annotated[int, Query(ge=1)]


class Row(BaseModel):
    id: UUID
    selection: int
    title: str
    local_date: date | None
    date_source: str
    start_at_utc: datetime
    indoor: bool | None
    distance_m: float | None
    timer_duration_s: float | None


class Page(BaseModel):
    items: list[Row]
    next_cursor: str | None
    undated: int
    purpose_options: list[str]


class Detail(BaseModel):
    treadmill: bool
    recording: Row
    summary: Summary
    laps: int
    samples: int
    timer_events: int
    pending: bool
    decoder_version: str
    mapping_version: str
    connect_selected: bool
    connect_distance_m: float | None
    connect_rpe_raw: float | None
    connect_description: str | None
    source_title: str | None
    purpose: recording_purpose.Purpose
    purpose_options: tuple[str, ...]
    workout_analysis: classification.Evidence | None
    classification_pending: bool


class Lap(BaseModel):
    seq: int
    distance_m: float | None
    timer_s: float | None
    elapsed_s: float | None
    avg_hr_bpm: int | None
    avg_cadence_steps_min: float | None


class Laps(BaseModel):
    items: list[Lap]
    next_offset: int | None


class Stream(BaseModel):
    points: list[explorer.Point]
    smoothed_points: list[explorer.Point] | None
    smoothing_window_s: int | None
    start_s: float
    end_s: float
    available: int
    examined: int
    sampled: bool
    more: bool
    unit: Literal["bpm", "s/km"]


@contextmanager
def reading(request, response):
    response.headers["Cache-Control"] = "no-store"
    owner = request.app.state.database
    try:
        with owner.read() as db:
            yield owner, db
    except StorageError, ArchiveError, MappingError, PilotError, ValueError, KeyError, IndexError:
        raise HTTPException(503, "recording_data_unavailable") from None


def row(record):
    s = record.summary
    return Row(
        id=record.id,
        selection=record.selection,
        title=record.title,
        local_date=record.local_date,
        date_source=record.date_source,
        start_at_utc=s.start_at_utc,
        indoor=s.indoor,
        distance_m=s.distance_m,
        timer_duration_s=s.timer_duration_s,
    )


@router.get("")
def browse(
    request: Request,
    response: Response,
    first: date | None = None,
    last: date | None = None,
    environment: Environment = "all",
    purpose: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=300)] = None,
) -> Page:
    if first and last and first > last:
        raise HTTPException(422, "invalid_dates")
    filters = [str(first), str(last), environment]
    if purpose is not None:
        filters.append(purpose)
    boundary = None
    if cursor:
        try:
            stamp, identifier, saved = json.loads(cursor)
            boundary = (datetime.fromisoformat(stamp), UUID(identifier))
            if saved != filters or boundary[0].utcoffset() is None:
                raise ValueError
        except ValueError, TypeError, AttributeError:
            raise HTTPException(422, "invalid_cursor") from None
    with reading(request, response) as (owner, db):
        rows = []
        undated = 0
        purpose_options = dict.fromkeys(recording_purpose.CHOICES)
        for record in explorer.read_recordings(db, owner):
            effective = record.purpose.effective
            if effective:
                purpose_options.setdefault(effective)
            if purpose is not None and (effective or "unspecified") != purpose:
                continue
            indoor = record.summary.indoor
            if (
                environment != "all"
                and indoor is not {"indoor": True, "outdoor": False, "unknown": None}[environment]
            ):
                continue
            day = record.local_date
            undated += day is None
            if (first and (day is None or day < first)) or (last and (day is None or day > last)):
                continue
            if boundary and (record.summary.start_at_utc, record.id) >= boundary:
                continue
            if len(rows) <= limit:
                rows.append(row(record))
        next_cursor = None
        if len(rows) > limit:
            rows.pop()
            tail = rows[-1]
            next_cursor = json.dumps(
                [tail.start_at_utc.isoformat(), str(tail.id), filters], separators=(",", ":")
            )
        return Page(
            items=rows,
            next_cursor=next_cursor,
            undated=undated,
            purpose_options=list(purpose_options),
        )


def selected(db, identifier, selection=None):
    current = explorer.current(db, identifier)
    if not current:
        exists = db.execute(
            "SELECT 1 FROM metron.metron.activity WHERE activity_id=?", [identifier]
        ).fetchone()
        raise HTTPException(
            409 if exists else 404, "no_selection" if exists else "unknown_activity"
        )
    if selection is not None and current[0] != selection:
        raise HTTPException(409, "selection_changed")
    return current


@router.get("/{identifier}")
def detail(identifier: UUID, request: Request, response: Response) -> Detail:
    with reading(request, response) as (owner, db):
        _, pid, _ = selected(db, identifier)
        record = next(explorer.read_recordings(db, owner, identifier))
        version, method = db.execute(
            """SELECT decoder_version,mapping_version
            FROM metron.metron.processing_run WHERE processing_id=?""",
            [pid],
        ).fetchall()[0]
        counts = db.execute(
            """SELECT laps,samples,events FROM metron.metron.detail_coverage
            WHERE processing_id=?""",
            [pid],
        ).fetchone() or (0, 0, 0)
        pending = db.execute(
            """SELECT 1 FROM metron.metron.api_item i
            JOIN metron.metron.connect_observation o USING(observation_id)
            WHERE o.activity_id=? AND i.state='revision_review'
            UNION ALL SELECT 1 FROM metron.metron.import_item i
            JOIN metron.metron.processing_run p USING(processing_id)
            JOIN metron.metron.source_revision r USING(revision_id)
            WHERE r.activity_id=? AND i.state='revision_review' LIMIT 1""",
            [identifier, identifier],
        ).fetchone()
        evidence = record.connect_evidence
        work_pending = (
            record.analysis is None
            and db.execute(
                """SELECT 1 FROM metron.metron.activity_selection s
               LEFT JOIN metron.metron.workout_classification c USING(activity_id)
               WHERE s.activity_id=? AND s.selection_no=? AND (
                   c.activity_id IS NOT NULL OR s.selected_at >= (
                       SELECT applied_at FROM metron.metron.schema_migration
                       WHERE name='0015_workout_classification.sql'
                   )
               )""",
                [identifier, record.selection],
            ).fetchone()
            is not None
        )
        return Detail(
            treadmill=is_treadmill(record),
            recording=row(record),
            summary=record.summary,
            laps=counts[0],
            samples=counts[1],
            timer_events=counts[2],
            pending=bool(pending),
            decoder_version=version,
            mapping_version=method,
            connect_selected=bool(evidence),
            connect_distance_m=evidence.get("distance"),
            source_title=record.source_title,
            purpose=record.purpose,
            purpose_options=recording_purpose.CHOICES,
            workout_analysis=record.analysis,
            classification_pending=work_pending,
            connect_rpe_raw=evidence.get("directWorkoutRpe"),
            connect_description=(
                description if isinstance(description := evidence.get("description"), str) else None
            ),
        )


@router.get("/{identifier}/laps")
def laps(
    identifier: UUID,
    request: Request,
    response: Response,
    selection: Selection,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Laps:
    with reading(request, response) as (_, db):
        _, pid, _ = selected(db, identifier, selection)
        records = db.execute(
            """SELECT seq,distance_m,timer_s,elapsed_s,avg_hr_bpm,
            avg_cadence_steps_min FROM metron.metron.activity_lap
            WHERE processing_id=? ORDER BY seq LIMIT 101 OFFSET ?""",
            [pid, offset],
        ).fetchall()
        return Laps(
            items=[
                Lap(**dict(zip(Lap.model_fields, record, strict=True))) for record in records[:100]
            ],
            next_offset=offset + 100 if len(records) > 100 else None,
        )


@router.get("/{identifier}/stream")
def stream(
    identifier: UUID,
    request: Request,
    response: Response,
    selection: Selection,
    signal: Signal = "hr",
    smooth: bool = False,
    start_s: Annotated[float, Query(ge=0, le=604800)] = 0,
    span_s: Annotated[float, Query(gt=0, le=86400)] = 21600,
    budget: Annotated[int, Query(ge=4, le=1200)] = 600,
    historical: bool = False,
) -> Stream:
    with reading(request, response) as (_, db):
        if historical:
            history = db.execute(
                """SELECT s.processing_id,a.start_at_utc
                FROM metron.metron.activity_selection s
                JOIN metron.metron.activity_summary a USING(processing_id)
                WHERE s.activity_id=? AND s.selection_no=?""",
                [identifier, selection],
            ).fetchone()
            if history is None:
                raise HTTPException(404, "unknown_selection")
            pid, start = history
        else:
            _, pid, start = selected(db, identifier, selection)
        column = {"hr": "hr_bpm", "pace": "speed_m_s"}[signal]
        first = start + timedelta(seconds=start_s)
        end = first + timedelta(seconds=span_s)
        # Keep null timestamp rows between in-window rows to preserve breaks.
        rows = db.execute(
            f"""WITH bounds AS (
            SELECT min(seq) lo,max(seq) hi FROM metron.metron.activity_sample
            WHERE processing_id=? AND recorded_at>=? AND recorded_at<?
        )
        SELECT s.seq,s.recorded_at,
            CASE WHEN s.recorded_at>=? AND s.recorded_at<? THEN s.{column} END,
            coalesce(e.status='stop',false),e.seq
        FROM metron.metron.activity_sample s CROSS JOIN bounds b
        ASOF LEFT JOIN (
            SELECT * FROM metron.metron.timer_event WHERE status IN ('start','stop')
            QUALIFY row_number() OVER (
                PARTITION BY processing_id,recorded_at ORDER BY seq DESC)=1
        ) e
          ON s.processing_id=e.processing_id AND s.recorded_at>=e.recorded_at
        WHERE s.processing_id=? AND s.seq BETWEEN b.lo AND b.hi
        ORDER BY s.seq""",
            [pid, first, end, first, end, pid],
        ).fetchall()
        points = explorer.signal_points(rows, start, pace=signal == "pace")
        latest = db.execute(
            """SELECT max(recorded_at) FROM metron.metron.activity_sample
            WHERE processing_id=?""",
            [pid],
        ).fetchall()[0][0]
        end_s = (
            min(start_s + span_s, max(start_s, (latest - start).total_seconds()))
            if latest
            else start_s
        )
        drawn = explorer.sample(points, start_s, end_s, budget)
        smoothed = None
        if smooth:
            continuous = explorer.signal_points(
                rows, start, pace=signal == "pace", max_gap_s=explorer.SMOOTH_MAX_GAP_S
            )
            smoothed = explorer.sample(explorer.window_medians(continuous), start_s, end_s, budget)
        return Stream(
            points=drawn,
            smoothed_points=smoothed,
            smoothing_window_s=explorer.SMOOTH_WINDOW_S if smooth else None,
            start_s=start_s,
            end_s=end_s,
            available=len(points),
            examined=len(rows),
            sampled=len(points) > len(drawn),
            more=bool(latest and latest >= end),
            unit="bpm" if signal == "hr" else "s/km",
        )
