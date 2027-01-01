from contextlib import closing
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from tests.integration.test_intensity import import_record

from metron.api.main import create_app
from metron.persistence import backup
from metron.persistence.database import Database
from metron.persistence.store import initialise

PATH = "/api/v1/assessments"


@pytest.fixture
def fixtures():
    initialise()
    with closing(Database.start()) as owner:
        recording = import_record(owner, 1_000_000_000, 24, 4)
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        yield api, recording


def observation(metric, unit, value, source="lab_reported", **extras):
    return dict(metric=metric, unit=unit, value=value, source=source, **extras)


def record(family, **overrides):
    return (
        dict(
            name=f"Fixture {family}",
            day="2026-01-14",
            family=family,
            protocol="Fixture protocol",
            protocol_version="1",
            conditions="Indoor",
            expected_revision=0,
        )
        | overrides
    )


def save(api, payload, uid=None, status=200):
    uid = uid or uuid4()
    response = api.put(f"{PATH}/{uid}", json=payload)
    assert response.status_code == status, response.text
    return response.json()


def test_standalone_measurements_comparison_revision_and_restore(fixtures, tmp_path, monkeypatch):
    api, _ = fixtures
    templates = api.get(f"{PATH}/templates").json()
    assert len(templates["templates"]) == 7
    first = save(
        api,
        record(
            "lactate",
            stages=[
                dict(label="One", observations=[observation("pace", "km/h", 15)]),
                dict(
                    label="Two",
                    observations=[observation("lactate", "mmol/L", 3.1, sample_offset_s=20)],
                ),
                dict(label="Missed sample"),
            ],
        ),
    )
    second_payload = record(
        "lactate",
        stages=[
            dict(label="One", observations=[observation("pace", "min/km", 4)]),
            dict(
                label="Two",
                observations=[observation("lactate", "mmol/L", 4.1, sample_offset_s=45)],
            ),
        ],
    )
    second = save(api, second_payload)
    third = save(
        api,
        record(
            "vo2max",
            observations=[
                observation("vo2max", "mL/kg/min", 58),
                observation("vo2max", "mL/kg/min", 54, "garmin_reported", observed_on="2026-01-01"),
                observation("vo2max", "L/min", 3.5),
            ],
        ),
    )
    pairs = {
        "first": {"id": first["assessment_id"], "revision": 1},
        "second": {"id": second["assessment_id"], "revision": 1},
    }
    comparison = api.post(f"{PATH}/comparison", json=pairs).json()
    pace, lactate = comparison["rows"]
    assert pace["first"][0]["value"] == pace["second"][0]["value"] == 240
    assert pace["first"][0]["original_unit"] == "km/h"
    assert lactate["second"][0]["sample_offset_s"] == 45
    assert len(comparison["qualifications"]) == 2
    corrected = save(
        api,
        dict(second_payload, expected_revision=1, protocol_version="2"),
        second["assessment_id"],
    )
    assert corrected["revision"] == 2
    assert (
        save(
            api,
            dict(second_payload, expected_revision=1, protocol_version="2"),
            second["assessment_id"],
        )
        == corrected
    )
    save(api, dict(second_payload, name="Stale edit"), second["assessment_id"], status=409)
    earlier = api.get(f"{PATH}/{second['assessment_id']}/history?before=2").json()
    assert earlier["items"] == [second]
    page = api.get(PATH, params={"scope": "standalone", "family": "vo2max"}).json()
    assert page["items"] == [third]
    assert {o["source"] for o in third["observations"]} == {"lab_reported", "garmin_reported"}

    api.app.state.database.close()
    restored = tmp_path / "assessment-restore"
    backup.restore(backup.backup(), restored)
    monkeypatch.setenv("METRON_DATA_DIR", str(restored))
    with TestClient(create_app(), base_url="http://127.0.0.1") as reopened:
        assert reopened.get(f"{PATH}/{second['assessment_id']}/history").json()["items"] == [
            corrected,
            second,
        ]


def test_link_fit_segment_and_timed_result_then_reselect(fixtures):
    api, activity = fixtures
    initial = api.get(f"/api/v1/activities/{activity}").json()
    linked = {"id": str(activity), "revision": initial["recording"]["selection"]}
    result = api.put(
        f"/api/v1/performance/results/{uuid4()}",
        json=dict(
            event_day="2026-01-14",
            event_name="Timed effort",
            kind="trial",
            timing="self_timed",
            distance_mm=5_000_000,
            finish_ms=1_200_000,
            expected_revision=0,
        ),
    ).json()
    payload = record(
        "field_threshold",
        recording=linked,
        race={"id": result["result_id"], "revision": 1},
        bounds={"start_s": 4, "end_s": 6},
    )
    saved = save(api, payload)
    assert saved["recording_evidence"]["observations"]
    assert all(o["source"] == "recording" for o in saved["recording_evidence"]["observations"])
    assert any(
        o["metric"] == "active" and o["value"] == 2
        for o in saved["recording_evidence"]["observations"]
    )
    assert saved["race_evidence"]["result_id"] == result["result_id"]
    assert api.get(PATH, params={"scope": "linked"}).json()["items"] == [saved]
    assert api.get(PATH, params={"scope": "standalone"}).json()["items"] == []
    assert api.get("/api/v1/performance/results").json()["items"] == [result]
    save(api, dict(payload, bounds={"start_s": 4, "end_s": 100000}), status=422)

    import_record(api.app.state.database, 1_000_000_000, 30, 5, target=activity)
    saved_again = save(
        api, dict(payload, expected_revision=1, notes="Same pinned segment"), saved["assessment_id"]
    )
    assert saved_again["recording_evidence"] == saved["recording_evidence"]
    assert saved_again["recording"]["revision"] == 1
    save(
        api,
        dict(payload, expected_revision=2, bounds={"start_s": 0, "end_s": 2}),
        saved["assessment_id"],
        status=409,
    )
    new_link = {"id": str(activity), "revision": 2}
    revised = save(
        api, dict(payload, expected_revision=2, recording=new_link), saved["assessment_id"]
    )
    assert revised["revision"] == 3 and revised["recording"]["revision"] == 2


@pytest.mark.parametrize(
    ("extra", "failure"),
    [
        ({"family": "unknown"}, "literal_error"),
        ({"observations": [observation("pace", "bpm", 4)]}, "assessment_invalid_unit"),
        ({"observations": [observation("pace", "km/h", 0)]}, "assessment_positive_measurement"),
        (
            {"observations": [observation("vo2max", "mL/kg/min", 58, "recording")]},
            "assessment_recording_source_is_derived",
        ),
        (
            {
                "stages": [
                    {"label": "A", "bounds": {"start_s": 2, "end_s": 4}},
                    {"label": "B", "bounds": {"start_s": 3, "end_s": 5}},
                ]
            },
            "assessment_stage_overlap",
        ),
        ({"bounds": {"start_s": 0, "end_s": 3}}, "assessment_segment_requires_recording"),
    ],
)
def test_invalid_assessment_does_not_create_revision(fixtures, extra, failure):
    api, _ = fixtures
    errors = save(api, record("efficiency") | extra, status=422)
    assert failure in str(errors)
    assert api.get(PATH).json()["items"] == []
