from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from uuid import uuid4

import duckdb
import pytest
from fastapi.testclient import TestClient
from tests.integration.test_backfill import feed as feed
from tests.integration.test_full_history import plan as plan
from tests.integration.test_sync import ready as ready
from tests.integration.test_sync import start

from metron.api.main import create_app
from metron.persistence import annotations, backup, garmin, sync
from metron.persistence.database import Database
from metron.persistence.verify import verify

FIELDS = {"note": "Legs felt good", "purpose": "Intervals", "rpe": 7}


@pytest.fixture
def annotated_api(ready):
    owner, feed = ready
    feed["change"] = {
        "description": "Garmin original",
        "activityName": "Easy loop",
        "summaryDTO": {"directWorkoutRpe": 50},
    }
    assert sync.execute(owner, start(owner)) == 2
    with owner.read() as db:
        aid, item = db.execute("""SELECT o.activity_id,i.item_id
            FROM metron.metron.api_item i JOIN metron.metron.connect_observation o
            USING(observation_id) WHERE state='revision_review'""").fetchall()[0]
    garmin.approve(owner, item, 1)
    owner.close()
    with TestClient(create_app(), base_url="http://127.0.0.1") as api:
        yield api, f"/api/v1/activities/{aid}", aid, feed


def edit(api, uri, expected, fields=FIELDS):
    return api.put(uri + "/annotation", json={"expected_revision": expected, **fields})


def test_source_and_local_history_survive_revision_replay_and_restore(
    annotated_api, tmp_path, monkeypatch
):
    api, uri, aid, feed = annotated_api
    annotation = uri + "/annotation"
    source = api.get(uri).json()
    assert source["connect_description"] == "Garmin original" and source["connect_rpe_raw"] == 50
    assert source["source_title"] == "Easy loop"
    assert source["purpose"]["suggested"] == "Easy"
    assert "Tempo" in source["purpose_options"]
    assert api.get(annotation).json() == {
        "note": None,
        "purpose": None,
        "rpe": None,
        "revision": 0,
        "saved_at": None,
    }
    assert edit(api, uri, 0, dict(note=" ", purpose=None, rpe=None)).json()["revision"] == 0
    response = edit(api, uri, 0, {**FIELDS, "note": "  Legs felt good  "})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    first = response.json()
    assert first["revision"] == 1 and first["note"] == FIELDS["note"]
    projected = api.get(uri).json()
    assert projected["purpose"]["effective"] == "Intervals"
    local_day = date.fromisoformat(projected["recording"]["local_date"])
    title = f"0.12km - Intervals - {local_day:%d/%m/%Y}"
    assert projected["recording"]["title"] == title
    matching = api.get("/api/v1/activities", params={"purpose": "Intervals"}).json()
    assert [row["title"] for row in matching["items"]] == [title]
    unknown = api.get("/api/v1/activities", params={"purpose": "unspecified", "limit": 1}).json()
    assert " - Unspecified - " in unknown["items"][0]["title"]
    assert (
        api.get(
            "/api/v1/activities", params={"purpose": "Intervals", "cursor": unknown["next_cursor"]}
        ).status_code
        == 422
    )
    assert edit(api, uri, 0).json() == first
    conflict = edit(api, uri, 0, {**FIELDS, "rpe": 8})
    assert conflict.status_code == 409 and conflict.json()["current"] == first

    owner = api.app.state.database
    feed["fit"] = True
    feed["change"] = {
        "description": "Updated Garmin original",
        "summaryDTO": {"directWorkoutRpe": 60},
    }
    op = start(owner)
    assert sync.execute(owner, op) == 2
    with owner.read() as db:
        item = db.execute(
            "SELECT item_id FROM metron.metron.api_item WHERE state='revision_review'"
        ).fetchall()[0][0]
    garmin.approve(owner, item, 2)
    sync.replay(owner, op)
    latest_source = api.get(uri).json()
    assert latest_source["connect_description"] == "Updated Garmin original"
    assert latest_source["connect_rpe_raw"] == 60 and api.get(annotation).json() == first

    cleared = edit(api, uri, 1, dict(note=None, purpose=" ", rpe=None)).json()
    assert cleared["revision"] == 2 and all(cleared[key] is None for key in FIELDS)
    assert api.get(uri).json()["purpose"]["override"] is None
    restored = edit(api, uri, 2).json()
    assert restored["revision"] == 3
    page = api.get(annotation + "/history?limit=1").json()
    assert page == {"items": [restored], "next_before": 3}
    assert api.get(annotation + "/history?before=3").json() == {
        "items": [cleared, first],
        "next_before": None,
    }
    owner.close()
    snapshot = backup.backup()
    root = tmp_path / "annotations-restored"
    backup.restore(snapshot, root)
    monkeypatch.setenv("METRON_DATA_DIR", str(root))
    with closing(Database.start()) as recovered, recovered.read() as db:
        assert [r.model_dump(mode="json") for r in annotations.history(db, aid, None, 5)] == [
            restored,
            cleared,
            first,
        ]
    assert not verify()


@pytest.mark.parametrize(
    "change",
    [
        {"rpe": 0},
        {"rpe": 11},
        {"rpe": True},
        {"rpe": "7"},
        {"note": "a" * 4001},
        {"purpose": "x" * 121},
        {"expected_revision": -1},
    ],
    ids=["low", "high", "boolean", "string", "long-note", "long-purpose", "negative-revision"],
)
def test_validation_rejects_without_appending(annotated_api, change):
    api, uri, _, _ = annotated_api
    assert (
        api.put(uri + "/annotation", json={"expected_revision": 0, **FIELDS, **change}).status_code
        == 422
    )
    assert api.get(uri + "/annotation").json()["revision"] == 0


def test_concurrent_edits_and_write_rollback(annotated_api, monkeypatch):
    api, uri, _, _ = annotated_api
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda effort: edit(api, uri, 0, {**FIELDS, "rpe": effort}), [1, 10])
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(r.json() for r in responses if r.status_code == 200)
    original = annotations.save

    def fail(db, *args):
        original(db, *args)
        raise duckdb.TransactionException("synthetic write failure")

    monkeypatch.setattr(annotations, "save", fail)
    assert edit(api, uri, 1, {**FIELDS, "rpe": 5}).status_code == 503
    assert api.get(uri + "/annotation").json() == winner
    assert api.get(f"/api/v1/activities/{uuid4()}/annotation").status_code == 404
