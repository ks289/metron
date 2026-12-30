import json
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from io import BytesIO
from zipfile import ZipFile

import pytest
from tests.integration.test_backfill import FIRST
from tests.integration.test_backfill import feed as feed
from tests.integration.test_backfill import run as run
from tests.integration.test_full_history import plan as plan
from tests.integration.test_garmin import archive

from metron.ingestion.garmin import details, personal
from metron.ingestion.garmin.personal import PilotError, Response
from metron.persistence import backfill, garmin, history, requests, sync
from metron.persistence import full_history as full
from metron.persistence.backfill import DAY
from metron.persistence.database import Database

END = FIRST + 22 * DAY
NOW = datetime.combine(END + DAY, datetime.min.time(), UTC)


@pytest.fixture
def ready(plan, monkeypatch):
    owner, op, feed = plan
    with owner.read() as db, pytest.raises(PilotError, match="unverified_baseline"):
        sync.plan(db, now=NOW)
    full.execute(owner, op)
    assert full.verify(owner, op) == 0
    with owner.write() as db:
        history.event(db, op, "plan", "verified")
    feed["requests"].clear()
    feed["downloads"].clear()
    original = personal.request

    def transport(path, token, deadline):
        reply = original(path, token, deadline)
        if path.startswith(personal.SEARCH):
            assert "excludeChildren=false" in path
            rows = json.loads(reply.data)
            if rows and feed.get("repeat"):
                rows *= 2
            return Response(200, json.dumps(rows).encode())
        if path.endswith("/22"):
            if path.startswith("/download"):
                if feed.get("fit"):
                    return Response(200, archive(222))
                if feed.get("rewrap"):
                    buf = BytesIO(reply.data)
                    with ZipFile(buf, "a") as z:
                        z.comment = b"new"
                    return Response(200, buf.getvalue())
            else:
                if feed.get("absent"):
                    return Response(404)
                data = json.loads(reply.data)
                data.update(feed.get("change", {}))
                return Response(200, json.dumps(data).encode())
        return reply

    monkeypatch.setattr(personal, "request", transport)
    return owner, feed


def start(owner, now=NOW, **kwargs):
    with owner.read() as db:
        p = sync.plan(db, now=now, **kwargs)
    return sync.create(owner, p)


def selections(owner):
    with owner.read() as db:
        return db.execute("SELECT * FROM metron.metron.activity_selection ORDER BY ALL").fetchall()


def test_overlap(ready, monkeypatch, run, capsys):
    owner, feed = ready
    with owner.read() as db:
        p = sync.plan(db, now=NOW)
        assert p.spans == [(END - 6 * DAY, END + DAY)]
        assert len(sync.plan(db, now=NOW + 42 * DAY).spans) == 2
        with pytest.raises(PilotError, match="clock_rollback"):
            sync.plan(db, now=NOW.astimezone(timezone(-timedelta(hours=1))))
        with pytest.raises(PilotError, match="invalid_range"):
            sync.plan(db, END, None, now=NOW)
    before = selections(owner)
    feed["rewrap"] = True
    feed["change"] = {
        "metadataDTO": {"lastUpdateDate": "later"},
        "activityTypeDTO": {"typeKey": "treadmill_running"},
    }
    with monkeypatch.context() as patch:
        patch.setattr(details, "decode", lambda _: pytest.fail("redecoded"))
        assert sync.execute(owner, sync.create(owner, p)) == 0
    assert selections(owner) == before
    for i in (31, 32):
        feed["ids"][i] = END + DAY
        op = start(owner)
        assert sync.execute(owner, op) == 0
        with owner.read() as db:
            assert sync.counts(db, op) == {"duplicate": i - 29, "new_recording": 1}
            assert sync.plan(db, now=NOW).baseline == END
    owner.close()
    feed["requests"].clear()
    assert run("sync", "status", "--events") == run("sync", "replay", op.hex[:8]) == 0
    assert run("sync", "plan", "--from", END, "--to", END) == 0
    assert "replayed=4" in capsys.readouterr().out and not feed["requests"]
    assert run("sync", "run", "--from", END, "--to", END) == 0
    assert run("sync", "retry") == run("sync", "resume") == 1


@pytest.mark.parametrize("change", ["rpe", "fit"])
def test_candidate(ready, change):
    owner, feed = ready
    before = selections(owner)
    if change == "rpe":
        feed["change"] = {"summaryDTO": {"distance": 122, "directWorkoutRpe": 50}}
    else:
        feed["fit"] = True
    for state in ["revision_review", "pending_review"]:
        op = start(owner)
        assert sync.execute(owner, op) == 2
        with owner.read() as db:
            assert sync.status(db, op) == 2
            assert sync.counts(db, op) == {state: 1, "duplicate": 1}
        assert selections(owner) == before
        sync.replay(owner, op)
    with owner.read() as db:
        item = db.execute(
            "SELECT candidate_id FROM metron.metron.sync_member WHERE candidate_id IS NOT NULL"
        ).fetchone()[0]
    with pytest.raises(PilotError, match="stale_selection"):
        garmin.approve(owner, item, 2)
    garmin.approve(owner, item, 1)
    assert len(selections(owner)) == len(before) + 1
    assert sync.execute(owner, start(owner)) == 0


@pytest.mark.parametrize(
    "fault", ["owner", "parent", "sport", "absent", "unlisted", "original", "repeated", "move"]
)
def test_membership(ready, fault):
    owner, feed = ready
    before = selections(owner)
    if fault == "owner":
        feed["change"] = {"userProfileId": 2}
    if fault == "parent":
        feed["change"] = {"parentId": 45}
    if fault == "sport":
        feed["change"] = {"activityTypeDTO": {"typeKey": "cycling"}}
    if fault in ("absent", "unlisted"):
        del feed["ids"][22]
        feed["absent"] = fault == "absent"
    if fault == "original":
        feed["missing"] = 22
    if fault == "repeated":
        feed["repeat"] = True
    if fault == "move":
        feed["ids"][22] = END - 6 * DAY
    op = start(owner, NOW + DAY)
    if fault in ("owner", "repeated"):
        with pytest.raises(PilotError, match="owner_conflict|membership_changed|repeated_page"):
            sync.execute(owner, op)
        with owner.read() as db:
            assert sync.plan(db, now=NOW + DAY).baseline == END
    else:
        assert sync.execute(owner, op) == (0 if fault == "move" else 2)
        sync.replay(owner, op)
        with owner.read() as db:
            assert sync.plan(db, now=NOW + DAY).baseline == END + DAY
            if fault == "move":
                assert sync.counts(db, op) == {"duplicate": 2}
            assert sync.status(db, op) == (0 if fault == "move" else 2)
            if fault in ("parent", "sport"):
                assert sync.counts(db, op)["failed"] == 1
        if fault == "original":
            feed["missing"] = None
            assert sync.execute(owner, start(owner, NOW + DAY)) == 2
            assert feed["downloads"].count(22) == 1
            assert sync.execute(owner, start(owner, NOW + 42 * DAY, retry=True)) == 0
        if fault == "absent":
            assert sync.execute(owner, start(owner, NOW + 14 * DAY)) == 2
            feed["absent"] = False
            feed["ids"][22] = END
            assert sync.execute(owner, start(owner, NOW + 15 * DAY)) == 0
    assert selections(owner) == before


@pytest.mark.parametrize("cap", [2, 12])
def test_interrupt(ready, monkeypatch, cap, run):
    owner, feed = ready
    op = start(owner, NOW + DAY)
    with monkeypatch.context() as patch, pytest.raises(PilotError, match="paused"):
        patch.setattr(requests, "SESSION_LIMIT", cap)
        sync.execute(owner, op)
    with owner.read() as db:
        job = sync.jobs(db, op)[0]
        assert sync.plan(db, now=NOW + DAY).baseline == END
    with pytest.raises(PilotError, match="resume_sync"):
        backfill.execute(owner, job)
    with pytest.raises(PilotError, match="resume_sync"):
        start(owner)
    owner.close()
    assert run("sync", "resume") == 0
    with closing(Database.start()) as resumed, resumed.read() as db:
        assert sync.plan(db, now=NOW + DAY).baseline == END + DAY
    assert sorted(feed["downloads"]) == [21, 22]


def test_catch_up_and_preserve_corrections(ready):
    owner, feed = ready
    with owner.write() as db:
        db.execute(
            "CREATE TABLE metron.metron.fixture_correction AS "
            "SELECT activity_id,42 AS note FROM metron.metron.activity"
        )
        before = db.execute(
            "SELECT * FROM metron.metron.fixture_correction ORDER BY ALL"
        ).fetchall()
    for i in range(12):
        feed["ids"][100 + i] = END + (1 + i // 2) * DAY
    op = start(owner, NOW + 42 * DAY)
    assert sync.execute(owner, op) == 0
    with owner.read() as db:
        assert sync.plan(db, now=NOW + 42 * DAY).baseline == END + 42 * DAY
        assert sync.counts(db, op) == {"duplicate": 2, "new_recording": 12}
        assert len(sync.jobs(db, op)) == 2
        assert (
            before
            == db.execute("SELECT * FROM metron.metron.fixture_correction ORDER BY ALL").fetchall()
        )
    with pytest.raises(PilotError, match="closed_sync"):
        sync.execute(owner, op)
    sync.replay(owner, op)


@pytest.mark.parametrize("previous", ["none", "today", "older", "blocked", "manual"])
def test_startup_sync_refreshes_without_replacing_unfinished_runs(
    ready, monkeypatch, previous, tmp_path
):
    from datetime import date

    from metron import sync_cli

    owner, feed = ready
    credential = tmp_path / "fixture-key"
    credential.touch(mode=0o600)
    credential.write_text("synthetic-key")
    monkeypatch.setenv("METRON_GARMIN_API_KEY_FILE", str(credential))
    today = (NOW + DAY).date()
    old_plan = sync.plan

    class Clock(date):
        @classmethod
        def today(cls):
            return today

    operation = None
    if previous in ("blocked", "today", "older"):
        operation = start(owner, NOW if previous == "older" else NOW + DAY)
        if previous == "blocked":
            with owner.write() as db:
                history.event(db, operation, "sync", "blocked", reason="request_rejected")
    elif previous == "manual":
        operation = start(owner, NOW, first=END, last=END)
    monkeypatch.setattr(sync_cli, "date", Clock)
    monkeypatch.setattr(sync, "plan", lambda db: old_plan(db, now=NOW + DAY))
    feed["ids"][31] = today
    owner.close()

    if previous in ("blocked", "manual"):
        expected = "review_sync_status" if previous == "blocked" else "resume_sync_manually"
        with pytest.raises(PilotError, match=expected):
            sync_cli.run_latest()
        assert not feed["requests"]
        return

    assert sync_cli.run_latest() == 0
    with closing(Database.start()) as owner, owner.read() as db:
        rows = [row for row in history.operations(db) if row[1] == "sync"]
        assert len(rows) == (2 if previous == "older" else 1)
        assert {row[3] for row in rows} == {"complete"}
        if operation:
            assert operation in {row[0] for row in rows}
        assert sync.counts(db, rows[0][0])["new_recording"] == 1


def test_garmin_profile_is_owner_bound_replayable_and_respects_manual_edits(ready, monkeypatch):
    from metron.ingestion.garmin import hr_profile
    from metron.persistence import garmin_hr, load, verify

    owner, _ = ready
    assert sync.execute(owner, start(owner)) == 0
    original = personal.request
    settings = [{"sport": "DEFAULT", "restingHeartRateUsed": 50, "maxHeartRateUsed": 180}]
    status = 200
    wrong_owner = False

    def transport(path, token, deadline):
        if path == hr_profile.PATH:
            assert token and not wrong_owner
            return Response(status, json.dumps(settings).encode())
        if wrong_owner and path.startswith(personal.SEARCH):
            return Response(200, b'[{"ownerId":2}]')
        return original(path, token, deadline)

    monkeypatch.setattr(personal, "request", transport)
    assert garmin_hr.refresh(owner, None) is None
    assert "v1" in str(garmin_hr.refresh(owner, "banister_men"))
    assert "v1" in str(garmin_hr.refresh(owner, None))
    settings.append({"sport": "RUNNING", "maxHeartRateUsed": 190})
    assert "v2" in str(garmin_hr.refresh(owner, None))
    settings[1]["maxHeartRateUsed"] = 40
    with pytest.raises(PilotError, match="invalid_hr_range"):
        garmin_hr.refresh(owner, None)
    status = 503
    with pytest.raises(PilotError, match="hr_settings_unavailable"):
        garmin_hr.refresh(owner, None)
    wrong_owner = True
    with pytest.raises(PilotError, match="owner_conflict"):
        garmin_hr.refresh(owner, None)
    with owner.write() as db:
        first, second = load.history(db)
        assert first.maximum_bpm == 180 and second.maximum_bpm == 190
        assert second.resting_bpm == 50 and second.coefficients == "banister_men"
        assert second.effective_day == FIRST + DAY
        assert db.execute(
            "SELECT count(*),count(distinct object_id) FROM metron.metron.garmin_hr_observation"
        ).fetchone() == (3, 2)
        assert second.garmin_reference
        fields = second.model_dump(include=set(load.ProfileFields.model_fields))
        fields["maximum_bpm"] = 192
        load.save(db, load.ProfileFields(**fields), 2)
    assert "Manual" in str(garmin_hr.refresh(owner, None))
    owner.close()
    assert not verify.verify()
