import json
from contextlib import closing
from urllib.parse import parse_qs, urlsplit

import pytest
from tests.integration.test_backfill import FIRST
from tests.integration.test_backfill import feed as feed

from metron.ingestion.garmin import personal
from metron.ingestion.garmin.personal import PilotError, Response
from metron.persistence import backfill, history, requests
from metron.persistence import full_history as full
from metron.persistence.backfill import DAY
from metron.persistence.database import Database


@pytest.fixture
def plan(feed, monkeypatch):
    monkeypatch.setattr(full, "PACE", 0)
    original = personal.request

    def request(path, token, deadline):
        if "sortBy=" in path:
            args = parse_qs(urlsplit(path).query)
            i = int(args["start"][0])
            ids = sorted(feed["ids"], key=feed["ids"].get, reverse=args["sortOrder"] == ["desc"])
            page = [
                dict(activityId=k, ownerId=1, startTimeLocal=str(feed["ids"][k]))
                for k in ids[i : i + 1]
            ]
            return Response(200, json.dumps(page).encode())
        return original(path, token, deadline)

    monkeypatch.setattr(personal, "request", request)
    with closing(Database.start()) as owner:
        earlier = backfill.create(owner, FIRST + 7 * DAY, FIRST + 13 * DAY)
        assert backfill.execute(owner, earlier, confirmed=True) == 0
        first, last = min(feed["ids"].values()), max(feed["ids"].values())
        op = full.create(owner, first, last, len(feed["ids"]), (FIRST + 7 * DAY, FIRST + 13 * DAY))
        yield owner, op, feed


def test_shared_resume(plan, monkeypatch):
    owner, op, feed = plan
    with monkeypatch.context() as patch:
        patch.setattr(requests, "SESSION_LIMIT", 12)
        with pytest.raises(PilotError, match="paused"):
            full.execute(owner, op)
    with owner.read() as db:
        scope, jobs = full.load(db, op)
        assert db.execute("select count(*) from metron.metron.history_reservation").fetchone() == (
            12,
        )
    with pytest.raises(PilotError, match="resume_history_plan"):
        backfill.execute(owner, jobs[0][0])
    last = full.execute(owner, op)
    assert last == jobs[-1][0]
    assert sorted(feed["downloads"]) == sorted(feed["ids"])
    with owner.write() as db:
        history.event(db, op, "snapshot", "verified", last)
    assert full.execute(owner, op) is None
