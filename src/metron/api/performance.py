"""Local result capture, history and read-only reference comparison."""

from contextlib import contextmanager
from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

import duckdb
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field

from metron.analytics import preparation, workout_comparison
from metron.api.sessions import catalogue
from metron.api.workout_refresh import schedule
from metron.performance import ladder, reference, shape
from metron.performance import preparation as preparation_model
from metron.persistence import explorer, performance
from metron.persistence.errors import Reason, StorageError

router = APIRouter(prefix="/performance")


class Edit(performance.Fields):
    expected_revision: Annotated[int, Field(strict=True, ge=0)]


class History(BaseModel):
    items: list[performance.Result]
    next_before: int | None


class ResultList(BaseModel):
    items: list[performance.Result]
    truncated: bool


class Target(BaseModel):
    distance_mm: performance.Distance
    finish_ms: performance.Finish


class Inputs(BaseModel):
    anchor_id: UUID | None = None
    actual_ids: Annotated[list[UUID], Field(max_length=len(reference.LADDER))]
    target: Target | None = None


class View(BaseModel):
    version: str
    exponent: float
    anchor: performance.Result | None
    actuals: list[performance.Result]
    target: Target | None
    rows: list[reference.Comparison]


@contextmanager
def access(request, response, *, write=False):
    response.headers["Cache-Control"] = "no-store"
    owner = request.app.state.database
    try:
        with owner.write() if write else owner.read() as db:
            yield db
    except StorageError as error:
        if error.reason == Reason.MIGRATE:
            raise HTTPException(503, Reason.MIGRATE.value) from None
        raise HTTPException(503, "performance_storage_unavailable") from None
    except duckdb.Error:
        raise HTTPException(503, "performance_storage_unavailable") from None


def selected(db, identifier):
    result = performance.read(db, identifier, limit=1)
    if not result:
        raise HTTPException(404, "unknown_result")
    return result[0]


@router.get("/results")
def results(request: Request, response: Response) -> ResultList:
    with access(request, response) as db:
        rows = performance.read(db, limit=201)
        return ResultList(items=rows[:200], truncated=len(rows) > 200)


@router.put("/results/{identifier}", response_model=performance.Result)
def save(
    identifier: UUID, edit: Edit, request: Request, response: Response, tasks: BackgroundTasks
):
    try:
        with access(request, response, write=True) as db:
            fields = performance.Fields(**edit.model_dump(exclude={"expected_revision"}))
            result = performance.save(db, identifier, edit.expected_revision, fields)
            if not result:
                raise HTTPException(404, "unknown_result")
            schedule(tasks, request, db)
            return result
    except performance.InvalidLink:
        raise HTTPException(422, "unknown_activity") from None
    except performance.Conflict as exc:
        return JSONResponse(
            {"detail": "result_conflict", "current": exc.current.model_dump(mode="json")},
            409,
            headers={"Cache-Control": "no-store"},
        )


@router.get("/results/{identifier}/history")
def history(
    identifier: UUID,
    request: Request,
    response: Response,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> History:
    with access(request, response) as db:
        selected(db, identifier)
        rows = performance.read(db, identifier, before=before, limit=limit + 1)
        return History(
            items=rows[:limit], next_before=rows[limit - 1].revision if len(rows) > limit else None
        )


@router.post("/comparison")
def comparison(inputs: Inputs, request: Request, response: Response) -> View:
    with access(request, response) as db:
        anchor = selected(db, inputs.anchor_id) if inputs.anchor_id else None
        actuals = [selected(db, item) for item in inputs.actual_ids]
        if (anchor and anchor.timing == "unknown") or any(a.timing == "unknown" for a in actuals):
            raise HTTPException(422, "unknown_timing")
        by_distance = {row.distance_mm / 1000: row.mark() for row in actuals}
        if len(by_distance) != len(actuals) or set(by_distance) - set(reference.LADDER):
            raise HTTPException(422, "invalid_actual_ladder")
        target = inputs.target
        if target and target.distance_mm / 1000 not in reference.LADDER:
            raise HTTPException(422, "invalid_target_distance")
        mark = (
            reference.Mark(target.distance_mm / 1000, target.finish_ms / 1000) if target else None
        )
        return View(
            version=reference.VERSION,
            exponent=reference.EXPONENT,
            anchor=anchor,
            actuals=actuals,
            target=target,
            rows=reference.compare(anchor.mark() if anchor else None, mark, by_distance),
        )


@router.get("/ladder")
def speed_ladder(
    request: Request,
    response: Response,
    through: date,
    months: Annotated[int, Query(ge=1, le=120)] = 12,
    trials: bool = False,
    known_at: AwareDatetime | None = None,
) -> ladder.Ladder:
    with access(request, response) as db:
        return ladder.build(performance.through(db, through, known_at), through, months, trials)


@router.get("/discovery")
def discovery(request: Request, response: Response) -> list[ladder.Candidate]:
    with access(request, response) as db:
        return ladder.discover(
            explorer.read_recordings(db, request.app.state.database),
            performance.through(db, date.max),
            performance.hidden(db),
        )


@router.put("/discovery/{activity}")
def dismiss(activity: UUID, dismissed: bool, request: Request, response: Response) -> bool:
    with access(request, response, write=True) as db:
        if not performance.dismiss(db, activity, dismissed):
            raise HTTPException(404, "unknown_activity")
        return dismissed


@router.get("/shape")
def current_shape(
    through: date,
    request: Request,
    response: Response,
    trials: bool = False,
    goal_m: float | None = None,
    goal_ms: Annotated[int | None, Query(gt=0, le=604800000)] = None,
) -> shape.Shape:
    if (goal_m is None) != (goal_ms is None) or (
        goal_m is not None and goal_m not in reference.LADDER
    ):
        raise HTTPException(422, "invalid_goal")
    target = reference.Mark(goal_m, goal_ms / 1000) if goal_ms and goal_m else None
    with access(request, response) as db:
        results = performance.through(db, through)
        cat = catalogue(db, request.app.state.database)
        blocked = {
            cat.owner_ids.get(r.activity_id, r.activity_id) for r in results if r.activity_id
        }
        blocked.update(
            cat.owner_ids.get(r.id, r.id)
            for r in cat.recordings.values()
            if r.purpose.effective in {"Race", "Time trial"}
        )
        workouts = []
        for uid, r in cat.recordings.items():
            if (
                uid in blocked
                or cat.owner_ids.get(uid, uid) != uid
                or not r.local_date
                or r.local_date > through
            ):
                continue
            item = workout_comparison.prepare(db, cat, uid)
            if item and item.lap_work and item.row.local_date and item.row.local_date <= through:
                workouts.append(item)
        executions = workout_comparison.executions(db, cat, workouts)
        efforts = []
        for item in workouts:
            e, _ = executions[item.anchor]
            row = item.row
            environment = workout_comparison.environment(row)
            if environment == "unknown":
                environment = row.listing_environment
            if (
                environment not in ("street", "outdoor", "treadmill")
                or not e.rpe
                or e.rpe < 5
                or not e.pace_s_km
                or not row.local_date
            ):
                continue
            efforts.append(
                shape.Effort(
                    id=row.id,
                    session=item.anchor,
                    day=row.local_date,
                    environment=environment,
                    seconds=tuple(t for _, t, _ in item.lap_work),
                    recovery=item.prescription.recovery,
                    pace=e.pace_s_km,
                    hr=e.hr,
                    rpe=e.rpe,
                    corrected=e.corrected,
                )
            )
        selected = [r for r in results if (r.kind == "trial" or r.timing == "self_timed") == trials]
        return shape.build(through, selected, efforts, performance.exclusions(db), target)


@router.get("/preparation")
def training_by_pace(
    request: Request,
    response: Response,
    through: date,
    distance: float = 42195,
    race_id: UUID | None = None,
    goal_m: float | None = None,
    goal_ms: Annotated[int | None, Query(gt=0, le=604800000)] = None,
    equivalents: bool = False,
) -> preparation_model.Report:
    if through.toordinal() <= 2 * preparation_model.BUILD.days:
        raise HTTPException(422, "invalid_preparation_date")
    if distance not in reference.LADDER or (
        (goal_m is None) != (goal_ms is None)
        or goal_m is not None
        and goal_m not in reference.LADDER
    ):
        raise HTTPException(422, "invalid_preparation_distance_or_goal")
    goal = reference.Mark(goal_m, goal_ms / 1000) if goal_ms and goal_m else None
    with access(request, response) as db:
        results = performance.through(db, through)
        races = [
            r
            for r in results
            if r.kind == "race" and r.distance_mm / 1000 == preparation_model.MARATHON
        ]
        race = next((r for r in races if r.result_id == race_id), None)
        if race_id and race is None:
            raise HTTPException(404, "unknown_marathon")
        if race and race.event_day.toordinal() <= 2 * preparation_model.BUILD.days:
            raise HTTPException(422, "invalid_preparation_date")
        first = (
            race.event_day - preparation_model.BUILD
            if race
            else through - (preparation_model.BUILD - timedelta(days=1))
        )
        key = (preparation.revision_key(db, through), race_id, goal, equivalents)
        cached = getattr(request.app.state, "preparation_cache", None)
        if cached is not None and cached[0] == key:
            report = cached[1]
        else:
            report = preparation.report(
                db,
                catalogue(db, request.app.state.database),
                first,
                results,
                races,
                race,
                goal,
                equivalents,
            )
            request.app.state.preparation_cache = (key, report)
        return report.model_copy(
            update={
                "distance": next(row for row in report.rows if row.distance_m == distance),
                "rows": [row.model_copy(update={"sessions": []}) for row in report.rows],
            }
        )
