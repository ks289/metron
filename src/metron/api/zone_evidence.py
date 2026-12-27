"""Read-only starting-zone evidence and explicit, revision-aware race linkage."""

from collections import Counter
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

import duckdb
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from metron.api.explorer import reading
from metron.api.intensity import Timezone, settings, streams
from metron.api.training_summary import reporting_window
from metron.domain import zone_evidence as evidence
from metron.persistence import explorer, performance

router = APIRouter(prefix="/training/zones")


class Recording(BaseModel):
    id: UUID
    selection: int
    processing_id: UUID
    day: date | None
    title: str
    indoor: bool | None
    distance_m: float | None
    elapsed_s: float | None
    timer_s: float | None
    avg_hr_bpm: float | None


def recording_view(row: explorer.Recording) -> Recording:
    return Recording(
        id=row.id,
        selection=row.selection,
        processing_id=row.processing,
        day=row.local_date,
        title=row.title,
        indoor=row.summary.indoor,
        distance_m=row.summary.distance_m,
        elapsed_s=row.summary.elapsed_duration_s,
        timer_s=row.summary.timer_duration_s,
        avg_hr_bpm=row.summary.avg_hr_bpm,
    )


def matches(race: performance.Result, row: explorer.Recording) -> bool:
    return evidence.plausible_match(
        race.event_day,
        race.distance_mm / 1000,
        race.finish_ms / 1000,
        row.local_date,
        row.summary.distance_m,
        row.summary.elapsed_duration_s,
        row.summary.timer_duration_s,
    )


class RaceEvidence(BaseModel):
    id: UUID
    revision: int
    name: str
    day: date
    distance_m: float
    finish_s: float
    pace_s_km: float
    timing: performance.Timing
    linked: Recording | None
    candidates: list[Recording]


class Observation(BaseModel):
    recording: Recording
    purpose: str | None
    window: evidence.Window


class Boundary(BaseModel):
    threshold: Literal["LT1", "LT2"]
    axis: Literal["pace", "hr"]
    reason: Literal["no_verified_staged_assessment", "no_verified_sustained_effort_protocol"]
    range: None = None


class Report(BaseModel):
    method: str = evidence.VERSION
    first: date
    as_of: date
    examined: int
    qualifying: int
    excluded: dict[str, int]
    races: list[RaceEvidence]
    observations: list[Observation]
    boundaries: list[Boundary]


@router.get("/suggestions")
def suggestions(
    as_of: date,
    timezone: Timezone,
    request: Request,
    response: Response,
) -> Report:
    reporting_window(as_of, timezone, "week", 1)
    first = date.fromordinal(max(1, as_of.toordinal() - evidence.LOOKBACK_DAYS + 1))
    try:
        with reading(request, response) as (owner, db):
            rows = list(explorer.read_recordings(db, owner))
            by_id = {row.id: row for row in rows}
            races = []
            for race in performance.read(db, limit=24):
                if race.event_day > as_of or race.kind != "race":
                    continue
                linked = by_id.get(race.activity_id) if race.activity_id else None
                races.append(
                    RaceEvidence(
                        id=race.result_id,
                        revision=race.revision,
                        name=race.event_name,
                        day=race.event_day,
                        distance_m=race.distance_mm / 1000,
                        finish_s=race.finish_ms / 1000,
                        pace_s_km=race.mark().pace,
                        timing=race.timing,
                        linked=recording_view(linked) if linked else None,
                        candidates=[]
                        if race.activity_id
                        else [recording_view(row) for row in rows if matches(race, row)],
                    )
                )
            recent = [row for row in rows if row.local_date and first <= row.local_date <= as_of]
            rejected = Counter()
            eligible = []
            for row in recent:
                if (row.summary.timer_duration_s or 0) < evidence.WINDOW_S:
                    rejected["short_or_unknown_timer_summary"] += 1
                else:
                    eligible.append(row)
            samples, events = streams(db, [row.processing for row in eligible])
            groups = Counter()
            examples = []
            for row in eligible:
                best, reason = evidence.observations(
                    samples.get(row.processing, []),
                    events.get(row.processing, []),
                    row.summary.timer_duration_s,
                )
                if best:
                    groups[row.summary.indoor] += 1
                    if groups[row.summary.indoor] <= 4:
                        examples.append(
                            Observation(
                                recording=recording_view(row),
                                purpose=row.purpose.effective,
                                window=best,
                            )
                        )
                elif reason:
                    rejected[reason] += 1
            boundaries = [
                Boundary(threshold="LT1", axis=axis, reason="no_verified_staged_assessment")
                for axis in ("pace", "hr")
            ] + [
                Boundary(threshold="LT2", axis=axis, reason="no_verified_sustained_effort_protocol")
                for axis in ("pace", "hr")
            ]
            return Report(
                first=first,
                as_of=as_of,
                examined=len(recent),
                qualifying=sum(groups.values()),
                excluded=dict(rejected),
                races=races,
                observations=examples,
                boundaries=boundaries,
            )
    except duckdb.Error:
        raise HTTPException(503, "zone_evidence_unavailable") from None


class Link(BaseModel):
    activity_id: UUID
    selection: Annotated[int, Field(ge=1, strict=True)]
    expected_revision: Annotated[int, Field(ge=1, strict=True)]


@router.post("/suggestions/{identifier}/confirm-recording")
def confirm(
    identifier: UUID, link: Link, request: Request, response: Response
) -> performance.Result:
    owner = request.app.state.database
    with settings(request, response, write=True) as db:
        race = next(iter(performance.read(db, identifier, limit=1)), None)
        if race is None or race.kind != "race":
            raise HTTPException(404, "unknown_race")
        if race.activity_id == link.activity_id and race.revision == link.expected_revision + 1:
            return race
        if race.revision != link.expected_revision or race.activity_id is not None:
            raise HTTPException(409, "race_changed")
        recording = next(explorer.read_recordings(db, owner, link.activity_id), None)
        if (
            recording is None
            or recording.selection != link.selection
            or not matches(race, recording)
        ):
            raise HTTPException(409, "candidate_changed")
        fields = performance.Fields(
            **race.model_dump(include=set(performance.Fields.model_fields))
            | {"activity_id": link.activity_id}
        )
        linked = performance.save(db, identifier, race.revision, fields)
        assert linked is not None
        return linked
