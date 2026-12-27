from contextlib import closing
from datetime import date, timedelta
from uuid import uuid4

import duckdb
from fastapi.testclient import TestClient
from tests.integration.test_intensity import import_record

from metron.api.main import create_app
from metron.persistence.database import Database
from metron.persistence.store import initialise


def test_default_preview_preserves_partial_evidence_and_approved_hr():
    initialise()
    with closing(Database.start()) as owner:
        activity = import_record(owner, 1_000_000_000, 15, 3.5)
    path = "/api/v1/training/zones"
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        row = api.get(f"/api/v1/activities/{activity}").json()["recording"]
        day = row["local_date"]
        end = date.fromisoformat(day)
        for offset, distance, finish in (
            (1, 42_195_000, 10_807_000),
            (80, 21_097_500, 5_070_000),
            (-1, 21_097_500, 3_000_000),
        ):
            result = api.put(
                f"/api/v1/performance/results/{uuid4()}",
                json={
                    "expected_revision": 0,
                    "event_name": "Synthetic race",
                    "event_day": str(end - timedelta(days=offset)),
                    "kind": "race",
                    "distance_mm": distance,
                    "finish_ms": finish,
                    "timing": "chip",
                },
            )
            assert result.status_code == 200
        params = {"as_of": day, "timezone": "UTC", "method": "month"}
        response = api.get(path + "/preview", params=params)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        report = response.json()
        assert report["half_life_days"] == 120 and report["examined"] == 1
        assert report["pace"]["status"] == "partial"
        assert report["pace"]["lt2"]["range"] is not None and len(report["races"]) == 2
        assert report["hr"]["observed_seconds"] == 4 and report["hr"]["distribution"] is None
        assert api.get(path).json() == []
        approved = api.post(
            path + "/approve",
            json={
                "track": "hr",
                "effective_day": day,
                "source": "manual",
                "reason": "Fixture",
                "expected_revision": 0,
                "lt1": 140,
                "lt2": 160,
            },
        ).json()
        report = api.get(path + "/preview", params=params).json()
        assert report["hr"]["status"] == "approved" and report["hr"]["approved"] == approved
        assert report["pace"]["lt2"]["range"] is not None and api.get(path).json() == [approved]


def test_preview_cache_survives_restart_and_rebuilds_on_edits(monkeypatch):
    initialise()
    with closing(Database.start()) as owner:
        first = import_record(owner, 1_000_000_000, 15, 3.5)
        last = import_record(owner, 1_000_000_000 + 14 * 86400, 20, 4)
    route = "/api/v1/training/zones/preview"
    setup = create_app()
    with TestClient(setup, base_url="http://127.0.0.1") as api:
        day = api.get(f"/api/v1/activities/{last}").json()["recording"]["local_date"]
        params = {"as_of": day, "timezone": "UTC", "method": "week"}
        cold = api.get(route, params=params).json()
        assert cold["calculated_at"] and not cold["cached"]
        assert cold["active_seconds"] == 4
        assert api.get(route, params=params).json() == {**cold, "cached": True}
    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1") as api:
        with monkeypatch.context() as patch:

            def unexpected(*_):
                raise AssertionError("cache hit scanned FIT samples")

            patch.setattr("metron.api.zone_preview.streams", unexpected)
            month = api.get(route, params={**params, "method": "month"}).json()
            assert month["cached"] and month["calculated_at"] == cold["calculated_at"]
            assert month["active_seconds"] == 8 and month["examined"] == 2

        edit = api.put(
            f"/api/v1/activities/{first}/annotation",
            json={
                "expected_revision": 0,
                "note": None,
                "purpose": "Easy",
                "rpe": None,
            },
        )
        assert edit.status_code == 200
        changed = api.get(route, params=params).json()
        assert not changed["cached"]
        owner = app.state.database
        with owner.write() as db:
            db.execute("""UPDATE metron.metron.zone_preview_cache SET payload='{}'""")
        rebuilt = api.get(route, params=params).json()
        assert not rebuilt["cached"]
        assert api.get(route, params=params).json() == {**rebuilt, "cached": True}

        changed_day = str(date.fromisoformat(day) - timedelta(days=14))
        with monkeypatch.context() as patch:

            def unavailable(*_):
                raise duckdb.Error("simulated write error")

            patch.setattr("metron.persistence.zone_preview_cache.save", unavailable)
            response = api.get(route, params={**params, "as_of": changed_day})
            assert response.status_code == 200 and response.json()["examined"] == 1


def test_current_calendar_reclassifies_older_periods_and_keeps_as_of_history(monkeypatch):
    initialise()
    with closing(Database.start()) as owner:
        first = import_record(owner, 1_000_000_000, 15, 3.5)
        last = import_record(owner, 1_000_000_000 + 14 * 86400, 20, 4)
    path = "/api/v1/training/zones"
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        archived, current = (
            date.fromisoformat(
                api.get(f"/api/v1/activities/{activity}").json()["recording"]["local_date"]
            )
            for activity in (first, last)
        )
        for track, lt1, lt2 in (("pace", 325, 240), ("hr", 140, 160)):
            approval = api.post(
                path + "/approve",
                json={
                    "track": track,
                    "effective_day": str(current),
                    "source": "manual",
                    "reason": "Fixture",
                    "expected_revision": 0,
                    "lt1": lt1,
                    "lt2": lt2,
                },
            )
            assert approval.status_code == 200
        earlier = api.get(
            path + "/preview",
            params={"as_of": str(archived), "method": "week", "timezone": "UTC"},
        ).json()
        assert earlier["pace"]["approved"] is None and earlier["hr"]["approved"] is None
        params = {"as_of": str(current), "timezone": "UTC"}
        response = api.get(path + "/reanalysis", params=params)
        assert response.status_code == 200
        report = response.json()
        approved = api.get(path).json()
        assert len(approved) == 2 and not report["cached"]
        assert report["reference"]["as_of"] == str(current)
        assert len(report["weeks"]) == 3 and len(report["months"]) == 1
        oldest, rest, latest = report["weeks"]
        assert oldest["first"] == str(archived - timedelta(days=archived.weekday()))
        assert date.fromisoformat(oldest["last"]).weekday() == 6
        assert latest["through"] == str(current) and latest["through"] < latest["last"]
        assert rest["active_seconds"] == 0
        for signal in ("pace", "hr"):
            assert report["reference"][signal]["status"] == "approved"
            assert sum(oldest[signal]["distribution"]["seconds"]) == 4
            assert sum(report["months"][0][signal]["distribution"]["seconds"]) == 8

    def unexpected(*_):
        raise AssertionError("cache hit scanned FIT samples")

    monkeypatch.setattr("metron.api.zone_preview.streams", unexpected)
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        assert api.get(path + "/reanalysis", params=params).json() == {**report, "cached": True}
        assert api.get(path).json() == approved
