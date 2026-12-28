from contextlib import closing

from fastapi.testclient import TestClient
from tests.integration.test_intensity import import_record

from metron.api.main import create_app
from metron.persistence import backup
from metron.persistence.database import Database
from metron.persistence.store import initialise

ROOT = "/api/v1"


def test_auto_group_edit_ungroup_and_restore_preserve_recordings(tmp_path, monkeypatch):
    initialise()
    moment = 1_000_000_000
    with closing(Database.start()) as owner:
        warmup = import_record(owner, moment, 2000, 3.5, elapsed=720, rpe=20)
        treadmill = import_record(
            owner, moment + 900, 8000, 4, elapsed=2160, subtype="treadmill", rpe=70
        )
        cooldown = import_record(owner, moment + 3300, 2000, 3.5, elapsed=720, rpe=30)
        other = import_record(owner, moment + 86400, 2100, 3.5, elapsed=720)
    path = f"{ROOT}/sessions/{treadmill}"
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        inventory = api.get(f"{ROOT}/sessions").json()
        assert len(inventory) == 1 and inventory[0]["gaps_s"] == [180, 240]
        assert inventory[0]["roles"] == {
            str(warmup): "warmup",
            str(treadmill): "main",
            str(cooldown): "cooldown",
        }
        assert inventory[0]["whole_distance_m"] == 12000
        assert inventory[0]["whole_timer_s"] == 3594
        context = api.get(f"{ROOT}/activities/{warmup}/session").json()
        assert context["anchor_id"] == str(treadmill) and context["revision"] == 0
        session = context["session"]
        assert [s["effort"]["effective"] for s in session["sources"]] == [2, 7, 3]
        assert session["rpe"]["effective"] == 7 and session["rpe_activity_id"] == str(treadmill)
        assert session["whole"]["distance_m"] == 12000 and session["main"]["distance_m"] == 8000
        day = session["sources"][0]["recording"]["local_date"]
        query = {"as_of": day, "method": "week", "timezone": "UTC"}
        totals_path = f"{ROOT}/training/summary"
        assert api.get(totals_path, params=query).status_code == 200
        totals = api.get(totals_path, params=query).json()["periods"]
        members = session["members"]
        editor = api.get(
            f"{ROOT}/activities/{treadmill}/session-editor",
            params={"selection": 1, "start_s": 0.3, "end_s": 5.9},
        ).json()
        assert [editor["start_s"], editor["end_s"]] == [0, 6]
        segment = {
            "start_s": 0,
            "end_s": 6,
            "role": "work",
            "selection": 1,
            "processing_id": session["sources"][1]["processing_id"],
        }
        members[1]["segments"] = [segment]
        bad = {**segment, "start_s": 0.5}
        assert (
            api.put(
                path,
                json={
                    "expected_revision": 0,
                    "members": [members[0], {**members[1], "segments": [bad]}, members[2]],
                },
            ).status_code
            == 422
        )
        saved = api.put(path, json={"expected_revision": 0, "members": members})
        assert saved.status_code == 200
        main = saved.json()["session"]["main"]
        assert (main["timer_s"], main["distance_m"], main["hr_s"], main["hr_bpm"]) == (
            4,
            16,
            4,
            152.5,
        )
        assert api.put(path, json={"expected_revision": 0, "members": members}).status_code == 409
        assert api.put(
            f"{ROOT}/sessions/{other}",
            json={
                "expected_revision": 0,
                "members": [members[1]],
            },
        ).json() == {"detail": "recording_already_grouped"}
        annotated = api.put(
            f"{ROOT}/activities/{treadmill}/annotation",
            json={
                "expected_revision": 0,
                "note": None,
                "purpose": None,
                "rpe": 8,
            },
        )
        assert annotated.status_code == 200
        rpe = api.get(path).json()["session"]["rpe"]
        assert rpe == {
            "effective": 8,
            "source": "local",
            "local": 8,
            "fit_raw": 70,
            "connect_raw": None,
        }
        assert api.get(totals_path, params=query).json()["periods"] == totals
    with closing(Database.start()) as owner:
        import_record(
            owner,
            moment + 900,
            8150,
            4,
            elapsed=2160,
            subtype="treadmill",
            rpe=70,
            target=treadmill,
        )
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        revised = api.get(path).json()["session"]
        assert revised["whole"]["distance_m"] == 12150 and revised["main"]["distance_m"] is None
        assert revised["segments"][0]["stale"]
        archive = api.get(
            f"{ROOT}/activities/{treadmill}/stream",
            params={
                "selection": 1,
                "historical": True,
                "signal": "hr",
            },
        )
        assert archive.status_code == 200 and archive.json()["points"]
        assert api.put(path, json={"expected_revision": 1, "members": []}).status_code == 200
        assert api.get(f"{ROOT}/sessions").json() == []
        assert [r["revision"] for r in api.get(path + "/history").json()["items"]] == [2, 1]
    snapshot = backup.backup()
    restored = tmp_path / "restored-sessions"
    backup.restore(snapshot, restored)
    monkeypatch.setenv("METRON_DATA_DIR", str(restored))
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        assert api.get(f"{ROOT}/sessions").json() == []
        assert (
            api.get(path + "/history").json()["items"][1]["members"][1]["segments"][0]["selection"]
            == 1
        )
        assert api.get(f"{ROOT}/activities/{treadmill}/annotation").json()["rpe"] == 8
        assert api.get(f"{ROOT}/activities/{cooldown}").status_code == 200
