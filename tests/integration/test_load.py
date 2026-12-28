from contextlib import closing
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from tests.integration.test_intensity import import_record

from metron.api.main import create_app
from metron.persistence.database import Database
from metron.persistence.store import initialise

ROOT = "/api/v1"


def test_load_uses_treadmill_rating_once_and_approved_profile_by_recording_date():
    initialise()
    start = 1_000_000_000
    with closing(Database.start()) as owner:
        warm = import_record(owner, start, 2000, 3, elapsed=720, rpe=20)
        treadmill = import_record(
            owner, start + 900, 8000, 4, elapsed=2160, subtype="treadmill", rpe=70
        )
        cool = import_record(owner, start + 3300, 2000, 3, elapsed=720, rpe=30)
        single = import_record(owner, start + 86400, 15, 3.5, rpe=50)
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        day = date.fromisoformat(
            api.get(f"{ROOT}/activities/{single}").json()["recording"]["local_date"]
        )
        calendar = f"{ROOT}/training/load"
        session = f"{ROOT}/activities/{treadmill}/load"
        params = {"as_of": str(day), "timezone": "UTC", "method": "week"}
        first = api.get(calendar, params=params).json()
        group = api.get(session, params={"scope": "session"}).json()
        assert group["rpe"]["value"] == pytest.approx(3594 / 60 * 7)
        assert group["external"]["distance"]["value"] == 12000
        assert sum(d["rpe"]["value"] or 0 for d in first["days"]) == first["rpe"]["value"]
        assert first["rpe"]["value"] == pytest.approx(group["rpe"]["value"] + 4 / 60 * 5)
        assert first["trimp"]["value"] is None and first["trimp"]["covered_s"] > 0
        assert {part["rpe"]["rating"] for part in group["recordings"]} == {7}
        assert {part["rating_activity_id"] for part in group["recordings"]} == {str(treadmill)}
        assert {part["activity_id"] for part in group["recordings"]} == {
            str(warm),
            str(cool),
            str(treadmill),
        }

        profile = dict(
            expected_revision=0,
            effective_day=str(day),
            resting_bpm=50,
            maximum_bpm=190,
            coefficients="banister_women",
            resting_source="fixture",
            maximum_source="fixture",
        )
        assert (
            api.post(calendar + "/profiles", json={**profile, "maximum_bpm": 50}).status_code == 422
        )
        assert api.post(calendar + "/profiles", json=profile).status_code == 200
        assert api.post(calendar + "/profiles", json=profile).status_code == 409
        result = api.get(calendar, params=params).json()
        (known,) = [p for p in result["recordings"] if p["trimp"]["profile_revision"] is not None]
        assert known["activity_id"] == str(single)
        assert known["trimp"]["value"] > 0 and not result["trimp"]["complete"]
        assert result["profiles"][0]["revision"] == 1
        peaks = api.get(calendar + "/peak-evidence", params={"as_of": str(day)}).json()
        assert [band["window_s"] for band in peaks] == [15, 30, 60]

        override = {"expected_revision": 0, "rpe": 6, "purpose": "Tempo", "note": None}
        assert (
            api.put(f"{ROOT}/activities/{treadmill}/annotation", json=override).status_code == 200
        )
        changed = api.get(session, params={"scope": "session"}).json()
        assert changed["rpe"]["value"] == pytest.approx(3594 / 60 * 6)
        grouped_calendar = api.get(calendar, params=params).json()
        tempo, unspecified = grouped_calendar["purposes"]
        assert (tempo["purpose"], unspecified["purpose"]) == ("Tempo", "Unspecified")
        assert tempo["rpe"]["value"] == changed["rpe"]["value"] and tempo["rpe"]["eligible"] == 3
        assert tempo["trimp"]["value"] is None
        assert unspecified["trimp"]["value"] == grouped_calendar["trimp"]["value"]
        assert sum(p["rpe"]["value"] for p in grouped_calendar["purposes"]) == pytest.approx(
            grouped_calendar["rpe"]["value"]
        )
        assert (
            api.put(
                f"{ROOT}/sessions/{treadmill}", json={"expected_revision": 0, "members": []}
            ).status_code
            == 200
        )
        standalone = api.get(calendar, params=params).json()
        assert standalone["rpe"]["value"] == pytest.approx(
            (718 * 2 + 2158 * 6 + 718 * 3 + 4 * 5) / 60
        )
        assert standalone["external"] == result["external"]
        empty = api.get(calendar, params={**params, "as_of": str(day - timedelta(days=20))}).json()
        assert empty["rpe"]["value"] is None and empty["rpe"]["eligible"] == 0
