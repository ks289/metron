"""Session projections, athlete corrections, and source-backed comparisons."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated
from uuid import UUID

import duckdb
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from metron.api.explorer import Row, reading, row
from metron.api.intensity import streams
from metron.api.workout_refresh import schedule
from metron.domain import sessions as domain
from metron.persistence import annotations, explorer, sessions
from metron.persistence.database import Database
from metron.persistence.errors import StorageError
from metron.persistence.schema import Connection

router = APIRouter()


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: Annotated[int, Field(strict=True, ge=0)]
    members: Annotated[tuple[domain.Member, ...], Field(max_length=domain.MAX_MEMBERS)]


class SessionIndex(BaseModel):
    id: UUID
    revision: int
    recordings: list[Row]
    gaps_s: tuple[float, float] | None
    roles: dict[UUID, domain.Role]
    whole_distance_m: float | None
    whole_timer_s: float | None


class Source(BaseModel):
    recording: Row
    processing_id: UUID
    elapsed_s: float | None
    effort: domain.Effort | None = None


class SliceView(BaseModel):
    activity_id: UUID
    segment: domain.Segment
    stale: bool


class Details(BaseModel):
    session: SessionIndex
    members: tuple[domain.Member, ...]
    sources: list[Source]
    segments: list[SliceView]
    chronological: bool
    whole: domain.Metrics
    main: domain.Metrics
    recovery: domain.Metrics
    rpe_activity_id: UUID | None
    rpe: domain.Effort | None
    measurement_method: str = domain.MEASUREMENT
    grouping_method: str = domain.METHOD


class Context(BaseModel):
    anchor_id: UUID
    revision: int
    session: Details | None
    nearby: list[Source]


class Editor(BaseModel):
    laps: list[domain.Lap]
    start_s: float | None = None
    end_s: float | None = None


class History(BaseModel):
    items: list[sessions.Revision]
    next_before: int | None


@dataclass(frozen=True)
class State:
    revision: int
    members: tuple[domain.Member, ...]
    gaps_s: tuple[float, float] | None = None


@dataclass(frozen=True)
class Catalogue:
    recordings: dict[UUID, explorer.Recording]
    facts: dict[UUID, domain.Recording]
    states: dict[UUID, State]
    owner_ids: dict[UUID, UUID]


def catalogue(db: Connection, owner: Database) -> Catalogue:
    recordings = {r.id: r for r in explorer.read_recordings(db, owner)}
    facts = {
        r.id: domain.Recording(r.id, r.local_date, r.summary, r.base_purpose.effective)
        for r in recordings.values()
    }
    states = {id: State(r.revision, r.members) for id, r in sessions.latest(db).items()}
    claimed = {m.activity_id for s in states.values() for m in s.members}
    for detection in domain.detect(list(facts.values()), claimed, set(states)):
        states[detection.anchor] = State(0, detection.members, detection.gaps_s)
    owner_ids = {m.activity_id: id for id, state in states.items() for m in state.members}
    return Catalogue(recordings, facts, states, owner_ids)


def source(r: explorer.Recording, db: Connection | None = None) -> Source:
    return Source(
        recording=row(r),
        processing_id=r.processing,
        elapsed_s=r.summary.elapsed_duration_s,
        effort=domain.effort(
            annotations.current(db, r.id).rpe,
            r.summary.workout_rpe_raw,
            r.connect_evidence.get("directWorkoutRpe"),
        )
        if db is not None
        else None,
    )


def index(cat: Catalogue, identifier: UUID, state: State) -> SessionIndex:
    recordings = [row(cat.recordings[m.activity_id]) for m in state.members]
    chronological = domain.proves_chronology([cat.facts[r.id] for r in recordings])

    def complete_total(values: list[float | None]) -> float | None:
        return domain.subtotal(values) if chronological and None not in values else None

    return SessionIndex(
        id=identifier,
        revision=state.revision,
        recordings=recordings,
        gaps_s=state.gaps_s,
        roles={member.activity_id: member.role for member in state.members},
        whole_distance_m=complete_total([r.distance_m for r in recordings]),
        whole_timer_s=complete_total([r.timer_duration_s for r in recordings]),
    )


def stale(segment: domain.Segment, r: explorer.Recording) -> bool:
    return segment.selection != r.selection or segment.processing_id != r.processing


def details(db: Connection, cat: Catalogue, identifier: UUID, state: State) -> Details:
    recordings = [cat.recordings[m.activity_id] for m in state.members]
    sources = [source(r, db) for r in recordings]
    samples, events = streams(db, [r.processing for r in recordings])
    whole: list[domain.Slice] = []
    scoped: dict[str, list[tuple[domain.Recording, domain.Slice]]] = {"main": [], "recovery": []}
    segments = []
    for member, r in zip(state.members, recordings, strict=True):
        fact = cat.facts[r.id]
        measurements = domain.Measurements(
            fact, samples.get(r.processing, []), events.get(r.processing, [])
        )
        total = measurements.measure()
        whole.append(total)
        if not member.segments:
            if member.role in domain.MAIN_ROLES:
                scoped["main"].append((fact, total))
            elif member.role == "recovery":
                scoped["recovery"].append((fact, total))
            continue
        laps = (
            {lap.seq: lap for lap in sessions.laps(db, r)}
            if any(s.lap is not None for s in member.segments)
            else {}
        )
        for segment in member.segments:
            expired = stale(segment, r)
            segments.append(SliceView(activity_id=r.id, segment=segment, stale=expired))
            scope = "main" if segment.role in domain.MAIN_ROLES else segment.role
            if scope in scoped:
                part = (
                    domain.Slice()
                    if expired
                    else measurements.measure(
                        segment, laps.get(segment.lap) if segment.lap is not None else None
                    )
                )
                scoped[scope].append((fact, part))
    chronological = domain.proves_chronology([cat.facts[r.id] for r in recordings])
    treadmill_indices = [i for i, r in enumerate(recordings) if cat.facts[r.id].treadmill]
    effort_indices = treadmill_indices or [
        i
        for i, m in enumerate(state.members)
        if m.role in domain.MAIN_ROLES or any(s.role in domain.MAIN_ROLES for s in m.segments)
    ]
    effort_source = sources[effort_indices[0]] if len(effort_indices) == 1 else None

    def metrics(scope: str) -> domain.Metrics:
        parts = scoped[scope]
        scope_recordings = list({r.id: r for r, _ in parts}.values())
        return domain.combine(
            [part for _, part in parts], chronology=domain.proves_chronology(scope_recordings)
        )

    return Details(
        session=index(cat, identifier, state),
        members=state.members,
        sources=sources,
        segments=segments,
        chronological=chronological,
        whole=domain.combine(whole, chronology=chronological),
        main=metrics("main"),
        recovery=metrics("recovery"),
        rpe_activity_id=effort_source.recording.id if effort_source else None,
        rpe=effort_source.effort if effort_source else None,
    )


def context(db: Connection, cat: Catalogue, identifier: UUID, *, activity: bool) -> Context:
    r = cat.recordings.get(identifier)
    if r is None:
        raise HTTPException(404, "unknown_activity")
    anchor = cat.owner_ids.get(identifier, identifier) if activity else identifier
    state = cat.states.get(anchor, State(0, ()))
    nearby = sorted(
        (
            other
            for other in cat.recordings.values()
            if cat.owner_ids.get(other.id, anchor) == anchor
            and abs(other.summary.start_at_utc - r.summary.start_at_utc) <= timedelta(days=1)
        ),
        key=lambda other: other.summary.start_at_utc,
    )
    return Context(
        anchor_id=anchor,
        revision=state.revision,
        session=details(db, cat, anchor, state) if state.members else None,
        nearby=[source(other) for other in nearby],
    )


def validate_members(db: Connection, cat: Catalogue, identifier: UUID, edit: Edit, previous: State):
    ids = [m.activity_id for m in edit.members]
    if len(set(ids)) != len(ids) or any(id not in cat.recordings for id in ids):
        raise HTTPException(422, "invalid_session_members")
    if any(
        cat.owner_ids.get(id) not in (None, identifier) and cat.states[cat.owner_ids[id]].revision
        for id in ids
    ):
        raise HTTPException(409, "recording_already_grouped")
    if ids and identifier not in ids:
        raise HTTPException(422, "session_anchor_required")
    if domain.overlaps([cat.facts[id] for id in ids]):
        raise HTTPException(422, "recording_overlap")
    old = {m.activity_id: m.segments for m in previous.members}
    for member in edit.members:
        r = cat.recordings[member.activity_id]
        laps = (
            {lap.seq: lap for lap in sessions.laps(db, r)}
            if any(s.lap is not None for s in member.segments)
            else {}
        )
        elapsed = r.summary.elapsed_duration_s
        for s in member.segments:
            if stale(s, r):
                if s in old.get(r.id, ()):
                    continue
                raise HTTPException(409, "segment_source_changed")
            if elapsed is not None and s.end_s > elapsed:
                raise HTTPException(422, "segment_outside_recording")
            if s.lap is not None:
                lap = laps.get(s.lap)
                if lap is None or (s.start_s, s.end_s) != (lap.start_s, lap.end_s):
                    raise HTTPException(422, "invalid_lap")
            elif not all(
                sessions.nearest_sample(db, r, offset) == offset for offset in (s.start_s, s.end_s)
            ):
                raise HTTPException(422, "segment_sample_not_found")


@router.get("/activities/{identifier}/session")
def for_activity(identifier: UUID, request: Request, response: Response) -> Context:
    with reading(request, response) as (owner, db):
        return context(db, catalogue(db, owner), identifier, activity=True)


@router.get("/activities/{identifier}/session-editor")
def editor(
    identifier: UUID,
    request: Request,
    response: Response,
    selection: Annotated[int, Query(ge=1)],
    start_s: Annotated[float | None, Query(ge=0, le=864000)] = None,
    end_s: Annotated[float | None, Query(ge=0, le=864000)] = None,
) -> Editor:
    with reading(request, response) as (owner, db):
        r = next(explorer.read_recordings(db, owner, identifier), None)
        if r is None:
            raise HTTPException(404, "unknown_activity")
        if r.selection != selection:
            raise HTTPException(409, "segment_source_changed")
        if start_s is None and end_s is None:
            return Editor(laps=sessions.laps(db, r))
        if start_s is None or end_s is None or start_s >= end_s:
            raise HTTPException(422, "segment_bounds")
        first, last = (sessions.nearest_sample(db, r, offset) for offset in (start_s, end_s))
        if first is None or last is None or first >= last:
            raise HTTPException(422, "segment_sample_not_found")
        return Editor(laps=[], start_s=first, end_s=last)


@router.get("/sessions")
def list_sessions(request: Request, response: Response) -> list[SessionIndex]:
    with reading(request, response) as (owner, db):
        cat = catalogue(db, owner)
        return [
            index(cat, identifier, state)
            for identifier, state in sorted(
                cat.states.items(), key=lambda item: cat.facts[item[0]].start, reverse=True
            )
            if state.members
        ]


@router.get("/sessions/{identifier}")
def get_session(identifier: UUID, request: Request, response: Response) -> Context:
    with reading(request, response) as (owner, db):
        return context(db, catalogue(db, owner), identifier, activity=False)


@router.get("/sessions/{identifier}/history")
def get_history(
    identifier: UUID,
    request: Request,
    response: Response,
    before: Annotated[int | None, Query(ge=1)] = None,
) -> History:
    with reading(request, response) as (_, db):
        result = sessions.history(db, identifier, before, 21)
        return History(
            items=result[:20], next_before=result[19].revision if len(result) > 20 else None
        )


@router.put("/sessions/{identifier}")
def put_session(
    identifier: UUID, edit: Edit, request: Request, response: Response, tasks: BackgroundTasks
) -> Context:
    response.headers["Cache-Control"] = "no-store"
    owner = request.app.state.database
    try:
        with owner.write() as db:
            cat = catalogue(db, owner)
            if identifier not in cat.recordings:
                raise HTTPException(404, "unknown_activity")
            previous = cat.states.get(identifier, State(0, ()))
            if previous.revision != edit.expected_revision:
                raise HTTPException(409, "session_revision_conflict")
            validate_members(db, cat, identifier, edit, previous)
            if previous.revision == 0 or edit.members != previous.members:
                sessions.append(db, identifier, previous.revision + 1, edit.members)
                schedule(tasks, request, db)
                cat = catalogue(db, owner)
            return context(db, cat, identifier, activity=False)
    except StorageError as error:
        raise HTTPException(503, str(error)) from None
    except duckdb.Error:
        raise HTTPException(503, "session_storage_unavailable") from None
