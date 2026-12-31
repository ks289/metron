"""Explicit work-pace edits on a single selected treadmill recording."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response

from metron.api.performance import access
from metron.persistence import explorer, indoor

router = APIRouter(prefix="/activities/{identifier}/indoor-pace")


def recording(db, request, identifier):
    row = next(explorer.read_recordings(db, request.app.state.database, identifier), None)
    if not row or not indoor.is_treadmill(row):
        raise HTTPException(404, "unknown_treadmill")
    return row


@router.get("")
def read(identifier: UUID, request: Request, response: Response) -> indoor.View:
    with access(request, response) as db:
        return indoor.view(db, recording(db, request, identifier))


@router.put("")
def save(identifier: UUID, edit: indoor.Edit, request: Request, response: Response) -> indoor.View:
    with access(request, response, write=True) as db:
        row = recording(db, request, identifier)
        previous = indoor.view(db, row)
        if not indoor.matches(edit, row) or edit.revision != previous.revision:
            raise HTTPException(409, "indoor_pace_changed")
        if not edit.paces.keys() <= {r.seq for r in previous.reps}:
            raise HTTPException(422, "invalid_work_lap")
        if previous.stale or edit.paces != previous.paces:
            indoor.append(db, identifier, edit)
        return indoor.view(db, row)
