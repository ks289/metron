"""Approved zone settings and bounded intensity reports from selected FIT rows."""

from collections.abc import Sequence
from contextlib import contextmanager
from datetime import date, timedelta
from itertools import groupby
from operator import itemgetter
from typing import Annotated
from uuid import UUID

import duckdb
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from metron.api.explorer import reading, selected
from metron.api.training_summary import read_summary, reporting_window
from metron.api.workout_refresh import schedule
from metron.domain import intensity, running, training_summary
from metron.persistence import explorer, indoor, sessions, zones
from metron.persistence.errors import Reason, StorageError
from metron.persistence.schema import Connection

router = APIRouter()
Timezone = Annotated[str, Query(min_length=1, max_length=100)]


class Approval(zones.Proposal):
    expected_revision: Annotated[int, Field(strict=True, ge=0)]


@contextmanager
def settings(request: Request, response: Response, *, write: bool = False):
    response.headers["Cache-Control"] = "no-store"
    owner = request.app.state.database
    try:
        with owner.write() if write else owner.read() as db:
            yield db
    except StorageError as exc:
        detail = Reason.MIGRATE.value if exc.reason == Reason.MIGRATE else "zones_unavailable"
        raise HTTPException(503, detail) from None
    except duckdb.Error:
        raise HTTPException(503, "zones_unavailable") from None


@router.get("/training/zones")
def history(request: Request, response: Response) -> list[zones.Version]:
    with settings(request, response) as db:
        return zones.history(db)


@router.post("/training/zones/approve")
def approve(
    body: Approval, request: Request, response: Response, tasks: BackgroundTasks
) -> zones.Version:
    with settings(request, response, write=True) as db:
        try:
            fields = zones.Proposal.model_validate(body.model_dump(exclude={"expected_revision"}))
            result = zones.approve(db, fields, body.expected_revision)
            if result.track == "hr":
                schedule(tasks, request, db)
            return result
        except zones.Conflict:
            raise HTTPException(409, "zone_version_changed") from None


class Exposure(BaseModel):
    seconds: float | None
    eligible_seconds: float
    share: float | None


class Axis(BaseModel):
    usable_seconds: float
    zero_speed_seconds: float
    missing_signal_seconds: float
    classified_seconds: float
    domains_seconds: tuple[float, float, float] | None
    domain_shares: tuple[float, float, float] | None
    near_lt1: Exposure
    near_lt2: Exposure


class Source(BaseModel):
    activity_id: UUID
    selection: int
    processing_id: UUID
    local_date: date | None
    pace_revision: int | None
    hr_revision: int | None
    marathon_revision: int | None


class Report(BaseModel):
    method: str = intensity.VERSION
    max_gap_s: int = intensity.MAX_GAP_S
    scope: date | None
    through: date | None
    timezone: str
    zone_as_of: date | None
    sources: list[Source]
    versions: list[zones.Version]
    elapsed_seconds: float | None
    elapsed_recordings: int
    active_seconds: float | None
    timed_recordings: int
    unobserved_active_seconds: float | None
    pace: Axis
    hr: Axis
    marathon: Exposure
    reasons: dict[str, int]
    discovery: training_summary.Coverage | None
    undated_recordings: int


def exposure_view(value: intensity.Exposure) -> Exposure:
    return Exposure(
        seconds=value.time,
        eligible_seconds=value.eligible_s,
        share=value.in_band_s / value.eligible_s if value.eligible_s else None,
    )


def axis_view(value: intensity.Axis, eligible_seconds: float) -> Axis:
    classified = sum(value.domains)
    return Axis(
        usable_seconds=value.usable_s,
        zero_speed_seconds=value.zero_s,
        missing_signal_seconds=max(0, eligible_seconds - value.usable_s - value.zero_s),
        classified_seconds=classified,
        domains_seconds=(value.domains[0], value.domains[1], value.domains[2])
        if classified
        else None,
        domain_shares=(
            (
                value.domains[0] / classified,
                value.domains[1] / classified,
                value.domains[2] / classified,
            )
            if classified
            else None
        ),
        near_lt1=exposure_view(value.near_lt1),
        near_lt2=exposure_view(value.near_lt2),
    )


def streams(db: Connection, ids: list[UUID]):
    # Bind all selected processing IDs and scan in batches, once per stream.
    samples = db.execute(
        """SELECT processing_id,recorded_at,speed_m_s,hr_bpm,altitude_m,distance_m,cadence_steps_min
           FROM metron.metron.activity_sample WHERE processing_id=ANY(?)
           ORDER BY processing_id,seq""",
        [ids],
    ).fetchall()
    events = db.execute(
        """SELECT processing_id,recorded_at,status FROM metron.metron.timer_event
           WHERE processing_id=ANY(?) ORDER BY processing_id,seq""",
        [ids],
    ).fetchall()
    return (
        {
            key: [intensity.Sample(*row[1:]) for row in rows]
            for key, rows in groupby(samples, itemgetter(0))
        },
        {
            key: [intensity.Event(*row[1:]) for row in rows]
            for key, rows in groupby(events, itemgetter(0))
        },
    )


def report(
    db: Connection,
    recordings: Sequence[explorer.Recording],
    zone_as_of: date | None,
    timezone: str,
    period: training_summary.Period | None = None,
    undated_recordings: int = 0,
) -> Report:
    samples, events = streams(db, [row.processing for row in recordings])
    versions = zones.history(db)
    used = {}
    sources = []
    ledger = intensity.Ledger()
    for row in recordings:
        on = zone_as_of or row.local_date
        pace = zones.effective(versions, "pace", on)
        hr = zones.effective(versions, "hr", on)
        marathon = zones.effective(versions, "marathon", on)
        for track, version in zip(zones.TRACKS, (pace, hr, marathon), strict=True):
            if version:
                used[track, version.revision] = version
            else:
                ledger.reasons[f"no_{track}_version"] += 1
        sources.append(
            Source(
                activity_id=row.id,
                selection=row.selection,
                processing_id=row.processing,
                local_date=row.local_date,
                pace_revision=pace.revision if pace else None,
                hr_revision=hr.revision if hr else None,
                marathon_revision=marathon.revision if marathon else None,
            )
        )
        if on is None:
            ledger.reasons["no_recording_date"] += 1
        ledger.add(
            samples.get(row.processing, []),
            events.get(row.processing, []),
            row.summary.timer_duration_s,
            row.summary.elapsed_duration_s,
            pace.boundary() if pace else None,
            hr.boundary() if hr else None,
            marathon.marathon if marathon else None,
        )
    return Report(
        scope=period.first if period else None,
        through=period.through if period else None,
        timezone=timezone,
        zone_as_of=zone_as_of,
        sources=sources,
        versions=list(used.values()),
        elapsed_seconds=ledger.elapsed_s if ledger.elapsed_recordings else None,
        elapsed_recordings=ledger.elapsed_recordings,
        active_seconds=ledger.active_s if ledger.timed_recordings else None,
        timed_recordings=ledger.timed_recordings,
        unobserved_active_seconds=(
            max(0, ledger.active_s - ledger.eligible_s) if ledger.timed_recordings else None
        ),
        pace=axis_view(ledger.pace, ledger.eligible_s),
        hr=axis_view(ledger.hr, ledger.eligible_s),
        marathon=exposure_view(ledger.marathon),
        reasons=dict(ledger.reasons),
        discovery=period.coverage if period else None,
        undated_recordings=undated_recordings,
    )


@router.get("/activities/{identifier}/intensity")
def recording(
    identifier: UUID,
    selection: Annotated[int, Query(ge=1)],
    as_of: date,
    timezone: Timezone,
    request: Request,
    response: Response,
    current: bool = False,
) -> Report:
    today, _ = reporting_window(as_of, timezone, "week", 1)
    try:
        with reading(request, response) as (owner, db):
            selected(db, identifier, selection)
            record = next(explorer.read_recordings(db, owner, identifier))
            return report(db, [record], today if current else None, timezone)
    except duckdb.Error:
        raise HTTPException(503, "intensity_unavailable") from None


@router.get("/training/intensity")
def period(
    as_of: date,
    timezone: Timezone,
    method: training_summary.Method,
    request: Request,
    response: Response,
    current: bool = False,
) -> Report:
    today, bounds = reporting_window(as_of, timezone, method, 1)
    try:
        with reading(request, response) as (owner, db):
            records = list(explorer.read_recordings(db, owner))
            summary = read_summary(
                owner, db, bounds, as_of, timezone, method, today, recordings=records
            )
            window = summary.periods[0]
            included = [
                row
                for row in records
                if row.local_date is not None and window.first <= row.local_date <= window.through
            ]
            return report(
                db,
                included,
                today if current else None,
                timezone,
                window,
                summary.undated_recordings,
            )
    except duckdb.Error:
        raise HTTPException(503, "intensity_unavailable") from None


@router.get("/activities/{identifier}/running")
def running_splits(
    identifier: UUID, selection: Annotated[int, Query(ge=1)], request: Request, response: Response
) -> running.Breakdown:
    with reading(request, response) as (owner, db):
        _, pid, start = selected(db, identifier, selection)
        row = next(explorer.read_recordings(db, owner, identifier))
        edit = indoor.current(db, row) if indoor.is_treadmill(row) else None
        corrections = ()
        if edit and edit.paces and indoor.matches(edit, row):
            corrections = tuple(
                running.Correction(
                    start + timedelta(seconds=lap.start_s),
                    start + timedelta(seconds=lap.end_s),
                    edit.paces[lap.seq],
                )
                for lap in sessions.laps(db, row)
                if lap.seq in edit.paces
            )
        samples, events = streams(db, [pid])
        return running.breakdown(
            samples.get(pid, []), events.get(pid, []), row.summary.timer_duration_s, corrections
        )
