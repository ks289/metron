from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

router = APIRouter()


class HealthResponse(BaseModel):
    service: Literal["metron"] = "metron"
    status: Literal["ok"] = "ok"


@router.get("/health")
async def health(response: Response) -> HealthResponse:
    """Report API responsiveness without opening storage or contacting providers."""
    response.headers["Cache-Control"] = "no-store"
    return HealthResponse()
