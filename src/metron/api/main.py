from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from metron.api import health


def create_app() -> FastAPI:
    app = FastAPI(title="Metron")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    app.include_router(health.router, prefix="/api/v1")
    return app
