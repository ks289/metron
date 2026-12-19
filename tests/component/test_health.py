from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from metron.api.main import create_app
from metron.config import data_dir

HEALTH_PATH = "/api/v1/health"


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        yield client


def test_health_is_uncached_and_storage_independent(client: TestClient) -> None:
    response = client.get(HEALTH_PATH)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"service": "metron", "status": "ok"}
    assert not data_dir().exists()


def test_only_get_is_supported(client: TestClient) -> None:
    assert client.post(HEALTH_PATH).status_code == 405
    assert client.get("/api/v1/unknown").status_code == 404


def test_rejects_unexpected_host(client: TestClient) -> None:
    assert client.get(HEALTH_PATH, headers={"Host": "example.org"}).status_code == 400


def test_no_cross_origin_permission(client: TestClient) -> None:
    response = client.get(HEALTH_PATH, headers={"Origin": "https://example.org"})
    assert "access-control-allow-origin" not in response.headers
