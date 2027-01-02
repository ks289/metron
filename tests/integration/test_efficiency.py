from contextlib import closing
from io import BytesIO
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from garmin_fit_sdk import Encoder

from metron.api.main import create_app
from metron.persistence import imports, store
from metron.persistence.database import Database
from metron.persistence.manifest import Export

BASE = "/api/v1/training/aerobic-efficiency"


def steady():
    encoder = Encoder()
    start = 1_000_000_000
    length = 3600
    encoder.write_mesg(
        dict(
            mesg_num=18,
            sport="running",
            sub_sport="street",
            start_time=start,
            total_distance=12000,
            total_elapsed_time=length,
            total_timer_time=length,
            avg_heart_rate=147,
        )
    )
    encoder.write_mesg(dict(mesg_num=21, timestamp=start, event="timer", event_type="start"))
    for t in range(length + 1):
        encoder.write_mesg(
            dict(
                mesg_num=20,
                timestamp=start + t,
                heart_rate=145 if t < 2250 else 151,
                distance=t * 10 / 3,
                altitude=10,
                enhanced_speed=10 / 3,
            )
        )
    encoder.write_mesg(
        dict(mesg_num=21, timestamp=start + length, event="timer", event_type="stop")
    )
    encoder.write_mesg(dict(mesg_num=34, timestamp=start + length, local_timestamp=start + length))
    return BytesIO(encoder.close())


def test_training_views_share_linked_garmin_evidence_and_invalidate_review():
    store.initialise()
    with closing(Database.start()) as owner:
        batch = imports.begin(owner, 1)
        item, _, run, *_ = imports.items(owner, batch)[0]
        owner.ingest(Export(run, "fit"), steady())
        assert imports.process(owner, item) == "new_recording"
        with owner.read() as db:
            [(activity,)] = db.execute("SELECT activity_id FROM metron.metron.activity").fetchall()
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        detail = api.get(f"/api/v1/activities/{activity}").json()
        params = {"through": detail["recording"]["local_date"], "timezone": "UTC", "days": "56"}
        annotation = {
            "expected_revision": 0,
            "purpose": "Long run",
            "rpe": 4,
            "note": "Fixture fuelling note",
        }
        assert (
            api.put(f"/api/v1/activities/{activity}/annotation", json=annotation).status_code == 200
        )

        response = api.get(BASE, params=params)
        assert response.status_code == 200, response.text
        [point] = response.json()["recent"]
        assert point["session_id"] == str(activity)
        assert point["window"]["first"] == 900 and point["window"]["paired_s"] == 1200
        assert api.get(BASE, params={**params, "environment": "treadmill"}).json()["recent"] == []
        progress = api.get(BASE, params={**params, "view": "progress"}).json()["progress"]
        assert progress["efficiency"]["baseline"] is None
        assert progress["efficiency"]["samples"][0]["id"] == str(activity)
        for series in ("efficiency", "durability"):
            [sample] = progress[series]["samples"]
            assert sample["distance_m"] == 12000 and sample["avg_hr_bpm"] == 147
        assert progress["minimum_runs"] == 2 and progress["rolling_days"] == 42
        [duration_band] = progress["duration_bands"]
        chosen = api.get(
            BASE, params={**params, "view": "progress", "duration": duration_band["first"]}
        ).json()["progress"]
        assert chosen["durability"]["band"][0] == duration_band["first"]
        assert (
            api.get(BASE, params={**params, "view": "progress", "duration": 65}).status_code == 422
        )

        query = {**params, "view": "durability"}
        [run] = api.get(BASE, params=query).json()["runs"]
        assert run["drift"]["percent"] > 0
        assert run["late_elapsed_s"] == 3600
        trace = api.get(f"{BASE}/{activity}/trace", params={"recording": str(activity)}).json()
        assert trace["rpe"] == 4 and trace["note"] == "Fixture fuelling note"
        assert any(p["hr"] == 151 for p in trace["windows"])
        assert (
            api.get(f"{BASE}/{UUID(int=23)}/trace", params={"recording": str(activity)}).status_code
            == 404
        )
        assert api.get(BASE, params={**params, "timezone": "invalid"}).status_code == 422

        assert (
            api.put(
                f"/api/v1/activities/{activity}/long-run",
                json={
                    "include": False,
                    "expected_revision": 0,
                },
            ).status_code
            == 200
        )
        assert api.get(BASE, params=query).json()["runs"] == []
        assert (
            api.put(
                f"/api/v1/activities/{activity}/long-run",
                json={
                    "include": True,
                    "expected_revision": 1,
                },
            ).status_code
            == 200
        )
        assert len(api.get(BASE, params=query).json()["runs"]) == 1
        race = api.put(
            f"/api/v1/performance/results/{uuid4()}",
            json={
                "expected_revision": 0,
                "event_day": params["through"],
                "event_name": "Fixture event",
                "kind": "race",
                "timing": "chip",
                "distance_mm": 10_000_000,
                "finish_ms": 3_600_000,
                "activity_id": str(activity),
            },
        )
        assert race.status_code == 200
        assert api.get(BASE, params=query).json()["runs"] == []
        updated = api.get(BASE, params={**params, "view": "progress"}).json()["progress"]
        assert updated["efficiency"]["samples"] == updated["durability"]["samples"] == []
