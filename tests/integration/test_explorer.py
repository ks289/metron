import pytest
from fastapi.testclient import TestClient
from tests.integration.test_backfill import feed as feed
from tests.integration.test_full_history import plan as plan
from tests.integration.test_sync import ready as ready
from tests.integration.test_sync import start

from metron.api.main import create_app
from metron.persistence import garmin, sync

ROOT = "/api/v1/activities"


@pytest.fixture
def client(ready):
    owner, feed = ready
    feed["fit"] = True
    op = start(owner)
    assert sync.execute(owner, op) == 2
    with owner.read() as db:
        aid, item = db.execute("""SELECT o.activity_id,i.item_id
            FROM metron.metron.api_item i JOIN metron.metron.connect_observation o
            USING(observation_id) WHERE state='revision_review'""").fetchall()[0]
        day = db.execute(
            """SELECT local_day FROM metron.metron.sync_member
            WHERE sync_id=? AND external_id='22'""",
            [op],
        ).fetchall()[0][0]
    owner.close()
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        yield api, aid, item, day


def test_selected_contract(client):
    api, aid, item, day = client
    uri = f"{ROOT}/{aid}"
    detail = api.get(uri)
    assert detail.status_code == 200 and detail.headers["cache-control"] == "no-store"
    selected = detail.json()
    assert selected["pending"] and selected["summary"]["distance_m"] == 122
    assert selected["recording"]["selection"] == 1
    assert api.get(f"{uri}/laps?selection=1").json() == {"items": [], "next_offset": None}
    stream = api.get(f"{uri}/stream?selection=1").json()
    assert stream["examined"] == 1 and stream["available"] == 0
    garmin.approve(api.app.state.database, item, 1)
    assert api.get(uri).json()["summary"]["distance_m"] == 222
    for part in ("laps", "stream"):
        conflict = api.get(f"{uri}/{part}?selection=1")
        assert conflict.status_code == 409 and conflict.json()["detail"] == "selection_changed"
    assert api.get(f"{ROOT}?first={day}&last={day}").json()["items"][0]["id"] == str(aid)


def test_pages_and_errors(client):
    api, _, _, day = client
    params = {"limit": 2}
    result = []
    for _ in range(3):
        response = api.get(ROOT, params=params).json()
        result.extend(row["id"] for row in response["items"])
        params["cursor"] = response["next_cursor"]
    assert params["cursor"] is None and len(set(result)) == len(result) == 5
    first = api.get(ROOT, params={"limit": 1}).json()
    for params in (
        {"cursor": "invalid"},
        {"cursor": first["next_cursor"], "first": str(day)},
        {"first": str(day), "last": "2000-01-01"},
        {"limit": 101},
    ):
        assert api.get(ROOT, params=params).status_code == 422
    assert api.get(ROOT, params={"environment": "indoor"}).json()["items"] == []
    assert api.get(ROOT + "/00000000-0000-0000-0000-000000000001").status_code == 404


def test_long_stream_stays_bounded_across_pause(client):
    api, aid, _, _ = client
    owner = api.app.state.database
    with owner.write() as db:
        pid, start = db.execute(
            """SELECT s.processing_id,a.start_at_utc
            FROM metron.metron.activity_selection s JOIN metron.metron.activity_summary a
            USING(processing_id) WHERE s.activity_id=?""",
            [aid],
        ).fetchall()[0]
        db.execute(
            """INSERT INTO metron.metron.activity_sample
            (processing_id,seq,recorded_at,speed_m_s,hr_bpm)
            SELECT ?,i,?::TIMESTAMPTZ + i * INTERVAL '1 second',3,140+i%13
            FROM range(1,7200) r(i)""",
            [pid, start],
        )
        db.execute(
            """INSERT INTO metron.metron.timer_event VALUES
            (?,0,0,?::TIMESTAMPTZ + INTERVAL '10 seconds','stop','stop'),
            (?,1,1,?::TIMESTAMPTZ + INTERVAL '12 seconds','start','start')""",
            [pid, start, pid, start],
        )
    uri = f"{ROOT}/{aid}/stream"
    short = api.get(uri, params={"selection": 1, "span_s": 20}).json()
    assert short["examined"] == 20 and short["available"] == 17
    segments = {point["elapsed_s"]: point["segment"] for point in short["points"]}
    assert 10 not in segments and 11 not in segments and segments[9] != segments[12]
    long = api.get(uri, params={"selection": 1, "signal": "pace"}).json()
    assert long["examined"] == 7200 and long["sampled"]
    assert 0 < len(long["points"]) <= 600 and long["unit"] == "s/km"
    assert long["points"][0]["elapsed_s"] == 1 and long["points"][-1]["elapsed_s"] == 7199
    smooth = api.get(uri, params={"selection": 1, "signal": "pace", "smooth": "true"}).json()
    assert smooth["points"] == long["points"]
    assert smooth["smoothing_window_s"] == 15
    windows = smooth["smoothed_points"]
    assert len(windows) == 481 and len(windows) <= 600
    assert windows[0]["segment"] != windows[1]["segment"]
    assert all(p["value"] == pytest.approx(1000 / 3) for p in windows)
