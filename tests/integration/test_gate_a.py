import json
from contextlib import closing
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
from experiments import gate_a, gate_a_benchmark
from tests.integration.test_garmin import archive

from metron.ingestion.garmin import personal
from metron.ingestion.garmin.personal import PilotError, Response
from metron.persistence import backfill, garmin, requests, store
from metron.persistence.backfill import DAY
from metron.persistence.database import Database


@pytest.fixture
def calibration(monkeypatch):
    today = date.today()
    monkeypatch.setattr(gate_a, "INTERVAL", 0)
    rows = [
        dict(activityId=i, ownerId=1, startTimeLocal=str(today - days * DAY))
        for i, days in enumerate([100, 99, 30, 2, 1], 1)
    ]
    calls = []

    def request(path, token, deadline):
        calls.append(path)
        if path == personal.TOKEN:
            return Response(200, b"test")
        if path.startswith(personal.SEARCH):
            args = {k: v[0] for k, v in parse_qs(urlsplit(path).query).items()}
            start = int(args["start"])
            entries = [
                r
                for r in rows
                if args.get("startDate", "") <= r["startTimeLocal"] <= args["endDate"]
                and (args["excludeChildren"] == "false" or not r.get("parentId"))
            ]
            if args.get("sortOrder") == "desc":
                entries.reverse()
            data = entries[start : start + int(args["limit"])]
        else:
            i = int(path.split("/")[-1])
            if path.startswith("/download"):
                return Response(200, archive(100 + i))
            data = dict(activityId=i, userProfileId=1, summaryDTO=dict(distance=100 + i))
        return Response(200, json.dumps(data).encode())

    monkeypatch.setattr(personal, "request", request)
    store.initialise()
    with closing(Database.start()) as owner:
        job = backfill.create(owner, today - 40 * DAY, today - 13 * DAY)
        assert backfill.execute(owner, job, confirmed=True, stop_after=None, retry=False) == 0
    calls.clear()
    return rows, calls


def test_calibrate_resume_and_replay(calibration, monkeypatch, capsys):
    rows, calls = calibration
    rows[1]["parentId"] = 999
    with monkeypatch.context() as patch:
        patch.setattr(requests, "SESSION_LIMIT", 7)
        with pytest.raises(PilotError, match="paused"):
            gate_a.run(True)
        patch.setattr(requests, "JOB_LIMIT", 7)
        with pytest.raises(PilotError, match="job_cap"):
            gate_a.run(True)
        assert len(calls) == 7
    gate_a.run(True)
    assert sum(c.startswith("/download") for c in calls) == 3
    calls.clear()
    with closing(Database.start()) as owner, owner.read() as db:
        batch = db.execute("""SELECT operation_id FROM metron.metron.import_status_event
            WHERE kind='calibration' AND state='bounds'""").fetchall()[0][0]
        with pytest.raises(PilotError, match="resume_calibration"):
            garmin.run(owner, batch)
    gate_a.run()
    out = capsys.readouterr().out
    assert "estimated_rows 5" in out and "extra 1 linked 1" in out
    assert "added 0 missing 0 changed 0" in out and "this_session 0" in out and not calls
    lanes = gate_a_benchmark.fixtures(store.storage_root())
    assert sorted(map(len, lanes)) == [1, 2]
    monkeypatch.setattr(gate_a.time, "sleep", lambda seconds: None)
    gate_a_benchmark.benchmark(lanes)
    assert capsys.readouterr().out.count("median_seconds") == 3


@pytest.mark.parametrize("fault", ["owner_conflict", "invalid_order", "unverified_bounds"])
def test_stop_before_download(calibration, fault):
    rows, calls = calibration
    if fault == "owner_conflict":
        rows[0]["ownerId"] = 2
    elif fault == "invalid_order":
        rows.reverse()
    else:
        rows.clear()
    with pytest.raises(PilotError, match=fault):
        gate_a.run(True)
    assert not any(c.startswith("/download") for c in calls)
    if fault == "owner_conflict":
        assert len(calls) == 2  # Stop on the first page, before more private requests.


def test_dense_sample_and_changed_baseline(calibration, capsys):
    rows, calls = calibration
    rows[1]["startTimeLocal"] = str(date.today() - 97 * DAY)
    rows[2]["title"] = "edited"
    rows[2:2] = [
        dict(activityId=i, ownerId=1, startTimeLocal=str(date.today() - 60 * DAY))
        for i in range(15, 549)
    ]
    rows[2:2] = [
        dict(activityId=i, ownerId=1, startTimeLocal=str(date.today() - 96 * DAY))
        for i in range(6, 15)
    ]
    gate_a.run(True)
    assert "earlyL replayed 2" in capsys.readouterr().out
    calls.clear()
    gate_a.run()
    out = capsys.readouterr().out
    assert "estimated_rows 548" in out
    assert "earlyR replayed 9" in out and "changed 1" in out and not calls
