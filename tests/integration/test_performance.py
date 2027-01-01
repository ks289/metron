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
    five = report["rows"][2]
    assert five["actual_s"] == 1170
    assert five["target_s"] == pytest.approx(1126.04386660118)
    assert five["deficit"] == pytest.approx(8.791226679763)
    assert five["actual_gap"] is None and five["gap_difference"] is None
    assert report["rows"][4]["reference_s"] == 5161.5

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


def test_review_and_knowledge_cutoff(performance_api):
    api, activity, _ = performance_api
    url = f"{RESULTS}/{uuid4()}"
    first = write(api, url).json()
    review = dict(execution=4, effort="Hard", tags=["Windy", "Hilly"], relevance="Representative")
    second = write(api, url, 1, **review).json()
    assert second["revision"] == 2 and second["tags"] == review["tags"]
    assert write(api, url, 2, execution=6).status_code == 422
    ladder = ROOT + "/ladder"

    def row(**params):
        return api.get(ladder, params={"through": "2026-04-04", **params}).json()["rows"][2]

    assert row()["selected"] == second
    assert row(known_at=first["saved_at"])["best"] == first
    assert row(known_at=first["saved_at"])["selected"] is None
    write(api, url, 2, event_day="2026-04-05")
    assert row()["best"] is None
    assert row(through="2026-04-05")["best"]["revision"] == 3


def test_candidate_requires_confirmation_and_dismissal_is_reversible(performance_api):
    api, activity, _ = performance_api
    uri = "/api/v1/activities/" + activity
    assert api.put(
        uri + "/annotation", json=dict(expected_revision=0, purpose="Race", note=None, rpe=None)
    ).is_success
    discovery = ROOT + "/discovery"

    def suggestions():
        return [item for item in api.get(discovery).json() if item["activity_id"] == activity]

    [candidate] = suggestions()
    assert not candidate["dismissed"] and api.get(RESULTS).json()["items"] == []
    for value in (True, True, False):
        assert api.put(discovery + "/" + activity, params={"dismissed": value}).json() is value
        assert suggestions()[0]["dismissed"] is value
    path = f"{RESULTS}/{uuid4()}"
    fields = dict(event_day=candidate["day"], distance_mm=round(candidate["distance_m"] * 1000))
    result = write(api, path, **fields).json()
    assert suggestions()[0]["matches"] == [result]
    assert write(api, path, 1, activity_id=activity, **fields).is_success
    assert not suggestions()


def test_ladder_includes_older_results_outside_list_and_resolves_same_day_bests(performance_api):
    api, _, _ = performance_api
    with api.app.state.database.write() as db:
        db.execute("""INSERT INTO metron.metron.performance_result
        SELECT uuid() FROM range(202)""")
        db.execute("""INSERT INTO metron.metron.performance_revision
        (result_id,revision,saved_at,event_day,event_name,kind,distance_mm,finish_ms,timing)
        SELECT result_id,1,now(),IF(i<3,DATE '2024-01-01',DATE '2026-01-01'),
        'Fixture','race',5000000,1100000+i,'gun'
        FROM (SELECT result_id,row_number() OVER (ORDER BY result_id) i
              FROM metron.metron.performance_result)""")
    assert api.get(RESULTS).json()["truncated"]
    report = api.get(ROOT + "/ladder?through=2026-12-31").json()
    row = report["rows"][2]
    assert row["best"]["finish_ms"] == 1100001
    assert len(row["history"]) == 202
    assert sum(point["personal_best"] for point in row["history"]) == 1
    assert api.get(ROOT + "/ladder?through=0001-01-01").json()["anchors"] == []
    assert api.put(f"{ROOT}/discovery/{uuid4()}?dismissed=true").status_code == 404


def test_preserve_baseline_and_explicit_outcome_through_backup(
    performance_api, monkeypatch, tmp_path
):
    from datetime import UTC, datetime, timedelta

    from metron.api import baselines
    from metron.persistence import backup

    api, _, _ = performance_api
    comparison_path = ROOT + "/baselines"
    snapshot_path = f"{comparison_path}/{uuid4()}"
    source_path = f"{RESULTS}/{uuid4()}"
    planned = dict(
        event_day="2026-07-18", distance_mm=5_000_000, goal_ms=1_140_000, timezone="Europe/London"
    )
    instant = datetime(2026, 7, 10, 22, 45, tzinfo=UTC)
    monkeypatch.setattr(baselines, "clock", lambda: instant)
    for invalid in (
        dict(planned, event_day="2026-07-10"),
        dict(planned, timezone="Invalid/Timezone"),
        dict(planned, distance_mm=16093440),
    ):
        assert api.put(snapshot_path, json=invalid).status_code == 422
    assert api.get(comparison_path).json()["items"] == []
    source = write(api, source_path, effort="Maximal", relevance="Representative").json()
    # The snapshot clock controls knowledge as well as local event dates.
    instant = max(datetime.fromisoformat(source["saved_at"]), instant)
    next_day = (instant.date() + timedelta(days=8)).isoformat()
    planned["event_day"] = next_day

    created = api.put(snapshot_path, json=planned)
    assert created.status_code == 200
    initial = created.json()
    assert initial["saved_day"] < initial["event_day"]
    assert {entry["kind"] for entry in initial["baselines"]} == {
        "exact_distance",
        "fixed_reference",
    }
    assert all(entry["source"]["revision"] == 1 for entry in initial["baselines"])
    assert api.put(snapshot_path, json=planned).json() == initial
    assert api.put(snapshot_path, json=dict(planned, goal_ms=None)).status_code == 409

    outcome_path = f"{RESULTS}/{uuid4()}"
    outcome = write(
        api,
        outcome_path,
        event_day=next_day,
        finish_ms=1_180_123,
        effort="Controlled",
        relevance="Context only",
    ).json()
    link_path = snapshot_path + "/outcome"
    link = dict(result_id=outcome["result_id"], result_revision=1, expected_revision=0)
    assert api.put(link_path, json=link).status_code == 422
    instant = datetime.fromisoformat(next_day).replace(tzinfo=UTC) + timedelta(hours=16)
    source_edit = write(
        api, source_path, 1, effort="Maximal", relevance="Representative", finish_ms=1_120_000
    )
    assert source_edit.status_code == 200
    assert api.get(comparison_path).json()["items"] == [initial]

    compared = api.put(link_path, json=link).json()
    [first] = compared["comparisons"]
    assert first["result"]["effort"] == "Controlled"
    assert first["result"]["relevance"] == "Context only"
    for error in first["errors"]:
        assert error["signed_s"] == pytest.approx(10)
        assert error["absolute_s"] == pytest.approx(10)
        assert error["signed_s_km"] == pytest.approx(2)
    assert api.put(link_path, json=link).json() == compared
    write(
        api,
        outcome_path,
        1,
        event_day=next_day,
        finish_ms=1_150_123,
        effort="Maximal",
        relevance="Representative",
    )
    assert api.get(comparison_path).json()["items"] == [compared]
    assert api.put(link_path, json=dict(link, result_revision=2)).status_code == 409
    updated = api.put(link_path, json=dict(link, result_revision=2, expected_revision=1)).json()
    assert updated["baselines"] == initial["baselines"]
    assert [c["result"]["revision"] for c in updated["comparisons"]] == [2, 1]
    for error in updated["comparisons"][0]["errors"]:
        assert error["signed_s"] == pytest.approx(-20)
        assert error["absolute_s"] == pytest.approx(20)

    owner = api.app.state.database
    owner.close()
    restored = tmp_path / "baseline-restore"
    backup.restore(backup.backup(), restored)
    monkeypatch.setenv("METRON_DATA_DIR", str(restored))
    with TestClient(create_app(), base_url="http://127.0.0.1") as reloaded:
        assert reloaded.get(comparison_path).json()["items"] == [updated]
