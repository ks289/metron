import json
import sys
from contextlib import closing
from io import BytesIO
from zipfile import ZipFile

import pytest
from garmin_fit_sdk import Encoder

from metron import cli
from metron.ingestion.garmin import personal
from metron.ingestion.garmin.personal import PilotError, Response, Window
from metron.persistence import garmin, imports
from metron.persistence.backup import backup, restore
from metron.persistence.database import Database
from metron.persistence.store import initialise
from metron.persistence.verify import verify

DAY = "2026-01-01"
WINDOW = Window(DAY, DAY)
ID = 9007199254740993


def archive(distance=100):
    encoder = Encoder()
    encoder.write_mesg(
        dict(
            mesg_num=18,
            sport="running",
            start_time=1000000000,
            total_distance=distance,
            total_timer_time=100,
            total_elapsed_time=110,
        )
    )
    encoder.write_mesg(dict(mesg_num=20, timestamp=1000000000, distance=distance))
    buf = BytesIO()
    with ZipFile(buf, "w") as zipfile:
        zipfile.writestr("test.fit", bytes(encoder.close()))
    return buf.getvalue()


@pytest.fixture
def api(monkeypatch):
    data: dict = dict(
        page=[dict(activityId=ID, ownerId=20, startTimeLocal=DAY)],
        detail=dict(
            activityId=ID,
            userProfileId=20,
            summaryDTO=dict(movingDuration=85, averageRunCadence=171, directWorkoutRpe=40),
        ),
        original=archive(),
        calls=[],
    )

    def fake(path, token, deadline):
        data["calls"].append(path)
        if path == personal.TOKEN:
            return Response(200, b"private-token")
        assert token == "private-token"
        if path.startswith(personal.SEARCH):
            body = data["page"] if "start=0&" in path else []
        elif path.endswith("/workouts"):
            body = []
        elif path.startswith("/download"):
            return data.get("failure", Response(200, data["original"]))
        else:
            body = data["detail"]
        return Response(200, json.dumps(body).encode())

    monkeypatch.setattr(personal, "request", fake)
    initialise()
    return data


def execute(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["metron", "import", *map(str, args)])
    return cli.main()


def test_pilot(api, monkeypatch, tmp_path, capsys):
    args = ("garmin", "--from", DAY, "--to", DAY, "--workout-input", 1)
    assert execute(monkeypatch, *args, "--dry-run") == 0 and not api["calls"]
    assert execute(monkeypatch, *args) == 1
    with closing(Database.start()) as owner, owner.read() as db:
        batch = db.execute("SELECT batch_id FROM metron.metron.api_batch").fetchall()[0][0]
    assert execute(monkeypatch, "garmin", "--resume", batch, "--confirm-account") == 0
    assert execute(monkeypatch, *args) == 0
    assert not verify()
    restore(backup(), tmp_path / "restored")
    monkeypatch.setenv("METRON_DATA_DIR", str(tmp_path / "restored"))
    api["calls"].clear()
    assert execute(monkeypatch, "garmin", "--resume", batch) == 0
    assert execute(monkeypatch, "replay", batch) == 0
    assert execute(monkeypatch, "review") == 0
    assert not api["calls"]
    out = capsys.readouterr()
    assert str(ID) not in out.out and "private-token" not in out.out + out.err
    with closing(Database.start()) as owner, owner.read() as db:
        aid, ext = db.execute(
            "SELECT activity_id,external_id FROM metron.metron.source_identity"
        ).fetchall()[0]
        assert ext == str(ID)
        current = owner.review_summary(aid).current
        assert current and current.summary.moving_duration_s == 85
        assert db.execute("SELECT count(*) FROM metron.metron.activity_sample").fetchone() == (1,)


@pytest.mark.parametrize("change", ["metadata", "original", "offline-first"])
def test_selection(change, api, tmp_path):
    with closing(Database.start()) as owner:
        if change == "offline-first":
            path = tmp_path / "in.zip"
            path.write_bytes(api["original"])
            imports.run(owner, imports.begin(owner, 1), {0: path})
        else:
            garmin.run(owner, garmin.start(owner, WINDOW), confirmed=True)
        if change == "original":
            api["original"] = archive(150)
        api["detail"]["summaryDTO"]["movingDuration"] = 0
        batch = garmin.start(owner, WINDOW)
        garmin.run(owner, batch, confirmed=True)
        assert garmin.report(owner, batch, private=True) == 2
        with owner.read() as db:
            item = db.execute(
                "SELECT item_id FROM metron.metron.api_item WHERE batch_id=?", [batch]
            ).fetchall()[0][0]
            (aid,) = db.execute("SELECT activity_id FROM metron.metron.activity").fetchall()[0]
        state = owner.review_summary(aid)
        assert state.number == 1 and state.current and state.current.summary.moving_duration_s != 0
        with pytest.raises(PilotError, match="stale_selection"):
            garmin.approve(owner, item, 0)
        for _ in range(2):
            garmin.approve(owner, item, 1)
        state = owner.review_summary(aid)
        assert state.number == 2 and state.current and state.current.summary.moving_duration_s == 0
        assert state.current.summary.distance_m == (150 if change == "original" else 100)
        assert garmin.replay(owner, batch) == 1
    assert not verify()


@pytest.mark.parametrize(
    "issue", ["owner_conflict", "id_conflict", "unavailable", "paused", "invalid_detail"]
)
def test_holds(api, issue):
    with closing(Database.start()) as owner:
        batch = garmin.start(owner, WINDOW)
        if issue == "owner_conflict":
            api["detail"]["userProfileId"] = 19
        elif issue == "id_conflict":
            api["detail"]["activityId"] = 1
        elif issue == "unavailable":
            api["failure"] = Response(404)
        elif issue == "paused":
            api["failure"] = Response(429, delay=400)
        else:
            api["detail"] = {"activityId": ID, "userProfileId": 20, "summaryDTO": None}
        if issue in ("paused", "owner_conflict"):
            with pytest.raises(PilotError, match=issue):
                garmin.run(owner, batch, confirmed=True)
        else:
            garmin.run(owner, batch, confirmed=True)
            assert garmin.report(owner, batch) == 2
        with owner.read() as db:
            assert not db.execute("SELECT * FROM metron.metron.activity").fetchall()
        if issue == "unavailable":
            del api["failure"]
            api["calls"].clear()
            garmin.run(owner, batch)
            assert len(api["calls"]) == 2
            assert garmin.report(owner, batch) == 0


@pytest.mark.parametrize(
    "fault", ["repeated", "shift", "cap", "renew", "malformed", "timeout", "pages", "key"]
)
def test_discovery(api, monkeypatch, fault):
    original = personal.request
    seen = 0

    def fake(path, token, deadline):
        nonlocal seen
        if path.startswith(personal.SEARCH):
            seen += 1
            if fault == "renew" and seen == 1:
                return Response(401)
            if fault == "malformed":
                return Response(200, b"{")
            if fault == "repeated":
                return Response(200, json.dumps(api["page"]).encode())
            if fault == "shift" and seen == 3:
                api["page"][0]["ownerId"] = 42
            if fault == "pages":
                return Response(
                    200, json.dumps([dict(activityId=seen, startTimeLocal=DAY)]).encode()
                )
            if fault == "cap":
                return Response(
                    200,
                    json.dumps(
                        [dict(activityId=seen * 5 + i, startTimeLocal=DAY) for i in range(5)]
                    ).encode(),
                )
        if fault == "key":
            raise PilotError("unsafe_key_file")
        if fault == "timeout" and path == personal.TOKEN:
            return Response(0)
        return original(path, token, deadline)

    monkeypatch.setattr(personal, "request", fake)
    with closing(Database.start()) as owner:
        batch = garmin.start(owner, WINDOW)
        if fault == "renew":
            garmin.run(owner, batch, confirmed=True)
            assert api["calls"].count(personal.TOKEN) == 2
        else:
            code = {
                "repeated": "activity_cap_or_repeated_page",
                "shift": "unstable_search",
                "timeout": "auth_failed",
                "pages": "page_cap",
                "key": "unsafe_key_file",
                "malformed": "invalid_json",
                "cap": "activity_cap_or_repeated_page",
            }[fault]
            with pytest.raises(PilotError, match=code):
                garmin.run(owner, batch, confirmed=True)
            assert not any("/download-" in p for p in api["calls"])


@pytest.mark.parametrize("decision", ["--new-recording", "--revision-of"])
def test_offline_ambiguity(api, tmp_path, monkeypatch, decision):
    path = tmp_path / "manual.zip"
    path.write_bytes(archive(125))
    with closing(Database.start()) as owner:
        imports.run(owner, imports.begin(owner, 1), {0: path})
        batch = garmin.start(owner, WINDOW)
        garmin.run(owner, batch, confirmed=True)
        assert garmin.report(owner, batch, private=True) == 2
        with owner.read() as db:
            item = db.execute("SELECT item_id FROM metron.metron.api_item").fetchall()[0][0]
            aid = db.execute("SELECT activity_id FROM metron.metron.activity").fetchall()[0][0]
    api["calls"].clear()
    if decision == "--revision-of":
        assert execute(monkeypatch, "resolve", item, decision, aid) == 2
        assert execute(monkeypatch, "approve", item, "--expected", 1) == 0
    else:
        assert execute(monkeypatch, "resolve", item, decision) == 0
    assert execute(monkeypatch, "resolve", item, "--new-recording") == 1
    assert not api["calls"] and not verify()


def test_cross_source_conflicts(api, tmp_path):
    with closing(Database.start()) as owner:
        batch = garmin.start(owner, WINDOW)
        garmin.run(owner, batch, confirmed=True)
        path = tmp_path / "same.zip"
        path.write_bytes(api["original"])
        imports.run(owner, imports.begin(owner, 1), {0: path})
        assert imports.items(owner)[0][3] == "duplicate"
        api["page"][0]["activityId"] = api["detail"]["activityId"] = ID + 1
        second = garmin.start(owner, WINDOW)
        garmin.run(owner, second)
        with owner.read() as db:
            assert db.execute(
                """SELECT issue FROM metron.metron.api_item
                WHERE batch_id=?""",
                [second],
            ).fetchone() == ("identity_conflict",)
            assert db.execute("SELECT count(*) FROM metron.metron.activity").fetchone() == (1,)
        api["page"][0]["ownerId"] = api["detail"]["userProfileId"] = 21
        with pytest.raises(PilotError, match="owner_conflict"):
            garmin.run(owner, garmin.start(owner, WINDOW))


def test_populated_v4_migration(monkeypatch):
    from uuid import uuid4

    import duckdb

    from metron.persistence import schema
    from metron.persistence.manifest import Export
    from metron.persistence.store import migrate

    plan = schema.scripts()
    with monkeypatch.context() as patch:
        patch.setattr(schema, "scripts", lambda: plan[:4])
        initialise()
        with closing(Database.start()) as owner:
            source = owner.ingest(Export(uuid4(), "zip"), BytesIO(archive()))
            saved = owner.process_summary(source.artifact_id)
    with monkeypatch.context() as patch:
        broken = schema.Migration(plan[-1].name, plan[-1].sql + b"SELECT * FROM nonexistent;")
        patch.setattr(schema, "scripts", lambda: [*plan[:4], broken])
        with pytest.raises(duckdb.Error):
            migrate()
    migrate()
    with closing(Database.start()) as owner:
        assert owner.review_summary(saved.activity_id).current == saved
    assert not verify()


def test_budget_empty_and_interruption(api, monkeypatch):
    api["page"] = []
    with closing(Database.start()) as owner:
        batch = garmin.start(owner, WINDOW)
        assert garmin.report(owner, batch) == 2
        garmin.run(owner, batch)
        assert garmin.report(owner, batch) == 0 and garmin.replay(owner, batch) == 0
        pending = garmin.start(owner, WINDOW)
        client = garmin.Resources(owner, pending, WINDOW, offline=False)
        run = client._plan("search", "1:0")
        with owner.write() as db:
            db.execute(
                """INSERT INTO metron.metron.ingestion_run VALUES (
                ?,'garmin','personal_api',now(),NULL,'running',NULL)""",
                [run],
            )
        garmin.run(owner, pending)
        with owner.write() as db:
            db.execute(
                """INSERT INTO metron.metron.api_attempt
                SELECT uuid(),?,i,'token','',NULL,'issued',now(),NULL
                FROM range(5,51) AS t(i)""",
                [pending],
            )
        with pytest.raises(PilotError, match="request_cap"):
            client.fetch("detail", "1")
    assert not verify()


@pytest.mark.parametrize(
    "args",
    [
        ("garmin", "--from", DAY, "--to", "2026-01-08"),
        ("garmin", "--resume", "00000000-0000-0000-0000-000000000000", "--dry-run"),
        ("replay", "00000000-0000-0000-0000-000000000000"),
    ],
)
def test_invalid_commands(api, monkeypatch, args):
    assert execute(monkeypatch, *args) == 1 and not api["calls"]


@pytest.mark.parametrize(
    ("rows", "issue"),
    [
        ([None], "invalid_entry"),
        ([{}] * 6, "page_limit"),
        ([{"activityId": 1}, {"activityId": 1, "x": 1}], "conflicting_page"),
        ([{"activityId": 1, "ownerId": 2}, {"activityId": 2, "ownerId": 3}], "owner_conflict"),
        ([], "unknown_workout_input"),
    ],
)
def test_bad_page(api, rows, issue):
    api["page"] = [dict(row, startTimeLocal=DAY) if row is not None else row for row in rows]
    with closing(Database.start()) as owner:
        with pytest.raises(PilotError, match=issue):
            garmin.run(owner, garmin.start(owner, Window(DAY, DAY, 1)))


def test_replay_and_selection_drift(api):
    from uuid import uuid4

    with closing(Database.start()) as owner:
        batch = garmin.start(owner, WINDOW)
        garmin.run(owner, batch, confirmed=True)
        with pytest.raises(PilotError, match="invalid_candidate"):
            garmin.approve(owner, uuid4(), 1)
        with owner.write() as db:
            db.execute("UPDATE metron.metron.api_item SET external_id='1'")
        with pytest.raises(PilotError, match="replay_drift"):
            garmin.replay(owner, batch)
        with owner.write() as db:
            db.execute("UPDATE metron.metron.api_item SET external_id=?", [str(ID)])
            db.execute("UPDATE metron.metron.connect_observation SET evidence='{}'")
        with pytest.raises(PilotError, match="replay_drift"):
            garmin.replay(owner, batch)


def test_transport_recovery(api, monkeypatch):
    from metron.persistence.requests import Resources

    responses = iter([Response(200, b"token"), Response(500), Response(200, b"[]"), Response(403)])

    def fake(*args):
        return next(responses)

    monkeypatch.setattr(personal, "request", fake)
    monkeypatch.setattr("metron.persistence.requests.random.random", lambda: 0)
    with closing(Database.start()) as owner:
        batch = garmin.start(owner, WINDOW)
        client = Resources(owner, batch, WINDOW, offline=False)
        assert client.fetch("search", "1:0")[1] == b"[]"
        with pytest.raises(PilotError, match="request_rejected"):
            client.fetch("search", "2:0")
        client.offline = True
        with pytest.raises(PilotError, match="missing_archive"):
            client.fetch("search", "2:0")
        client.offline = False
        client.deadline = 0
        with pytest.raises(PilotError, match="paused"):
            client.fetch("search", "2:0")


def test_late_binding_across_batches(api, tmp_path, monkeypatch):
    from uuid import uuid4

    path = tmp_path / "unlinked.zip"
    path.write_bytes(archive(199))
    original = personal.request
    api["page"].append(dict(activityId=ID + 1, startTimeLocal=DAY, ownerId=20))

    def fake(path, token, deadline):
        if path.endswith(str(ID + 1)):
            if path.startswith("/download"):
                return Response(200, archive(151))
            return Response(200, json.dumps(dict(api["detail"], activityId=ID + 1)).encode())
        return original(path, token, deadline)

    monkeypatch.setattr(personal, "request", fake)
    with closing(Database.start()) as owner:
        imports.run(owner, imports.begin(owner, 1), {0: path})
        batches = [garmin.start(owner, WINDOW) for _ in range(2)]
        for b in batches:
            garmin.run(owner, b, confirmed=True)
        with owner.read() as db:
            items = dict(
                db.execute(
                    """SELECT external_id,item_id FROM metron.metron.api_item
                WHERE batch_id=?""",
                    [batches[0]],
                ).fetchall()
            )
            other = db.execute(
                """SELECT item_id FROM metron.metron.api_item
                WHERE batch_id=? AND external_id=?""",
                [batches[1], str(ID)],
            ).fetchall()[0][0]
        with pytest.raises(PilotError, match="unknown_activity"):
            garmin.run(owner, batches[0], resolve=items[str(ID)], target=uuid4())
        garmin.run(owner, batches[0], resolve=items[str(ID)], new=True)
        with pytest.raises(PilotError, match="stale_item"):
            garmin.run(owner, batches[1], resolve=other, new=True)
        with owner.read() as db:
            aid = db.execute("SELECT activity_id FROM metron.metron.source_identity").fetchall()[0][
                0
            ]
        with pytest.raises(PilotError, match="identity_conflict"):
            garmin.run(owner, batches[0], resolve=items[str(ID + 1)], target=aid)
        api["calls"].clear()
        garmin.run(owner, batches[1])
        with owner.read() as db:
            assert db.execute(
                "SELECT state FROM metron.metron.api_item WHERE item_id=?", [other]
            ).fetchone() == ("duplicate",)
        assert not api["calls"]
