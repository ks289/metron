from types import SimpleNamespace

import pytest
from tests.integration.test_backfill import FIRST
from tests.integration.test_backfill import feed as feed
from tests.integration.test_backfill import run as run
from tests.integration.test_full_history import plan as plan
from tests.integration.test_sync import END, NOW, start
from tests.integration.test_sync import ready as ready

from metron.ingestion.garmin import personal
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import garmin, sync
from metron.persistence import reconcile as rec
from metron.persistence.backfill import DAY
from metron.persistence.store import storage_root


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([1500, 5000, 1200], (7700, 3, 3)),
        ([1500, 5100, 1200], (7800, 3, 3)),
        ([1500, 5000, None], (6500, 2, 3)),
        ([None, None, None], (None, 0, 3)),
        ([0, None, None], (0, 1, 3)),
    ],
    ids=["selected", "approved", "partial", "unknown", "observed-zero"],
)
def test_known_subtotals(values, expected):
    rows = [
        SimpleNamespace(values=row)
        for row in zip(values, [480, 1500, 400], [490, 1560, 430], strict=True)
    ]
    assert rec.totals(rows) == {
        "distance_m": expected,
        "timer_s": (2380, 3, 3),
        "elapsed_s": (2480, 3, 3),
    }


def test_repeat_and_scope(ready, monkeypatch, run, capsys):
    pytest.importorskip("fitdecode")
    owner, feed = ready
    feed["ids"][40] = END + DAY
    for _ in range(2):
        assert sync.execute(owner, start(owner)) == 0
    monkeypatch.setattr(personal, "request", lambda *_: pytest.fail("network access"))
    scope = rec.Scope(END, END + DAY)
    r = rec.reconcile(owner, scope, deep=True)
    assert r.code == 0 and r == rec.reconcile(owner, scope, deep=True)
    assert r.stats["selected"] == r.stats["inventory_ids"] == r.stats["decoded"] == 2
    assert r.stats["sync_duplicates"] == 3 and r.stats["sync_new"] == 1
    assert r.stats["completed_days"] == r.stats["provisional_days"] == 1
    assert r.source_totals == r.totals and r.totals["distance_m"] == (262, 2, 2)
    assert rec.reconcile(owner, rec.Scope(FIRST, END)).issues == {"unchecked_days": 1}
    empty = rec.reconcile(owner, rec.Scope(END - DAY * 2, END - DAY * 2))
    assert empty.code == 0 and empty.stats["checked_empty_days"] == 1
    owner.close()
    capsys.readouterr()
    assert run("reconcile", "--from", END, "--to", END + DAY) == 0
    output = capsys.readouterr().out
    assert "external_inventory=unchecked" in output and str(END) not in output
    assert run("reconcile", "--private", "--from", END, "--to", END + DAY) == 0
    assert "262.0" in capsys.readouterr().out
    assert run("reconcile", "--from", END) == run("reconcile", "--from", END, "--to", FIRST) == 1


def test_pending_revision(ready):
    owner, feed = ready
    before = rec.reconcile(owner)
    feed["fit"] = True
    assert sync.execute(owner, start(owner)) == 2
    pending = rec.reconcile(owner)
    assert pending.code == 2 and pending.issues == {"revision_review": 1}
    assert pending.totals == before.totals
    with owner.read() as db:
        item = db.execute(
            "SELECT item_id FROM metron.metron.api_item WHERE state='revision_review'"
        ).fetchone()[0]
    garmin.approve(owner, item, 1)
    accepted = rec.reconcile(owner)
    assert accepted.stats["prior_selections"] == 1
    assert accepted.stats["selected"] == 5
    assert accepted.issues == {"distance_source_difference": 1}
    assert accepted.totals["distance_m"][0] == before.totals["distance_m"][0] + 100


@pytest.mark.parametrize("case", ["move", "missing", "unpublished", "replacement"])
def test_discrepancies(ready, case):
    owner, feed = ready
    if case == "move":
        feed["ids"][22] = END - 6 * DAY
    if case == "missing":
        del feed["ids"][22]
    op = start(owner, NOW + DAY)
    if case != "unpublished":
        sync.execute(owner, op)
    if case == "replacement":
        with owner.write() as db:
            db.execute("UPDATE metron.metron.api_item SET external_id='777' WHERE external_id='22'")
        assert rec.reconcile(owner).errors["invalid_observation"] > 0
        with owner.read() as db, pytest.raises(PilotError, match="membership_changed"):
            rec.inventory(owner, db, rec.Scope(), rec.Report())
        return
    report = rec.reconcile(owner)
    assert report.code == 2 and report.stats["selected"] == 5
    assert report.issues == {
        {
            "move": "selection_date_difference",
            "missing": "missing",
            "unpublished": "unpublished_sync",
        }[case]: 1
    }


def test_cancellation_and_archive_damage(ready, run):
    pytest.importorskip("fitdecode")
    owner, _ = ready
    with owner.write() as db:
        db.execute("""UPDATE metron.metron.activity_summary SET distance_m=CASE
            WHEN distance_m=121 THEN 122 WHEN distance_m=122 THEN 121 ELSE distance_m END""")
    report = rec.reconcile(owner, deep=True)
    assert report.source_totals == report.totals
    assert report.code == 1 and report.errors == {"fit_summary_drift": 2}
    owner.close()
    raw = next(p for p in (storage_root() / "raw").rglob("*") if p.is_file())
    raw.chmod(0o600)
    raw.write_bytes(b"damaged")
    raw.chmod(0o400)
    assert run("reconcile") == 1
