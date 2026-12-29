"""Local activity annotation routes and optimistic revision checks."""

from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

import duckdb
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from metron.api.workout_refresh import schedule
from metron.persistence import annotations
from metron.persistence.errors import StorageError

router = APIRouter(prefix="/activities/{identifier}/annotation")


class Edit(annotations.Fields):
    expected_revision: Annotated[int, Field(strict=True, ge=0)]


class History(BaseModel):
    items: list[annotations.Revision]
    next_before: int | None


class ConflictResponse(BaseModel):
    detail: str
    current: annotations.Revision


@contextmanager
def access(request: Request, response: Response, identifier: UUID, *, write: bool = False):
    response.headers["Cache-Control"] = "no-store"
    owner = request.app.state.database
    try:
        with owner.write() if write else owner.read() as db:
            if not db.execute(
                "SELECT 1 FROM metron.metron.activity WHERE activity_id=?", [identifier]
            ).fetchone():
                raise HTTPException(404, "unknown_activity")
            yield db
    except StorageError, duckdb.Error:
        raise HTTPException(503, "annotation_storage_unavailable") from None


@router.get("")
def current(identifier: UUID, request: Request, response: Response) -> annotations.Revision:
    with access(request, response, identifier) as db:
        return annotations.current(db, identifier)


@router.put("", response_model=annotations.Revision, responses={409: {"model": ConflictResponse}})
def update(
    identifier: UUID, edit: Edit, request: Request, response: Response, tasks: BackgroundTasks
):
    try:
        with access(request, response, identifier, write=True) as db:
            fields = annotations.Fields(note=edit.note, purpose=edit.purpose, rpe=edit.rpe)
            previous = annotations.current(db, identifier)
            result = annotations.save(db, identifier, edit.expected_revision, fields)
            if previous.rpe != result.rpe or previous.purpose != result.purpose:
                schedule(tasks, request, db)
            return result
    except annotations.UnknownPurpose:
        raise HTTPException(422, "unknown_purpose") from None
    except annotations.Conflict as conflict:
        body = ConflictResponse(detail="annotation_conflict", current=conflict.current)
        return JSONResponse(
            body.model_dump(mode="json"), 409, headers={"Cache-Control": "no-store"}
        )


@router.get("/history")
def history(
    identifier: UUID,
    request: Request,
    response: Response,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> History:
    with access(request, response, identifier) as db:
        rows = annotations.history(db, identifier, before, limit + 1)
        items = rows[:limit]
        return History(items=items, next_before=items[-1].revision if len(rows) > limit else None)
