from fastapi.testclient import TestClient
from tests.integration.test_backfill import FIRST
from tests.integration.test_backfill import feed as feed
from tests.integration.test_full_history import plan as plan
from tests.integration.test_sync import END
from tests.integration.test_sync import ready as ready

from metron.api.main import create_app
from metron.persistence.backfill import DAY


def test_summary_matches_activity_drilldown(ready, monkeypatch):
    owner, _ = ready
    owner.close()

    def network(*_):
        raise AssertionError("summary attempted network access")

    monkeypatch.setattr("metron.ingestion.garmin.personal.request", network)
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        endpoint = "/api/v1/training/summary"
        params = {"as_of": str(END + DAY), "timezone": "Europe/London", "count": 6}
        results = []
        for method in ("week", "month"):
            response = api.get(endpoint, params={**params, "method": method})
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            data = response.json()
            assert data["undated_recordings"] == 0
            assert sum(row["recordings"] for row in data["periods"]) == 5
            assert sum(row["distance_m"]["value"] or 0 for row in data["periods"]) == 567
            assert sum(row["coverage"]["checked"] for row in data["periods"]) == 22
            for row in data["periods"]:
                items = api.get(
                    "/api/v1/activities", params={"first": row["first"], "last": row["through"]}
                ).json()["items"]
                assert len(items) == row["recordings"]
            results.append(data)
        assert not results[0]["periods"][0]["in_progress"]
        assert api.get(endpoint, params={**params, "timezone": "Unknown/Zone"}).status_code == 422
        assert api.get(endpoint, params={**params, "as_of": "9999-12-31"}).status_code == 422
        assert api.get(endpoint, params={**params, "count": 37}).status_code == 422
        assert (
            api.get(endpoint, params={**params, "as_of": str(FIRST)}).json()["periods"][0][
                "recordings"
            ]
            == 0
        )


def test_trend_history_reused_across_views_and_profile_revisions(ready, monkeypatch):
    from metron.api import trends

    owner, _ = ready
    owner.close()
    builds = []
    calculate_history = trends.calculate_history

    def track_build(*args):
        builds.append(1)
        return calculate_history(*args)

    monkeypatch.setattr(trends, "calculate_history", track_build)
    url = "/api/v1/training/trends"
    params = {"as_of": str(END + DAY), "timezone": "Europe/London"}
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        response = api.get(url, params=params)
        assert response.status_code == 200
        assert sum(point["value"] or 0 for point in response.json()["points"]) == 567
        response = api.get(url, params={**params, "metric": "rpe", "mode": "rolling", "width": 90})
        assert response.status_code == 200
        assert len(response.json()["points"]) == 90
        response = api.get(url, params={**params, "as_of": str(FIRST - DAY)})
        assert response.status_code == 200
        assert all(point["value"] is None for point in response.json()["points"])
        assert len(builds) == 1

    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        assert api.get(url, params=params).status_code == 200
        assert len(builds) == 1
        response = api.post(
            "/api/v1/training/load/profiles",
            json={
                "expected_revision": 0,
                "effective_day": str(FIRST),
                "resting_bpm": 50,
                "maximum_bpm": 200,
                "coefficients": "banister_men",
                "resting_source": "Fixture",
                "maximum_source": "Fixture",
            },
        )
        assert response.status_code == 200
        assert api.get(url, params={**params, "metric": "trimp"}).status_code == 200
        assert len(builds) == 2


def test_consistency_reconciles_coverage_and_persists_context(ready):
    owner, _ = ready
    owner.close()
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        params = {"as_of": str(END + DAY), "timezone": "Europe/London"}
        response = api.get("/api/v1/training/consistency", params=params)
        assert response.status_code == 200
        report = response.json()
        assert sum(week["distance_m"] or 0 for week in report["weeks"]) == 567
        assert report["comparison"] is None
        assert any(week["unknown_days"] for week in report["weeks"])
        flag = next(row for row in report["flags"] if row["kind"] == "running_break")
        edit = f"/api/v1/training/insight-review/{flag['review_key']}"
        for revision, choice in enumerate(("interruption", "cutback"), 1):
            saved = api.put(edit, json={"choice": choice, "note": "Reviewed"})
            assert saved.status_code == 200 and saved.json()["revision"] == revision
        verified = api.get("/api/v1/training/consistency", params=params).json()
        assert next(row for row in verified["flags"] if row["review_key"] == flag["review_key"])[
            "review"
        ] == {"choice": "cutback", "note": "Reviewed", "revision": 2}


def test_long_run_membership_refreshes_archive_and_preserves_activity(ready):
    owner, _ = ready
    owner.close()
    params = {"as_of": str(END + DAY), "timezone": "Europe/London"}
    archive = "/api/v1/training/long-runs"
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        uri = "/api/v1/activities"
        item = api.get(uri).json()["items"][0]
        activity = f"{uri}/{item['id']}"
        original = api.get(activity).json()
        review = f"{activity}/long-run"
        assert api.get(archive, params=params).json()["total"] == 0
        assert api.get(review, params={"timezone": "Unknown/Zone"}).status_code == 422
        body = {"include": True, "expected_revision": 0, "note": "Verified separately"}
        saved = api.put(review, json=body)
        assert saved.status_code == 200
        assert saved.json() == api.put(review, json=body).json()
        assert api.put(review, json={**body, "include": False}).status_code == 409
        selected = api.get(archive, params=params).json()["items"]
        assert [row["id"] for row in selected] == [item["id"]]
        assert selected[0]["reasons"] == ["athlete_included"]
        detail = api.get(review, params=params).json()
        assert detail["run"]["item"]["review"] == saved.json()
        assert detail["run"]["drift"]["percent"] is None
        assert api.put(review, json={"include": None, "expected_revision": 1}).status_code == 200
        assert api.get(archive, params=params).json()["total"] == 0
        assert api.get(activity).json() == original
