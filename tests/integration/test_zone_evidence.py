from contextlib import closing
from uuid import uuid4

from fastapi.testclient import TestClient
from tests.integration.test_intensity import import_record

from metron.api.main import create_app
from metron.persistence.database import Database
from metron.persistence.store import initialise


def test_review_and_explicitly_confirm_a_race_recording():
    initialise()
    with closing(Database.start()) as owner:
        activity = import_record(owner, 1_000_000_000, 15, 3.5)
    base = "/api/v1"
    review = base + "/training/zones/suggestions"
    identifier = uuid4()
    path = f"{base}/performance/results/{identifier}"
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        day = api.get(f"{base}/activities/{activity}").json()["recording"]["local_date"]
        params = {"as_of": day, "timezone": "UTC"}
        result = api.put(
            path,
            json={
                "expected_revision": 0,
                "kind": "race",
                "event_name": "Fixture race",
                "event_day": day,
                "distance_mm": 15_000,
                "finish_ms": 6000,
                "timing": "chip",
                "notes": "Preserve race notes",
            },
        ).json()
        reply = api.get(review, params=params)
        assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
        content = reply.json()
        assert content["examined"] == 1 and content["qualifying"] == 0
        assert content["excluded"] == {"short_or_unknown_timer_summary": 1}
        assert len(content["boundaries"]) == 4 and all(
            x["range"] is None for x in content["boundaries"]
        )
        (race,) = content["races"]
        assert race["linked"] is None and race["candidates"][0]["id"] == str(activity)
        assert api.get(path + "/history").json()["items"] == [result]
        approve = f"{review}/{identifier}/confirm-recording"
        link = {"activity_id": str(activity), "selection": 1, "expected_revision": 1}
        assert api.post(approve, json={**link, "selection": 2}).status_code == 409
        saved = api.post(approve, json=link).json()
        assert saved["revision"] == 2 and saved["activity_id"] == str(activity)
        assert saved["finish_ms"] == 6000 and saved["notes"] == result["notes"]
        assert api.post(approve, json=link).json() == saved
        assert api.get(path + "/history").json()["items"] == [saved, result]
        linked = api.get(review, params=params).json()["races"][0]
        assert linked["linked"]["id"] == str(activity) and linked["candidates"] == []
        assert api.get(base + "/training/zones").json() == []
        empty = api.get(review, params={**params, "as_of": "0001-01-08"})
        assert empty.status_code == 200 and empty.json()["first"] == "0001-01-01"
        assert empty.json()["examined"] == 0 and empty.json()["races"] == []
