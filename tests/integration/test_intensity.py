from contextlib import closing
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from garmin_fit_sdk import Encoder

from metron.api.main import create_app
from metron.persistence import backup, imports
from metron.persistence.database import Database
from metron.persistence.manifest import Export
from metron.persistence.store import initialise
from metron.persistence.verify import verify

ROOT = "/api/v1"
ZONES = ROOT + "/training/zones"


def synthetic_fit(start, distance, speed, *, elapsed=6, subtype="generic", rpe=None, laps=()):
    encoder = Encoder()
    encoder.write_mesg(
        dict(
            mesg_num=18,
            sport="running",
            start_time=start,
            total_distance=distance,
            sub_sport=subtype,
            total_elapsed_time=elapsed,
            total_timer_time=elapsed - 2,
            workout_rpe=rpe,
        )
    )
    at = start
    for metres, seconds, role in laps:
        encoder.write_mesg(
            dict(
                mesg_num=19,
                start_time=at,
                timestamp=at + seconds,
                total_distance=metres,
                total_timer_time=seconds,
                total_elapsed_time=seconds,
                avg_heart_rate=160,
                intensity=role,
            )
        )
        at += seconds
    for delay in sorted({0, 1, 2, 4, 5, 6, elapsed}):
        encoder.write_mesg(
            dict(
                mesg_num=20,
                timestamp=start + delay,
                enhanced_speed=speed,
                heart_rate=150 + min(delay, 6),
                distance=min(delay * speed, distance),
            )
        )
    for delay, status in ((0, "start"), (2, "stop"), (4, "start"), (elapsed, "stop")):
        encoder.write_mesg(
            dict(mesg_num=21, timestamp=start + delay, event="timer", event_type=status)
        )
    encoder.write_mesg(
        dict(mesg_num=34, timestamp=start + elapsed, local_timestamp=start + elapsed)
    )
    return BytesIO(encoder.close())


def import_record(owner, start, distance, speed, *, target=None, **data):
    batch = imports.begin(owner, 1)
    item, _, run, *_ = imports.items(owner, batch)[0]
    owner.ingest(Export(run, "fit"), synthetic_fit(start, distance, speed, **data))
    state = imports.process(owner, item)
    if state == "identity_review":
        state = imports.process(owner, item, new=target is None, target=target)
    if target is not None:
        assert state == "revision_review"
        imports.approve(owner, item, 1)
        return target
    assert state == "new_recording"
    with owner.read() as db:
        return db.execute(
            """
            SELECT r.activity_id FROM metron.metron.import_item
            JOIN metron.metron.processing_run USING(processing_id)
            JOIN metron.metron.source_revision r USING(revision_id) WHERE item_id=?
        """,
            [item],
        ).fetchall()[0][0]


def approve(api, day, **overrides):
    values = dict(
        effective_day=day,
        track="pace",
        lt1=360,
        lt2=300,
        near_lt2=[290, 310],
        source="field",
        reason="Synthetic trial",
        expected_revision=0,
    )
    return api.post(ZONES + "/approve", json={**values, **overrides})


def test_approve_compare_period_switch_selection_and_restore(tmp_path, monkeypatch):
    initialise()
    with closing(Database.start()) as owner:
        one = import_record(owner, 1_000_000_000, 15, 3.5)
        two = import_record(owner, 1_000_000_000 + 86_400, 18, 4.5)
    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1") as api:
        earlier = api.get(f"{ROOT}/activities/{one}").json()["recording"]["local_date"]
        later = api.get(f"{ROOT}/activities/{two}").json()["recording"]["local_date"]
        path = f"{ROOT}/activities/{one}/intensity"
        params = {"as_of": later, "timezone": "Europe/London", "selection": 1}
        before = api.get(path, params=params).json()
        assert before["active_seconds"] == 4 and before["elapsed_seconds"] == 6
        assert before["hr"]["usable_seconds"] == 4 and before["hr"]["domains_seconds"] is None
        assert before["marathon"]["seconds"] is None
        assert approve(api, earlier, lt1=250).status_code == 422
        assert approve(api, earlier, near_lt2=[310, 320]).status_code == 422
        first = approve(api, earlier).json()
        assert first["revision"] == 1 and approve(api, earlier).json() == first
        assert approve(api, earlier, lt1=355).status_code == 409
        assert approve(api, earlier, expected_revision=1, lt1=355).status_code == 409
        assert (
            approve(api, earlier, expected_revision=1, supersedes=1, lt1=355).json()["revision"]
            == 2
        )
        assert (
            approve(api, later, expected_revision=2, lt1=300, lt2=250, near_lt2=None).json()[
                "revision"
            ]
            == 3
        )
        assert (
            approve(api, earlier, track="hr", lt1=145, lt2=160, near_lt2=None).json()["revision"]
            == 1
        )
        assert (
            approve(
                api,
                earlier,
                track="marathon",
                lt1=None,
                lt2=None,
                near_lt2=None,
                marathon=[270, 300],
            ).json()["revision"]
            == 1
        )

        historical = api.get(path, params=params).json()
        current = api.get(path, params={**params, "current": True}).json()
        assert historical["sources"][0]["pace_revision"] == 2
        assert historical["pace"]["domains_seconds"] == [0, 0, 4]
        assert historical["marathon"]["seconds"] == 4
        assert current["sources"][0]["pace_revision"] == 3
        assert current["pace"]["domains_seconds"] == [0, 4, 0]

        period = api.get(
            ROOT + "/training/intensity",
            params={
                "as_of": later,
                "timezone": "Europe/London",
                "method": "month",
            },
        ).json()
        assert len(period["sources"]) == 2 and period["discovery"]["checked"] == 0
        assert period["active_seconds"] == 8 and period["hr"]["domains_seconds"] == [0, 8, 0]
        assert period["pace"]["domains_seconds"] == [0, 0, 8]
        assert period["marathon"] == {"seconds": 4, "eligible_seconds": 8, "share": 0.5}
        assert period["pace"]["domain_shares"] == [0, 0, 1]
        assert {item["pace_revision"] for item in period["sources"]} == {2, 3}

        owner = app.state.database
        import_record(owner, 1_000_000_000, 17, 2, target=one)
        assert api.get(path, params=params).status_code == 409
        changed = api.get(path, params={**params, "selection": 2}).json()
        assert changed["pace"]["domains_seconds"] == [4, 0, 0]
        assert changed["sources"][0]["pace_revision"] == 2
        history = api.get(ZONES).json()

    assert not verify()
    target = tmp_path / "restored"
    backup.restore(backup.backup(), target)
    monkeypatch.setenv("METRON_DATA_DIR", str(target))
    assert not verify()
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        assert api.get(ZONES).json() == history
        assert api.get(path, params={**params, "selection": 2}).json() == changed


@pytest.mark.parametrize(
    ("overrides", "good"),
    [
        ({"evidence": " "}, False),
        ({"lt1": True}, False),
        ({"lt2": 0}, False),
        ({"near_lt1": [360, 360]}, False),
        ({"near_lt1": [350, 365]}, True),
        ({"track": "marathon", "marathon": [270, 280]}, False),
    ],
)
def test_zone_input_contract(overrides, good):
    initialise()
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        response = approve(api, "2024-04-01", **overrides)
        assert response.status_code == (200 if good else 422)
        assert len(api.get(ZONES).json()) == int(good)
