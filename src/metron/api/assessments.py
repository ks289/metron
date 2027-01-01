"""Local assessment records, version history and qualified observation comparisons."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from metron.api.performance import access
from metron.domain import assessments as model
from metron.persistence import assessments

router = APIRouter(prefix="/assessments")
LIMIT = 20


class Edit(model.Fields):
    expected_revision: Annotated[int, Field(strict=True, ge=0)]


class Templates(BaseModel):
    version: str
    templates: tuple[model.Template, ...]
    metrics: tuple[model.Metric, ...]


class Page(BaseModel):
    items: list[model.Assessment]
    next_offset: int | None


class History(BaseModel):
    items: list[model.Assessment]
    next_before: int | None


class Compare(BaseModel):
    first: model.Link
    second: model.Link


@router.get("/templates")
def templates() -> Templates:
    return Templates(version=model.VERSION, templates=model.TEMPLATES, metrics=model.METRICS)


@router.get("")
def list_records(
    request: Request,
    response: Response,
    family: model.Family | None = None,
    scope: Literal["all", "linked", "standalone"] = "all",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page:
    with access(request, response) as db:
        rows = assessments.page(db, family, scope, offset, LIMIT + 1)
    return Page(items=rows[:LIMIT], next_offset=offset + LIMIT if len(rows) > LIMIT else None)


@router.post("/comparison")
def comparison(inputs: Compare, request: Request, response: Response) -> model.Comparison:
    with access(request, response) as db:
        first = assessments.read(db, inputs.first.id, revision=inputs.first.revision)
        second = assessments.read(db, inputs.second.id, revision=inputs.second.revision)
        if first is None or second is None:
            raise HTTPException(404, "unknown_assessment_revision")
        return model.compare(first, second)


@router.get("/{identifier}/history")
def history(
    identifier: UUID,
    request: Request,
    response: Response,
    before: Annotated[int | None, Query(ge=1)] = None,
) -> History:
    with access(request, response) as db:
        rows = assessments.history(db, identifier, before, LIMIT + 1)
        if not rows and before is None:
            raise HTTPException(404, "unknown_assessment")
        return History(
            items=rows[:LIMIT], next_before=rows[LIMIT - 1].revision if len(rows) > LIMIT else None
        )


@router.put("/{identifier}")
def save(identifier: UUID, edit: Edit, request: Request, response: Response) -> model.Assessment:
    try:
        with access(request, response, write=True) as db:
            entry = model.Fields(**edit.model_dump(exclude={"expected_revision"}))
            return assessments.save(
                db, request.app.state.database, identifier, edit.expected_revision, entry
            )
    except assessments.Conflict as error:
        raise HTTPException(409, str(error)) from None
    except assessments.InvalidEvidence as error:
        raise HTTPException(422, str(error)) from None
