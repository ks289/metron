"""Refresh already published workout analyses after an evidence edit."""

from fastapi import BackgroundTasks, Request

from metron.persistence.classification import TABLE
from metron.persistence.schema import Connection


def schedule(tasks: BackgroundTasks, request: Request, db: Connection) -> None:
    if db.execute(f"SELECT 1 FROM {TABLE} LIMIT 1").fetchone():
        from metron.classify_cli import refresh

        tasks.add_task(refresh, request.app.state.database)
