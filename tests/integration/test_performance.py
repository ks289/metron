from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from tests.integration.test_backfill import feed as feed
from tests.integration.test_full_history import plan as plan
from tests.integration.test_sync import ready as ready
from tests.integration.test_sync import start

from metron.api.main import create_app
from metron.persistence import garmin, sync

ROOT = "/api/v1/performance"
RESULTS = ROOT + "/results"
FIELDS = dict(
    event_name="  Synthetic road race  ",
    event_day="2026-04-04",
    kind="race",
    timing="chip",
    distance_mm=5_000_000,
    finish_ms=1_170_123,
    other_official_ms=1_184_000,
    reference="Example official result",
)


@pytest.fixture
def performance_api(ready):
    owner, feed = ready
    with owner.read() as db:
        [(activity,)] = db.execute(
            "SELECT activity_id FROM metron.metron.activity ORDER BY activity_id LIMIT 1"
        ).fetchall()
    owner.close()
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        yield api, str(activity), feed


def write(api, path, expected=0, **changes):
    return api.put(path, json={**FIELDS, "expected_revision": expected, **changes})


def test_capture_correct_compare_and_keep_activity_context(performance_api):
    api, activity, feed = performance_api
    recording = "/api/v1/activities/" + activity
    initial = api.get(recording).json()
    path = f"{RESULTS}/{uuid4()}"
    response = write(api, path, activity_id=activity)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    first = response.json()
    assert first["event_name"] == "Synthetic road race" and first["revision"] == 1
    assert first["finish_ms"] == 1_170_123 and first["other_official_ms"] == 1_184_000
    assert api.get(recording).json() == initial
    assert write(api, path, activity_id=activity).json() == first
    second = write(api, path, 1, activity_id=activity, finish_ms=1_170_000).json()
    assert second["revision"] == 2
    assert write(api, path, 1, activity_id=activity, finish_ms=1_170_000).json() == second
    conflict = write(api, path, 1, conditions="Windy")
    assert conflict.status_code == 409 and conflict.json()["current"] == second
    assert api.get(path + "/history?limit=1").json() == {"items": [second], "next_before": 2}
    assert api.get(path + "/history?before=2").json() == {"items": [first], "next_before": None}

    trial = write(
        api,
        f"{RESULTS}/{uuid4()}",
        kind="trial",
        timing="self_timed",
        distance_mm=21_097_500,
        finish_ms=5_161_500,
        other_official_ms=None,
    ).json()
    assert trial["activity_id"] is None
    assert {result["result_id"] for result in api.get(RESULTS).json()["items"]} == {
        first["result_id"],
        trial["result_id"],
    }
    report = api.post(
        ROOT + "/comparison",
        json={
            "anchor_id": trial["result_id"],
            "actual_ids": [first["result_id"]],
            "target": {"distance_mm": 42_195_000, "finish_ms": 10_800_000},
        },
    ).json()
    assert report["version"] == "riegel-fixed-v1" and report["exponent"] == 1.06
    assert report["anchor"] == trial and report["actuals"] == [second]
    five = report["rows"][1]
    assert five["actual_s"] == 1170
    assert five["target_s"] == pytest.approx(1126.04386660118)
    assert five["deficit"] == pytest.approx(8.791226679763)
    assert five["actual_gap"] is None and five["gap_difference"] is None
    assert report["rows"][3]["reference_s"] == 5161.5

    owner = api.app.state.database
    feed["change"] = {"description": "Updated recording"}
    sync.execute(owner, start(owner))
    with owner.read() as db:
        pending = db.execute(
            "SELECT item_id FROM metron.metron.api_item WHERE state='revision_review' LIMIT 1"
        ).fetchone()
    garmin.approve(owner, pending[0], 1)
    assert api.get(path + "/history").json()["items"] == [second, first]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"distance_mm": True}, 422),
        ({"finish_ms": 0}, 422),
        ({"kind": "training"}, 422),
        ({"timing": "self_timed"}, 422),
        ({"event_name": " "}, 422),
        ({"activity_id": str(uuid4())}, 422),
        ({"expected_revision": 1}, 404),
    ],
    ids=[
        "bool-distance",
        "zero-finish",
        "invalid-kind",
        "alternate-on-trial",
        "blank-name",
        "missing-recording",
        "missing-result",
    ],
)
def test_rejected_save_leaves_no_identity(performance_api, changes, expected):
    api, _, _ = performance_api
    path = f"{RESULTS}/{uuid4()}"
    assert api.put(path, json={**FIELDS, "expected_revision": 0, **changes}).status_code == expected
    assert api.get(path + "/history").status_code == 404
    assert api.get(RESULTS).json() == {"items": [], "truncated": False}


def test_comparison_requires_known_timing_and_explicit_ladder_inputs(performance_api):
    api, _, _ = performance_api
    unknown = write(api, f"{RESULTS}/{uuid4()}", timing="unknown", other_official_ms=None).json()
    valid = write(api, f"{RESULTS}/{uuid4()}").json()
    custom = write(api, f"{RESULTS}/{uuid4()}", distance_mm=15_000_000).json()
    for body, code in [
        ({"anchor_id": unknown["result_id"]}, "unknown_timing"),
        ({"actual_ids": [unknown["result_id"]]}, "unknown_timing"),
        ({"actual_ids": [valid["result_id"]] * 2}, "invalid_actual_ladder"),
        ({"actual_ids": [custom["result_id"]]}, "invalid_actual_ladder"),
        (
            {"target": {"distance_mm": 15_000_000, "finish_ms": 3_000_000}},
            "invalid_target_distance",
        ),
        ({"anchor_id": str(uuid4())}, "unknown_result"),
    ]:
        response = api.post(ROOT + "/comparison", json={"actual_ids": [], **body})
        assert response.json().get("detail") == code
    assert (
        api.post(
            ROOT + "/comparison", json={"actual_ids": [], "anchor_id": custom["result_id"]}
        ).status_code
        == 200
    )
