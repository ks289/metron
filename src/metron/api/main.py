from asyncio import to_thread
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from metron.api import (
    annotations,
    assessments,
    baselines,
    efficiency,
    explorer,
    health,
    indoor,
    intensity,
    load,
    long_runs,
    performance,
    readiness,
    sessions,
    training_insights,
    training_summary,
    trends,
    zone_evidence,
    zone_preview,
)
from metron.persistence.database import Database


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    database = await to_thread(Database.start)
    app.state.database = database
    try:
        yield
    finally:
        await to_thread(database.close)


def create_app() -> FastAPI:
    app = FastAPI(title="Metron", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    for router in (
        health.router,
        readiness.router,
        sessions.router,
        load.router,
        long_runs.router,
        efficiency.router,
        explorer.router,
        annotations.router,
        assessments.router,
        training_insights.router,
        training_summary.router,
        trends.router,
        performance.router,
        baselines.router,
        indoor.router,
        intensity.router,
        zone_evidence.router,
        zone_preview.router,
    ):
        app.include_router(router, prefix="/api/v1")
    return app
