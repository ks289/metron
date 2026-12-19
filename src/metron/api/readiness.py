from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from metron.persistence.store import Reason, StorageError

router = APIRouter()


class Ready(BaseModel):
    status: Literal["ready"] = "ready"


class Unavailable(BaseModel):
    status: Literal["unavailable"] = "unavailable"
    reason: Reason


@router.get(
    "/ready", response_model=None, responses={200: {"model": Ready}, 503: {"model": Unavailable}}
)
def readiness(request: Request, response: Response) -> Ready | Unavailable:
    response.headers["Cache-Control"] = "no-store"
    try:
        request.app.state.database.check()
    except StorageError as error:
        response.status_code = 503
        return Unavailable(reason=error.reason)
    return Ready()
