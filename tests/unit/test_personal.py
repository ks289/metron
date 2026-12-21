import time
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from metron.ingestion.garmin import personal
from metron.ingestion.garmin.personal import PilotError


@pytest.mark.parametrize("status", [200, 302, 429])
def test_transport(status, tmp_path, monkeypatch):
    path = tmp_path / "key"
    path.write_text("example-secret\n")
    path.chmod(0o600)
    monkeypatch.setenv("METRON_GARMIN_API_KEY_FILE", str(path))
    conn = Mock()
    transport = Mock(return_value=conn)
    monkeypatch.setattr(personal, "HTTPSConnection", transport)
    response = Mock(status=status, length=0)
    response.read1.side_effect = [b"private-token", b""]
    response.getheader.return_value = "32"
    conn.getresponse.return_value = nullcontext(response)
    result = personal.request(personal.TOKEN, None, time.monotonic() + 20)
    conn.request.assert_called_once_with(
        "POST", personal.TOKEN, headers={"Authorization": "ApiKey example-secret"}
    )
    conn.close.assert_called_once()
    assert "private-token" not in repr(result)
    if status == 200:
        assert result.data == b"private-token"
    else:
        assert result.delay == 32 and not result.data
        response.read1.assert_not_called()


@pytest.mark.parametrize("case", ["permissive", "empty", "missing", "symlink", "newline"])
def test_key(case, tmp_path, monkeypatch):
    path = tmp_path / "key"
    if case != "missing":
        path.write_text(
            "" if case == "empty" else "secret\nline" if case == "newline" else "secret"
        )
        path.chmod(0o644 if case == "permissive" else 0o600)
    if case == "symlink":
        link = tmp_path / "link"
        link.symlink_to(path)
        path = link
    monkeypatch.setenv("METRON_GARMIN_API_KEY_FILE", str(path))
    with pytest.raises(PilotError) as error:
        personal.key()
    assert "secret" not in str(error.value) and str(path) not in str(error.value)


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("header", "oversized_response"),
        ("payload", "oversized_response"),
        ("truncated", "incomplete_response"),
        ("late", "deadline"),
        ("io", None),
    ],
)
def test_bounded_response(case, code, monkeypatch):
    conn = Mock()
    monkeypatch.setattr(personal, "HTTPSConnection", Mock(return_value=conn))
    response = Mock(status=200, length=0)
    response.read1.side_effect = [b"xx", b""]
    conn.getresponse.return_value = nullcontext(response)
    monkeypatch.setattr(personal, "MAX_BYTES", 1)
    if case == "header":
        response.length = 2
    elif case == "truncated":
        response.length = 1
        response.read1.side_effect = [b""]
    elif case == "io":
        conn.request.side_effect = OSError()

    def call():
        return personal.request(
            "/download-a", "token", time.monotonic() + (-1 if case == "late" else 5)
        )

    if code:
        with pytest.raises(PilotError, match=code):
            call()
    else:
        assert call().status == 0
    conn.close.assert_called_once()


@pytest.mark.parametrize("header", [None, "garbage", "Wed, 21 Oct 2015 07:28:00 GMT"])
def test_retry_after(header):
    assert personal.retry_delay(header) == 0


@pytest.mark.parametrize(
    ("row", "issue"),
    [
        ({}, "invalid_local_date"),
        ({"startTimeLocal": "2020-01-01"}, "outside_window"),
        ({"startTimeLocal": "2026-01-01", "activityId": True}, "invalid_id"),
    ],
)
def test_search_contract(row, issue):
    from uuid import uuid4

    from metron.ingestion.garmin.connect import Entry

    with pytest.raises(PilotError, match=issue):
        Entry(uuid4(), 0, row).check(personal.Window("2026-01-01", "2026-01-02"))


def test_evidence_contract():
    import json

    from metron.ingestion.garmin import connect

    with pytest.raises(PilotError, match="invalid_id"):
        personal.Window("", "").path("detail", "other/path")
    with pytest.raises(PilotError, match="invalid_response"):
        connect.decode(b"[]", dict)
    for field, value, issue in [
        ("duration", -1, "invalid_measurement"),
        ("startTimeGMT", float("nan"), "invalid_detail"),
    ]:
        with pytest.raises(PilotError, match=issue):
            connect.evidence({}, {"summaryDTO": {field: value}}, None)
    encoded = connect.evidence({"movingDuration": 0}, {"summaryDTO": {}}, None)
    assert json.loads(encoded)["moving_source"] == "search"


def test_multisport():
    from uuid import uuid4

    from metron.ingestion.garmin.connect import Entry

    entry = Entry(uuid4(), 0, dict(activityId=1, ownerId=2))
    with pytest.raises(PilotError, match="multisport_review"):
        entry.validate(dict(activityId=1, userProfileId=2, parentId=3))
