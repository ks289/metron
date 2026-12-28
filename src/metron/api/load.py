"""Read training-load evidence without changing recordings or session membership."""

from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from itertools import batched
from typing import Annotated, Literal
from uuid import UUID

import duckdb
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from metron.api.explorer import reading
from metron.api.intensity import Timezone, streams
from metron.api.sessions import Catalogue, catalogue
from metron.api.training_summary import reporting_window
from metron.domain import load, sessions, training_summary
from metron.persistence import explorer
from metron.persistence import load as profiles
from metron.persistence.errors import StorageError
from metron.persistence.schema import Connection

router = APIRouter()


class Edit(load.ProfileFields):
    expected_revision: Annotated[int, Field(strict=True, ge=0)]


class External(BaseModel):
    distance: training_summary.Metric
    timer: training_summary.Metric
    ascent: training_summary.Metric


class Contribution(BaseModel):
    activity_id: UUID
    day: date | None
    selection: int
    processing_id: UUID
    rating_activity_id: UUID | None
    rpe: load.RpeLoad
    trimp: load.Trimp


class Totals(BaseModel):
    rpe: load.Total
    trimp: load.Total


class Day(Totals):
    day: date


class Purpose(Totals):
    purpose: str


class Report(Totals):
    rpe_method: str = load.RPE_METHOD
    trimp_method: str = load.TRIMP_METHOD
    coverage_gate: float = load.HR_COVERAGE
    external: External
    recordings: list[Contribution]
    profiles: list[load.Profile]
    days: list[Day] = []
    purposes: list[Purpose] = []
    first: date | None = None
    through: date | None = None
    chronological: bool = True


class Evidence(BaseModel):
    activity_id: UUID
    selection: int
    day: date
    end_at: datetime
    mean_bpm: float


class PeakBand(BaseModel):
    window_s: int
    examples: list[Evidence]


@contextmanager
def profile_storage(request: Request, response: Response, *, write: bool = False):
    response.headers["Cache-Control"] = "no-store"
    owner = request.app.state.database
    try:
        with owner.write() if write else owner.read() as db:
            yield db
    except StorageError, duckdb.Error:
        raise HTTPException(503, "load_profile_unavailable") from None


@router.get("/training/load/profiles")
def profile_history(request: Request, response: Response) -> list[load.Profile]:
    with profile_storage(request, response) as db:
        return profiles.history(db)


@router.post("/training/load/profiles")
def save_profile(body: Edit, request: Request, response: Response) -> load.Profile:
    with profile_storage(request, response, write=True) as db:
        try:
            fields = load.ProfileFields.model_validate(
                body.model_dump(exclude={"expected_revision"})
            )
            return profiles.save(db, fields, body.expected_revision)
        except profiles.Conflict:
            raise HTTPException(409, "load_profile_changed") from None


def rating_sources(cat: Catalogue) -> dict[UUID, tuple[UUID | None, bool]]:
    sources = {}
    for state in cat.states.values():
        if len(state.members) < 2:
            continue
        facts = [cat.facts[member.activity_id] for member in state.members]
        treadmill = [fact.id for fact in facts if fact.treadmill]
        if treadmill:
            source = treadmill[0] if len(treadmill) == 1 else None
            verified = sessions.proves_chronology(facts)
            sources.update({fact.id: (source, verified) for fact in facts})
    return sources


def contributions(
    db: Connection,
    cat: Catalogue,
    recordings: list[explorer.Recording],
    versions: list[load.Profile],
) -> list[Contribution]:
    assignments = rating_sources(cat)
    ids = {assignments.get(recording.id, (recording.id, True))[0] for recording in recordings} - {
        None
    }
    local = dict(
        db.execute(
            """SELECT activity_id,rpe FROM metron.metron.activity_annotation
           WHERE activity_id=ANY(?)
           QUALIFY row_number() OVER (PARTITION BY activity_id ORDER BY revision DESC)=1""",
            [list(ids)],
        ).fetchall()
    )
    ratings = {
        aid: sessions.effort(
            local.get(aid),
            cat.recordings[aid].summary.workout_rpe_raw,
            cat.recordings[aid].connect_evidence.get("directWorkoutRpe"),
        )
        for aid in ids
        if aid is not None
    }
    result = []
    for batch in batched(recordings, 24, strict=False):
        samples, events = streams(db, [r.processing for r in batch])
        for r in batch:
            rating_id, valid = assignments.get(r.id, (r.id, True))
            rating = ratings.get(rating_id) if rating_id is not None else None
            timer = r.summary.timer_duration_s
            result.append(
                Contribution(
                    activity_id=r.id,
                    day=r.local_date,
                    selection=r.selection,
                    processing_id=r.processing,
                    rating_activity_id=rating_id,
                    rpe=load.measure_rpe(
                        timer,
                        rating.effective if rating else None,
                        rating.source if rating else None,
                        group=r.id in assignments,
                        chronology=valid,
                    ),
                    trimp=load.measure_trimp(
                        samples.get(r.processing, []),
                        events.get(r.processing, []),
                        timer,
                        load.effective(versions, r.local_date),
                    ),
                )
            )
    return result


def totals(values: list[Contribution]) -> Totals:
    return Totals(
        rpe=load.combine_rpe([value.rpe for value in values]),
        trimp=load.combine_trimp(
            [value.trimp for value in values], [value.rpe.timer_s for value in values]
        ),
    )


def build(
    db: Connection,
    cat: Catalogue,
    recordings: list[explorer.Recording],
    *,
    first: date | None = None,
    through: date | None = None,
    chronology: bool = True,
) -> Report:
    versions = profiles.history(db)
    values = contributions(db, cat, recordings, versions)
    summary = totals(values if chronology else [])
    external = External(
        distance=training_summary.total(
            [r.summary.distance_m for r in recordings] if chronology else [], checked_empty=False
        ),
        timer=training_summary.total(
            [r.summary.timer_duration_s for r in recordings] if chronology else [],
            checked_empty=False,
        ),
        ascent=training_summary.total(
            [r.summary.elevation_gain_m for r in recordings] if chronology else [],
            checked_empty=False,
        ),
    )
    days = []
    purposes = []
    if first is not None and through is not None:
        by_day = defaultdict(list)
        by_purpose = defaultdict(list)
        for value in values:
            by_day[value.day].append(value)
            # Group the timed legs under the main treadmill's purpose for both measures.
            purpose_id = (
                value.rating_activity_id
                if value.rpe.basis == "treadmill_group"
                else value.activity_id
            )
            purpose = (
                cat.recordings[purpose_id].purpose.effective if purpose_id is not None else None
            )
            by_purpose[purpose or "Unspecified"].append(value)
        purposes = [
            Purpose(purpose=purpose, **totals(group).model_dump())
            for purpose, group in sorted(
                by_purpose.items(), key=lambda entry: (entry[0] == "Unspecified", entry[0])
            )
        ]
        day = first
        while day <= through:
            days.append(Day(day=day, **totals(by_day[day]).model_dump()))
            day += timedelta(days=1)
    used = {value.trimp.profile_revision for value in values}
    return Report(
        **summary.model_dump(),
        external=external,
        recordings=values,
        first=first,
        through=through,
        chronological=chronology,
        days=days,
        purposes=purposes,
        profiles=[p for p in versions if p.revision in used],
    )


@router.get("/training/load")
def period_load(
    request: Request,
    response: Response,
    as_of: date,
    timezone: Timezone,
    method: training_summary.Method = "week",
) -> Report:
    _, bounds = reporting_window(as_of, timezone, method, 1)
    first = bounds[0].first
    try:
        with reading(request, response) as (owner, db):
            cat = catalogue(db, owner)
            rows = [
                r
                for r in cat.recordings.values()
                if r.local_date and first <= r.local_date <= as_of
            ]
            return build(db, cat, rows, first=first, through=as_of)
    except duckdb.Error:
        raise HTTPException(503, "training_load_unavailable") from None


@router.get("/activities/{identifier}/load")
def activity_load(
    identifier: UUID,
    request: Request,
    response: Response,
    scope: Literal["recording", "session"] = "recording",
) -> Report:
    try:
        with reading(request, response) as (owner, db):
            cat = catalogue(db, owner)
            r = cat.recordings.get(identifier)
            if r is None:
                raise HTTPException(404, "unknown_activity")
            ids = [r.id]
            if scope == "session" and (session_id := cat.owner_ids.get(r.id)) is not None:
                ids = [m.activity_id for m in cat.states[session_id].members]
            return build(
                db,
                cat,
                [cat.recordings[id] for id in ids],
                chronology=sessions.proves_chronology([cat.facts[id] for id in ids]),
            )
    except duckdb.Error:
        raise HTTPException(503, "activity_load_unavailable") from None


@router.get("/training/load/peak-evidence")
def peak_evidence(
    request: Request,
    response: Response,
    as_of: date,
) -> list[PeakBand]:
    """Compare sustained HR peaks on independent recordings; suggest no physiological maximum."""
    try:
        with reading(request, response) as (owner, db):
            rows = [
                r
                for r in explorer.read_recordings(db, owner)
                if r.local_date is not None and r.local_date <= as_of
            ]
            results = defaultdict(list)
            for batch in batched(rows, 24, strict=False):
                samples, events = streams(db, [r.processing for r in batch])
                for r in batch:
                    assert r.local_date is not None
                    peaks = load.sustained_peaks(
                        samples.get(r.processing, []),
                        events.get(r.processing, []),
                        r.summary.timer_duration_s,
                    )
                    for width, peak in peaks.items():
                        results[width].append(
                            Evidence(
                                activity_id=r.id,
                                selection=r.selection,
                                day=r.local_date,
                                end_at=peak.end_at,
                                mean_bpm=peak.mean_bpm,
                            )
                        )
            return [
                PeakBand(
                    window_s=width,
                    examples=sorted(
                        results[width],
                        key=lambda e: (e.mean_bpm, e.day, e.activity_id),
                        reverse=True,
                    )[:3],
                )
                for width in load.PEAK_WINDOWS
            ]
    except duckdb.Error:
        raise HTTPException(503, "heart_rate_evidence_unavailable") from None
