import json
import sys
from contextlib import closing
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from tests.integration.test_garmin import archive

from metron import cli
from metron.ingestion.garmin import personal
from metron.ingestion.garmin.personal import PilotError, Response
from metron.persistence import backfill, history, requests
from metron.persistence.database import Database
from metron.persistence.store import initialise
from metron.persistence.verify import verify

FIRST = date(2024, 2, 9)
LAST = FIRST + timedelta(days=27)
SCOPE = ("--from", FIRST, "--to", LAST)


@pytest.fixture
def run(monkeypatch):
    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["metron", *map(str, args)])
        return cli.main()

    return invoke


@pytest.fixture
def feed(monkeypatch):
    initialise()
    state: dict = {
        "ids": {i: FIRST + timedelta(days=i) for i in (1, 8, 15, 21, 22)},
        "downloads": [],
        "requests": [],
    }

    def request(path, token, deadline):
        state["requests"].append(path)
        if path == personal.TOKEN:
            return Response(200, b"test")
        if path.startswith(personal.SEARCH):
            args = parse_qs(urlparse(path).query)
            start, limit = (int(args[k][0]) for k in ("start", "limit"))
            rows = [
                dict(activityId=i, ownerId=1, startTimeLocal=str(day))
                for i, day in state["ids"].items()
                if args["startDate"][0] <= str(day) <= args["endDate"][0]
            ]
            body = rows[start : start + limit]
        else:
            i = int(path.split("/")[-1])
            if path.startswith("/download"):
                state["downloads"].append(i)
                if i == state.get("missing"):
                    return Response(404)
                return Response(200, archive(100 + i))
            body = dict(activityId=i, userProfileId=1, summaryDTO=dict(distance=100 + i))
        return Response(200, json.dumps(body).encode())

    monkeypatch.setattr(personal, "request", request)
    return state


def test_interrupted_job(feed, run, capsys):
    assert run("backfill", "plan", *SCOPE) == 0 and not feed["requests"]
    assert run("backfill", "run", *SCOPE, "--confirm-account", "--stop-after", 1) == 2
    assert run("backfill", "status", "--events") == 2
    assert run("backfill", "list") == run("import", "history") == 0
    assert "operator_pause" in capsys.readouterr().out
    with closing(Database.start()) as owner, owner.read() as db:
        job = history.resolve(db, None, "backfill")
        part = backfill.parts(db, job)[0]
        before = db.execute(
            "SELECT * FROM metron.metron.import_status_event ORDER BY event_no"
        ).fetchall()
    assert run("import", "garmin", "--resume", part.batch) == 1
    assert run("backfill", "resume") == 0
    assert sorted(feed["downloads"]) == sorted(feed["ids"])
    feed["requests"].clear()
    assert run("import", "history", job.hex[:8]) == 0
    for command in ("status", "verify", "replay"):
        assert run("backfill", command, job.hex[:8]) == 0
    assert run("backfill", "resume") == 1
    assert not feed["requests"]
    with closing(Database.start()) as owner, owner.read() as db:
        after = db.execute(
            "SELECT * FROM metron.metron.import_status_event ORDER BY event_no"
        ).fetchall()
        assert after[: len(before)] == before
        assert not any(row[3] == part.id for row in after[len(before) :])
        assert [e[5] for e in after if e[4] == "job"] == [
            "created",
            "running",
            "paused",
            "running",
            "verified",
        ]
    assert not verify()


def test_missing_retry(feed, run):
    feed["missing"] = 8
    assert run("backfill", "run", *SCOPE, "--confirm-account") == 2
    assert run("backfill", "verify") == 2
    assert len(feed["downloads"]) == 5
    feed.pop("missing")
    assert run("backfill", "retry") == 0
    assert feed["downloads"][5:] == [8]


def test_dense_split(feed, run):
    feed["ids"] = {i: FIRST + timedelta(days=i % 7) for i in range(1, 12)}
    assert (
        run(
            "backfill",
            "run",
            "--from",
            FIRST,
            "--to",
            FIRST + timedelta(days=6),
            "--confirm-account",
        )
        == 0
    )
    with closing(Database.start()) as owner, owner.read() as db:
        job = history.resolve(db, None, "backfill")
        assert len(backfill.parts(db, job)) == 2
        assert [r[3] for r in history.operations(db)].count("split") == 1
    assert run("import", "review") == 0
    assert len(feed["downloads"]) == 11
    assert len(set(feed["downloads"])) == 11


def test_limits_and_recovery(feed, run, monkeypatch):
    monkeypatch.setattr(requests, "SESSION_LIMIT", 1)
    assert run("backfill", "run", *SCOPE, "--confirm-account") == 2
    monkeypatch.setattr(requests, "SESSION_LIMIT", 150)
    monkeypatch.setattr(requests, "JOB_LIMIT", 1)
    assert run("backfill", "resume") == 2
    assert len(feed["requests"]) == 1
    monkeypatch.setattr(requests, "JOB_LIMIT", 300)
    monkeypatch.setattr(requests, "RESERVE", 10**18)
    assert run("backfill", "resume") == 1 and len(feed["requests"]) == 1
    with closing(Database.start()) as owner:
        backfill.create(owner, FIRST, FIRST)
        with owner.read() as db, pytest.raises(PilotError, match="specify_operation_id"):
            history.resolve(db, None, "backfill", unfinished=True)


def test_ranges():
    assert list(backfill.ranges(FIRST, LAST))[-1] == (FIRST, FIRST + timedelta(days=6))
    for first, last in [(LAST, FIRST), (FIRST, LAST + timedelta(days=1))]:
        with pytest.raises(PilotError):
            list(backfill.ranges(first, last))


@pytest.mark.parametrize("pass_number", [2, 3])
def test_unstable_search(feed, run, monkeypatch, pass_number):
    original = personal.request
    passes = 0

    def shifted(path, token, deadline):
        nonlocal passes
        result = original(path, token, deadline)
        if path.startswith(personal.SEARCH) and "start=0&" in path:
            passes += 1
            if passes == pass_number:
                return Response(200, b"[]")
        return result

    monkeypatch.setattr(personal, "request", shifted)
    assert run("backfill", "run", *SCOPE, "--confirm-account") == (2 if pass_number == 2 else 1)
    if pass_number == 2:
        assert not feed["downloads"]
        assert run("backfill", "resume", "--confirm-account") == 0
    else:
        assert len(feed["downloads"]) == 2
        assert run("backfill", "status") == 2


def test_storage_guards(feed, run, monkeypatch):
    from uuid import uuid4

    from metron.config import data_dir
    from metron.persistence import garmin, imports

    with closing(Database.start()) as owner:
        job = backfill.create(owner, FIRST, LAST)
        with owner.read() as db:
            part = backfill.parts(db, job)[0]
        with pytest.raises(PilotError, match="resume_parent_job"):
            requests.Resources(owner, part.batch, personal.Window("", ""), offline=False).fetch(
                "detail", "1"
            )
        with pytest.raises(imports.ImportProblem, match="unknown_batch"):
            imports.run(owner, uuid4(), {})
        with pytest.raises(PilotError, match="unknown_batch"):
            garmin.load(owner, uuid4())
        with owner.write() as db:
            db.execute("UPDATE metron.metron.backfill_job SET first_day=first_day+1")
        with owner.read() as db, pytest.raises(PilotError, match="invalid_partition"):
            backfill.parts(db, job)
        with pytest.raises(PilotError, match="incompatible_job"):
            backfill.verify(owner, uuid4())
        assert run("backfill", "status") == 1
    (data_dir() / "tmp").mkdir(mode=0o700, exist_ok=True)
    (data_dir() / "tmp" / "orphan").touch()
    assert run("backfill", "run", *SCOPE) == 1
    monkeypatch.delenv("METRON_DATA_DIR")
    assert run("backfill", "list") == 1
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("metron.backfill_cli.RESERVE", 10**18)
    assert run("backfill", "plan", *SCOPE) == 1
    assert not feed["requests"]


def test_cross_window_overlap(feed, run):
    assert run("backfill", "run", *SCOPE, "--confirm-account", "--stop-after", 1) == 2
    feed["ids"][21] = FIRST + timedelta(days=16)
    assert run("backfill", "resume") == 1
    assert feed["downloads"].count(21) == 1


def test_audit_and_replay_disagreement(feed, run, monkeypatch):
    from metron.config import data_dir
    from metron.persistence import garmin

    assert run("backfill", "run", *SCOPE, "--confirm-account") == 0
    with closing(Database.start()) as owner:
        with owner.read() as db:
            job = history.resolve(db, None, "backfill")
        with monkeypatch.context() as patch:
            patch.setattr(garmin, "replay", lambda *_: 0)
            with pytest.raises(PilotError, match="incomplete_replay"):
                backfill.verify(owner, job, replay=True)
            patch.setattr(backfill, "_members", lambda *_: {1: None})
            with pytest.raises(PilotError, match="overlapping_ids"):
                backfill.verify(owner, job)
        with owner.write() as db:
            db.execute("UPDATE metron.metron.api_item SET state='failed'")
        with pytest.raises(PilotError, match="incomplete_items"):
            backfill.verify(owner, job)
        (data_dir() / "tmp" / "orphan").touch()
        with pytest.raises(PilotError, match="audit_failed"):
            backfill.verify(owner, job)


def test_changed_owner_stops_job(feed, run, monkeypatch):
    original = personal.request
    assert run("backfill", "run", *SCOPE, "--confirm-account", "--stop-after", 1) == 2

    def other_account(path, token, deadline):
        response = original(path, token, deadline)
        if path.startswith(personal.SEARCH):
            return Response(
                200,
                json.dumps([dict(row, ownerId=2) for row in json.loads(response.data)]).encode(),
            )
        return response

    monkeypatch.setattr(personal, "request", other_account)
    assert run("backfill", "resume") == 1 and len(feed["downloads"]) == 2


def test_interrupted_io(feed, run, monkeypatch):
    def fail(*args):
        raise OSError("private")

    with monkeypatch.context() as patch:
        patch.setattr(personal, "request", fail)
        assert run("backfill", "run", *SCOPE, "--confirm-account") == 1
    assert run("backfill", "resume", "--confirm-account") == 0


def test_migrated_history_and_prefix_collision(monkeypatch, run, capsys):
    from uuid import UUID

    from metron.persistence import schema
    from metron.persistence.store import migrate

    old = UUID("deadbeef-0000-0000-0000-000000000001")
    api = UUID("deadbeef-0000-0000-0000-000000000002")
    plan = schema.scripts()
    with monkeypatch.context() as patch:
        patch.setattr(schema, "scripts", lambda: plan[:5])
        initialise()
        with closing(Database.start()) as owner, owner.write() as db:
            db.execute("INSERT INTO metron.metron.import_batch VALUES (?,now())", [old])
            db.execute(
                """INSERT INTO metron.metron.import_item VALUES
                (uuid(),?,0,1,NULL,uuid(),NULL,NULL,'failed','invalid_fit',now())""",
                [old],
            )
            db.execute(
                "INSERT INTO metron.metron.api_batch VALUES (?,?,?,0,now())", [api, FIRST, FIRST]
            )
            db.execute(
                """INSERT INTO metron.metron.api_item
                VALUES (uuid(),?,'1','unavailable',NULL,NULL)""",
                [api],
            )
    migrate()
    assert run("import", "history") == 0
    out = capsys.readouterr().out
    assert "offline" in out and "api" in out
    assert run("import", "history", "deadbeef") == 1
    for handle in (old, api):
        assert run("import", "history", handle) == 0
        assert capsys.readouterr().out.count("migration_baseline") == 1
