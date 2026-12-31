"""Workout matching and calendar observations with local review history."""

from dataclasses import replace
from datetime import date
from statistics import median
from typing import Annotated, Literal
from uuid import UUID

import duckdb
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from metron.analytics import workout_comparison as comparison
from metron.api.explorer import reading
from metron.api.intensity import Timezone
from metron.api.intensity import report as intensity_report
from metron.api.sessions import Catalogue, catalogue
from metron.api.training_summary import read_summary, reporting_window
from metron.domain import sessions
from metron.domain import training_insights as insight
from metron.domain import training_summary as training
from metron.persistence import annotations, zones
from metron.persistence.errors import StorageError
from metron.persistence.schema import Connection

router = APIRouter()
REVIEW = "metron.metron.training_insight_review"
Choice = Literal["context", "cutback", "interruption", "dismissed", "excluded", "included"]


class Review(BaseModel):
    choice: Choice
    note: Annotated[str | None, Field(max_length=500)] = None


class Reviewed(Review):
    revision: int


class SessionView(BaseModel):
    id: UUID
    day: date | None
    title: str
    prescription: insight.Prescription
    execution: comparison.Execution


class Match(BaseModel):
    workout: SessionView
    differences: tuple[str, ...]
    review_key: str
    review: Reviewed | None
    pace_delta: float | None
    matched_reps: int | None


class WorkoutReport(BaseModel):
    version: str = "workout-comparison-v2"
    anchor: SessionView | None = None
    close: list[Match] = []
    qualified: list[Match] = []
    excluded: list[Match] = []
    pace_trend: insight.Shift | None = None
    work_trend: insight.Shift | None = None
    rpe_trend: insight.Shift | None = None


def reviews(db: Connection, keys: list[str]) -> dict[str, Reviewed]:
    return {
        key: Reviewed(revision=revision, choice=choice, note=note)
        for key, revision, choice, note in db.execute(
            f"""SELECT review_key,revision,choice,note FROM {REVIEW}
            WHERE review_key=ANY(?)
            QUALIFY row_number() OVER(PARTITION BY review_key ORDER BY revision DESC)=1""",
            [keys],
        ).fetchall()
    }


def view(workout: comparison.Workout, execution: comparison.Execution) -> SessionView:
    return SessionView(
        id=workout.anchor,
        day=workout.row.local_date,
        title=workout.row.title,
        prescription=workout.prescription,
        execution=execution,
    )


@router.get("/activities/{identifier}/similar-workouts")
def similar(
    identifier: UUID,
    request: Request,
    response: Response,
    weeks: Annotated[int, Query(ge=1, le=52)] = 12,
) -> WorkoutReport:
    try:
        with reading(request, response) as (owner, db):
            cat = catalogue(db, owner)
            if identifier not in cat.facts:
                raise HTTPException(404, "unknown_activity")
            return workout_report(db, cat, identifier, weeks)
    except duckdb.Error:
        raise HTTPException(503, "training_insights_unavailable") from None


def workout_report(
    db: Connection,
    cat: Catalogue,
    identifier: UUID,
    weeks: int,
    prepared: dict[UUID, comparison.Workout | None] | None = None,
) -> WorkoutReport:
    profiles = prepared if prepared is not None else {}

    def profile(uid: UUID) -> comparison.Workout | None:
        if uid not in profiles:
            profiles[uid] = comparison.prepare(db, cat, uid)
        return profiles[uid]

    anchor = cat.owner_ids.get(identifier, identifier)
    current = profile(anchor)
    if current is None:
        return WorkoutReport()
    matches = []
    for uid in comparison.earlier(cat, anchor, weeks):
        candidate = profile(uid)
        match = (
            insight.similarity(current.prescription, candidate.prescription) if candidate else None
        )
        if candidate and match:
            easy = {"Easy", "Recovery"}
            a, b = current.row.purpose.effective, candidate.row.purpose.effective
            if a and b and a != b and not {a, b} <= easy:
                match = replace(
                    match, differences=(*match.differences, "different_intended_purpose")
                )
            matches.append((candidate, match))
    matches.sort(
        key=lambda pair: (
            not pair[1].close,
            pair[0].prescription.environment != current.prescription.environment,
            pair[1].distance,
            -pair[0].row.summary.start_at_utc.timestamp(),
        )
    )
    keys = [f"pair:{anchor}:{candidate.anchor}" for candidate, _ in matches]
    local = reviews(db, keys)
    # Bound stream reads independently of archive size and keep the strongest results.
    selected = []
    buckets = {"close": 0, "qualified": 0, "excluded": 0}
    for key, (candidate, match) in zip(keys, matches, strict=True):
        review = local.get(key)
        kind = (
            "excluded"
            if review and review.choice == "excluded"
            else "close"
            if match.close
            else "qualified"
        )
        if buckets[kind] < 8:
            selected.append((key, candidate, match, kind))
            buckets[kind] += 1
    measured = comparison.executions(db, cat, [current, *(item[1] for item in selected)])
    focus, focus_parts = measured[anchor]
    groups: dict[str, list[Match]] = {kind: [] for kind in buckets}
    for key, candidate, match, kind in selected:
        actual, actual_parts = measured[candidate.anchor]
        delta = (
            focus.pace_s_km - actual.pace_s_km
            if kind == "close" and focus.pace_s_km is not None and actual.pace_s_km is not None
            else None
        )
        matched_reps = None
        variants = {"different_repeat_count", "different_total_work"}
        if (
            kind == "qualified"
            and current.prescription.shape == "repeats"
            and (
                "different_repeat_count" in match.differences and set(match.differences) <= variants
            )
        ):
            count = min(len(focus_parts), len(actual_parts))
            left = sessions.combine(focus_parts[:count])
            right = sessions.combine(actual_parts[:count])
            if (
                left.pace_complete
                and right.pace_complete
                and (left.pace_s_km is not None and right.pace_s_km is not None)
            ):
                matched_reps = count
                delta = left.pace_s_km - right.pace_s_km
        groups[kind].append(
            Match(
                workout=view(candidate, actual),
                differences=match.differences,
                review_key=key,
                review=local.get(key),
                pace_delta=delta,
                matched_reps=matched_reps,
            )
        )
    chronological = [
        measured[candidate.anchor][0]
        for _, candidate, _, kind in sorted(
            selected, key=lambda item: item[1].row.summary.start_at_utc
        )
        if kind == "close"
    ] + [focus]
    return WorkoutReport(
        anchor=view(current, focus),
        close=groups["close"],
        qualified=groups["qualified"],
        excluded=groups["excluded"],
        pace_trend=insight.shift([item.pace_s_km for item in chronological]),
        work_trend=insight.shift([item.work_s for item in chronological]),
        rpe_trend=insight.shift([item.rpe for item in chronological]),
    )


class HardSession(BaseModel):
    id: UUID
    day: date
    title: str
    evidence: str
    candidate: bool
    gap_hours: float | None = None
    previous: UUID | None = None


class Flag(BaseModel):
    kind: Literal["lower_volume", "running_break"]
    first: date
    last: date
    review_key: str
    review: Reviewed | None = None
    distance_m: float | None = None
    typical_m: float | None = None


class Exposure(BaseModel):
    revision: int
    above_lt2_s: float | None
    covered_s: float
    active_s: float | None


class Window(BaseModel):
    first: date
    last: date
    distance_m: float
    timer_s: float
    running_days: int
    hard_sessions: int
    pace: Exposure | None = None
    hr: Exposure | None = None


class WeeklyComparison(BaseModel):
    recent: Window
    baseline: Window


class WorkoutObservation(BaseModel):
    anchor: SessionView
    prior: Match
    pace_trend: insight.Shift | None


def recent_workout(db: Connection, cat: Catalogue, as_of: date) -> WorkoutObservation | None:
    profiles: dict[UUID, comparison.Workout | None] = {}
    candidates = [
        (uid, row)
        for uid, row in cat.recordings.items()
        if row.local_date
        and as_of - 27 * training.DAY <= row.local_date <= as_of
        and cat.owner_ids.get(uid, uid) == uid
        and row.purpose.effective in {"Intervals", "Tempo", "Steady", "Easy", "Recovery"}
    ]
    for uid, _ in sorted(candidates, key=lambda pair: pair[1].summary.start_at_utc, reverse=True)[
        :8
    ]:
        compared = workout_report(db, cat, uid, 12, profiles)
        prior = next((match for match in compared.close if match.pace_delta is not None), None)
        if compared.anchor and prior:
            return WorkoutObservation(
                anchor=compared.anchor, prior=prior, pace_trend=compared.pace_trend
            )
    return None


class Consistency(BaseModel):
    version: str = insight.VERSION
    weeks: list[insight.Week]
    comparison: WeeklyComparison | None
    workout: WorkoutObservation | None
    hard_sessions: list[HardSession]
    flags: list[Flag]


def hard_sessions(db: Connection, cat: Catalogue, first: date, last: date) -> list[HardSession]:
    result = []
    previous_end = previous_id = None
    for uid, row in sorted(cat.recordings.items(), key=lambda item: item[1].summary.start_at_utc):
        if (
            cat.owner_ids.get(uid, uid) != uid
            or not row.local_date
            or not first <= row.local_date <= last
        ):
            continue
        state = cat.states.get(uid)
        members = (
            [cat.recordings[m.activity_id] for m in state.members]
            if state and state.members
            else [row]
        )
        # For split treadmill workouts only the main recording supplies the effort.
        treadmill = [r for r in members if r.summary.subtype == "treadmill"]
        if len(treadmill) > 1:
            continue
        work = treadmill[0] if treadmill else row
        purpose = work.purpose.effective
        if purpose in {"Warm-up", "Cool-down"}:
            continue
        effort = sessions.effort(
            annotations.current(db, work.id).rpe, work.summary.workout_rpe_raw, None
        )
        shape = work.analysis.structure if work.analysis else None
        race = purpose in {"Race", "Time trial"}
        hard = effort.effective is not None and effort.effective >= 7
        structured = purpose in {"Intervals", "Tempo"} and shape and shape.main_s >= 600
        if not (race or hard or structured):
            continue
        candidate = not (race or structured and hard)
        facts = sorted((cat.facts[r.id] for r in members), key=lambda f: f.start)
        end = facts[-1].end if sessions.proves_chronology(facts) else None
        gap = (
            (facts[0].start - previous_end).total_seconds() / 3600 if previous_end and end else None
        )
        result.append(
            HardSession(
                id=uid,
                day=row.local_date,
                title=work.title,
                evidence="race_or_test"
                if race
                else "work_and_effort"
                if structured and hard
                else "reported_effort"
                if hard
                else "work_structure",
                candidate=candidate,
                gap_hours=gap if gap is not None and gap >= 0 else None,
                previous=previous_id if gap is not None and gap >= 0 else None,
            )
        )
        if not candidate:
            previous_end, previous_id = end, uid
    return result


def window(db, cat, weeks, hard, references, basis, timezone) -> Window:
    first, last = weeks[0].first, weeks[-1].through
    observed = Window(
        first=first,
        last=last,
        distance_m=sum(w.distance_m or 0 for w in weeks),
        timer_s=sum(w.timer_s or 0 for w in weeks),
        running_days=sum(w.running_days for w in weeks),
        hard_sessions=sum(first <= item.day <= last and not item.candidate for item in hard),
    )
    if references:
        report = intensity_report(
            db,
            [
                row
                for row in cat.recordings.values()
                if row.local_date and first <= row.local_date <= last
            ],
            basis,
            timezone,
        )
        for track, version in references.items():
            axis = getattr(report, track)
            covered = axis.classified_seconds
            above = axis.domains_seconds[2] if axis.domains_seconds and covered else None
            setattr(
                observed,
                track,
                Exposure(
                    revision=version.revision,
                    above_lt2_s=above,
                    covered_s=covered,
                    active_s=report.active_seconds,
                ),
            )
    return observed


@router.get("/training/consistency")
def consistency(
    request: Request, response: Response, as_of: date, timezone: Timezone
) -> Consistency:
    today, spans = reporting_window(as_of, timezone, "week", 9)
    first = spans[-1].first
    days = [
        training.Bounds(first + offset * training.DAY, first + (offset + 1) * training.DAY)
        for offset in range((as_of - first).days, -1, -1)
    ]
    try:
        with reading(request, response) as (owner, db):
            cat = catalogue(db, owner)
            daily = list(
                reversed(
                    read_summary(
                        owner,
                        db,
                        days,
                        as_of,
                        timezone,
                        "week",
                        today,
                        recordings=cat.recordings.values(),
                    ).periods
                )
            )
            weeks = [
                insight.week([day for day in daily if span.first <= day.first < span.end])
                for span in reversed(spans)
            ]
            flags = [
                Flag(
                    kind="running_break", first=start, last=last, review_key=f"break:{start}:{last}"
                )
                for start, last in insight.rest_breaks(daily)
            ]
            for index, week in enumerate(weeks):
                prior = weeks[max(0, index - 4) : index]
                baseline = [w.distance_m for w in prior if w.complete and w.distance_m is not None]
                if len(baseline) >= 3 and week.complete and week.distance_m is not None:
                    typical = median(baseline)
                    if typical and week.distance_m <= 0.75 * typical:
                        flags.append(
                            Flag(
                                kind="lower_volume",
                                first=week.first,
                                last=week.through,
                                review_key=f"volume:{week.first}",
                                distance_m=week.distance_m,
                                typical_m=typical,
                            )
                        )
            local = reviews(db, [flag.review_key for flag in flags])
            closed = [w for w in weeks if w.days == 7 and w.through < today][-8:]
            hard = hard_sessions(db, cat, first, as_of)
            compared = None
            if len(closed) == 8 and all(w.complete for w in closed):
                basis = closed[-1].through
                versions = zones.history(db)
                references = {
                    track: version
                    for track in ("pace", "hr")
                    if (version := zones.effective(versions, track, basis))
                }
                compared = WeeklyComparison(
                    baseline=window(db, cat, closed[:4], hard, references, basis, timezone),
                    recent=window(db, cat, closed[4:], hard, references, basis, timezone),
                )
            return Consistency(
                weeks=weeks,
                comparison=compared,
                workout=recent_workout(db, cat, as_of),
                hard_sessions=hard,
                flags=[
                    flag.model_copy(update={"review": local.get(flag.review_key)}) for flag in flags
                ],
            )
    except duckdb.Error:
        raise HTTPException(503, "training_insights_unavailable") from None


@router.put("/training/insight-review/{key}")
def save_review(key: str, body: Review, request: Request, response: Response) -> Reviewed:
    prefix, *parts = key.split(":")
    valid_dates = False
    if prefix in {"volume", "break"}:
        try:
            dates = [date.fromisoformat(value) for value in parts]
            valid_dates = len(dates) == (1 if prefix == "volume" else 2) and dates == sorted(dates)
        except ValueError:
            pass
    try:
        ids = [UUID(value) for value in parts] if prefix == "pair" else []
    except ValueError:
        ids = []
    if not (
        len(ids) == 2
        and ids[0] != ids[1]
        and body.choice in {"excluded", "included"}
        or valid_dates
        and body.choice in {"context", "cutback", "interruption", "dismissed"}
    ):
        raise HTTPException(422, "invalid_insight_review")
    owner = request.app.state.database
    response.headers["Cache-Control"] = "no-store"
    try:
        with owner.write() as db:
            if (
                ids
                and db.execute(
                    "SELECT count(*) FROM metron.metron.activity WHERE activity_id=ANY(?)", [ids]
                ).fetchall()[0][0]
                != 2
            ):
                raise HTTPException(404, "unknown_activity")
            previous = reviews(db, [key]).get(key)
            if previous and (previous.choice, previous.note) == (body.choice, body.note):
                return previous
            revision = previous.revision + 1 if previous else 1
            db.execute(
                f"INSERT INTO {REVIEW} VALUES (?,?,?,?,now())",
                [key, revision, body.choice, body.note],
            )
            return Reviewed(revision=revision, **body.model_dump())
    except StorageError, duckdb.Error:
        raise HTTPException(503, "training_insights_unavailable") from None
