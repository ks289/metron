from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from metron.api.main import create_app
from metron.config import data_dir
from metron.persistence.store import DATABASE, initialise

READY = "/api/v1/ready"


@pytest.mark.parametrize(
    ("layout", "reason"),
    [
        ("absent", "uninitialised"),
        ("inbox", "uninitialised"),
        ("archive", "missing_database"),
        ("orphan_wal", "missing_database"),
        ("permissions", "configuration_error"),
        ("relative", "configuration_error"),
        ("broken", "storage_unavailable"),
        ("empty", "storage_unavailable"),
        ("symlink", "configuration_error"),
    ],
)
def test_diagnostics_preserve_files(
    layout: str, reason: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = data_dir()
    path = root / DATABASE
    if layout != "absent":
        root.mkdir(mode=0o700)
    match layout:
        case "inbox":
            (root / "inbox").mkdir()
        case "archive":
            (root / "raw").mkdir()
        case "orphan_wal":
            (root / f"{DATABASE}.wal").write_bytes(b"preserve")
        case "relative":
            monkeypatch.setenv("METRON_DATA_DIR", "not-an-absolute-path")
        case "permissions":
            root.chmod(0o755)
        case "broken" | "empty":
            path.write_bytes(b"private" if layout == "broken" else b"")
            path.chmod(0o600)
        case "symlink":
            path.symlink_to(tmp_path / "absent")
    before = {p: p.read_bytes() for p in root.iterdir() if p.is_file()} if root.exists() else {}
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health").status_code == 200
        response = client.get(READY)
        assert response.status_code == 503
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {"status": "unavailable", "reason": reason}
    assert all(p.read_bytes() == content for p, content in before.items())
    assert path.exists() == (path in before)


def test_ready_lifespan_and_owner_release() -> None:
    path = initialise()
    app = create_app()
    for _ in range(2):
        with TestClient(app, base_url="http://127.0.0.1") as client:
            response = client.get(READY)
            assert response.status_code == 200
            assert response.json() == {"status": "ready"}
            assert response.headers["cache-control"] == "no-store"
            assert client.get("/api/v1/health").json() == {"service": "metron", "status": "ok"}
            app.state.database.close()
            assert client.get(READY).json()["reason"] == "stopping"
    assert path.exists()
