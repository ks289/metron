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
def plan(feed, monkeypatch, request):
    if getattr(request, "param", None) == "dense":
        for i in range(10):
            feed["ids"][100 + i] = FIRST + (16 + i // 2) * DAY
    monkeypatch.setattr(full, "PACE", 0)
    original = personal.request

    def transport(path, token, deadline):
        if "sortBy=" in path:
            args = parse_qs(urlsplit(path).query)
            i = int(args["start"][0])
            ids = sorted(feed["ids"], key=feed["ids"].get, reverse=args["sortOrder"] == ["desc"])
            page = [
                dict(activityId=k, ownerId=feed.get("owner", 1), startTimeLocal=str(feed["ids"][k]))
                for k in ids[i : i + 1]
            ]
            return Response(200, json.dumps(page).encode())
        return original(path, token, deadline)

    monkeypatch.setattr(personal, "request", transport)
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


def test_crash_resume_and_replay(plan, monkeypatch):
    owner, op, feed = plan
    original = personal.request

    def break_search(path, token, deadline):
        if "sortBy=" in path:
            raise KeyboardInterrupt
        return original(path, token, deadline)

    with monkeypatch.context() as patch:
        patch.setattr(personal, "request", break_search)
        with pytest.raises(KeyboardInterrupt):
            full.execute(owner, op)
    with owner.read() as db:
        assert full.state(db, op, "plan") == "paused"
        with pytest.raises(PilotError, match="unfinished_plan"):
            full.verify(owner, op)
    full.execute(owner, op)
    before = len(feed["requests"])
    assert full.verify(owner, op, replay=True) == 0
    assert len(feed["requests"]) == before
    with owner.read() as db:
        assert db.execute("""SELECT count(*) FROM metron.metron.api_attempt a
            JOIN metron.metron.api_attempt b ON a.run_id=b.previous_id
            WHERE a.result='interrupted' AND b.result='archived'""").fetchone() == (1,)


@pytest.mark.parametrize("fault", ["identity", "range", "policy", "reserve", "cap", "cooldown"])
def test_stop_guards(plan, monkeypatch, fault):
    owner, op, feed = plan
    with owner.read() as db:
        scope, jobs = full.load(db, op)
        part = backfill.parts(db, jobs[0][0])[0]
    budget = full.PlanBudget(jobs[0][0], full.storage_root(), plan=op)
    if fault == "identity":
        feed["owner"] = 987
        reason = "owner_conflict"
    elif fault == "range":
        feed["ids"].pop(1)
        reason = "boundary_drift"
    elif fault == "policy":
        monkeypatch.setattr(full, "POLICY", "changed")
        reason = "incompatible_plan"
    elif fault == "reserve":
        monkeypatch.setattr(full, "MINIMUM", 10**18)
        reason = "disk_reserve"
    elif fault == "cap":
        with owner.write() as db:
            db.execute("UPDATE metron.metron.history_plan SET request_limit=1")
        r = full.source(owner, part, budget)
        r._plan("token", "")
        with pytest.raises(PilotError, match="plan_cap"):
            r._plan("search", "1:0")
        return
    else:
        r = full.source(owner, part, budget)
        r._finish(r._plan("search", "1:0"), "http_429", 30)
        budget.job = jobs[1][0]
        with owner.read() as db:
            other = backfill.parts(db, budget.job)[0]
        with pytest.raises(PilotError, match="paused"):
            full.source(owner, other, budget)._plan("search", "1:0")
        return
    with pytest.raises(PilotError, match=reason):
        full.execute(owner, op)
    assert feed["downloads"] == [8]


def test_missing_original_keeps_other_windows(plan):
    owner, op, feed = plan
    feed["missing"] = 15
    full.execute(owner, op)
    assert full.verify(owner, op, replay=True) == 2
    with owner.read() as db:
        assert db.execute("select count(*) from metron.metron.activity").fetchone() == (4,)
        assert db.execute("""select count(*) from metron.metron.api_item
            where state='unavailable'""").fetchone() == (1,)


def test_full_cli_checkpoint_reconciliation(plan, monkeypatch, capsys):
    import sys

    from metron import cli

    owner, op, feed = plan
    owner.close()

    def call(*args):
        monkeypatch.setattr(sys, "argv", ["metron", "backfill", "full", *args])
        return cli.main()

    assert call("status", op.hex[:10], "--events") == 2
    assert "planned" in capsys.readouterr().out
    assert call("resume") == 2
    assert "Snapshot verified" in capsys.readouterr().out
    assert call("resume") == 0
    calls = len(feed["requests"])
    assert call("status") == call("verify") == call("replay") == 0
    assert len(feed["requests"]) == calls
    with closing(Database.start()) as owner:
        with owner.write() as db:
            db.execute("DELETE FROM metron.metron.history_reservation WHERE slot=1")
        with pytest.raises(PilotError, match="reservation_drift"):
            full.verify(owner, op)


def test_two_windows_one_refresh_and_parent_hold(plan, monkeypatch):
    owner, op, feed = plan
    original = personal.request
    refresh = []

    def transport(path, token, deadline):
        if path == personal.TOKEN:
            refresh.append(1)
        if path.endswith("/activity/21") and len(refresh) == 1:
            return Response(401)
        res = original(path, token, deadline)
        if path.endswith("/activity/15"):
            return Response(200, json.dumps(dict(json.loads(res.data), parentId=100)).encode())
        return res

    monkeypatch.setattr(personal, "request", transport)
    full.execute(owner, op)
    assert len(refresh) == 2 and 15 not in feed["downloads"]
    assert full.verify(owner, op) == 2
    with owner.read() as db:
        assert db.execute(
            "SELECT count(*) FROM metron.metron.api_item WHERE issue='multisport_review'"
        ).fetchone() == (1,)


@pytest.mark.parametrize("plan", ["dense"], indirect=True)
def test_split_preserves_original_boundary_probes(plan):
    owner, op, feed = plan
    full.execute(owner, op)
    assert full.verify(owner, op, replay=True) == 0
    with owner.read() as db:
        _, jobs = full.load(db, op)
        first = jobs[0][0]
        assert backfill.parts(db, first)[0].batch != full.anchor(db, first)
    assert sorted(feed["downloads"]) == sorted(feed["ids"])


def test_new_plan_cli_stops_at_session_limit(feed, monkeypatch, capsys):
    import sys

    from metron import cli

    with closing(Database.start()) as owner:
        job = backfill.create(owner, FIRST, FIRST + 6 * DAY)
        assert backfill.execute(owner, job, confirmed=True) == 0
    monkeypatch.setattr(requests, "SESSION_LIMIT", 0)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "metron",
            "backfill",
            "full",
            "start",
            "--from",
            str(FIRST),
            "--to",
            str(FIRST + 21 * DAY),
            "--expected",
            "4",
            "--baseline",
            job.hex,
        ],
    )
    assert cli.main() == 2
    assert "attempts=0/2750" in capsys.readouterr().out
    assert cli.main() == 1 and "resume_history_plan" in capsys.readouterr().err
