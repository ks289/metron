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
