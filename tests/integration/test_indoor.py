from contextlib import closing

from fastapi.testclient import TestClient
from tests.integration.test_intensity import import_record

from metron.api.main import create_app
from metron.persistence import backup
from metron.persistence.database import Database
from metron.persistence.store import initialise


def test_indoor_approval_backup_and_reselection(tmp_path, monkeypatch):
    initialise()
    start = 1_000_000_000
    with closing(Database.start()) as owner:
        laps = [(150, 60, "recovery") if i % 2 else (800, 180, "active") for i in range(5)]
        uid = import_record(
            owner, start, 2800, 4, elapsed=662, subtype="treadmill", rpe=70, laps=laps
        )
    base = f"/api/v1/activities/{uid}"
    url = base + "/indoor-pace"

    def client():
        return TestClient(create_app(), base_url="http://127.0.0.1")

    with client() as api:
        assert api.get(base).json()["treadmill"]
        assert (
            api.get(
                "/api/v1/activities/00000000-0000-0000-0000-000000000000/indoor-pace"
            ).status_code
            == 404
        )
        assert (
            api.put(
                base + "/annotation",
                json={"expected_revision": 0, "purpose": "Intervals", "rpe": 7, "note": None},
            ).status_code
            == 200
        )
        original = api.get(url).json()
        assert [r["seq"] for r in original["reps"]] == [0, 2, 4]
        edit = {k: original[k] for k in ("selection", "processing", "revision")}
        for invalid in ({"1": 210}, {"0": 0}, {"2": True}):
            assert api.put(url, json=dict(edit, paces=invalid)).status_code == 422
        edit["paces"] = {"2": 210}
        saved = api.put(url, json=edit).json()
        assert saved == dict(original, revision=1, paces=edit["paces"])
        assert api.put(url, json=edit).status_code == 409
        assert api.put(url, json=dict(edit, revision=1)).json() == saved
        work = api.get(base + "/similar-workouts").json()["anchor"]["execution"]
        assert round(work["pace_s_km"], 3) == round(540000 / (1600 + 180000 / 210), 3)
        assert work["rpe"] == 7 and work["hr"] == 160

        edit.update(revision=1, paces={})
        assert api.put(url, json=edit).json() == dict(original, revision=2)
        edit.update(revision=2, paces={"0": 210, "2": 210, "4": 210})
        assert api.put(url, json=edit).json()["revision"] == 3
        rows = api.get("/api/v1/performance/shape?through=2026-12-31").json()["rows"]
        assert len(rows) == 6 and rows[0]["latest"]["corrected"]
        assert round(rows[0]["latest"]["pace"]) == 210
    restored = tmp_path / "restored"
    backup.restore(backup.backup(), restored)
    monkeypatch.setenv("METRON_DATA_DIR", str(restored))
    with client() as api:
        assert api.get(url).json()["paces"] == edit["paces"]
    with closing(Database.start()) as owner:
        import_record(owner, start, 2900, 4, elapsed=662, subtype="treadmill", rpe=70, target=uid)
    with client() as api:
        revised = api.get(url).json()
        assert revised["stale"] and revised["paces"] == {}
        assert api.put(url, json=dict(edit, revision=3)).status_code == 409
