"""Bounded HTTPS reads. Secrets never leave this adapter."""

import os
import re
import stat
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode

from metron.ingestion.garmin.fit import MAX_BYTES

HOST = "personal.connectapi.garmin.com"
TOKEN = "/personalapitoken-service/personal-api/personal-api-key/token"
SEARCH = "/activitylist-service/activities/search/activities"


class PilotError(Exception):
    """Only fixed diagnostic codes are allowed across the CLI boundary."""


@dataclass(frozen=True)
class Window:
    first: str
    last: str
    workout: int = 0
    page_size: int = 5

    def path(self, kind: str, locator: str) -> str:
        if kind == "search":
            return (
                SEARCH
                + "?"
                + urlencode(
                    dict(
                        startDate=self.first,
                        endDate=self.last,
                        activityType="running",
                        excludeChildren="true",
                        start=int(locator.split(":")[1]),
                        limit=self.page_size,
                    )
                )
            )
        if not re.fullmatch("[0-9]+", locator):
            raise PilotError("invalid_id")
        if kind == "original":
            return "/download-service/files/activity/" + locator
        return "/activity-service/activity/" + locator + ("/workouts" if kind == "workouts" else "")


@dataclass(frozen=True)
class Response:
    status: int
    data: bytes = field(default=b"", repr=False)
    delay: float = 0


def key() -> str:
    try:
        path = Path(os.environ["METRON_GARMIN_API_KEY_FILE"])
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_size > 8192
            ):
                raise PilotError("unsafe_key_file")
            value = stream.read(8193).strip()
    except KeyError, OSError, ValueError:
        raise PilotError("key_file_unavailable") from None
    if not re.fullmatch(rb"[!-~]{1,8192}", value):
        raise PilotError("invalid_key")
    return value.decode("ascii")


def retry_delay(header: str | None) -> float:
    if not header:
        return 0
    if header.isdecimal():
        return min(float(header), 31536000)
    try:
        return max(0, (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
    except TypeError, ValueError, OverflowError:
        return 0


def request(path: str, token: str | None, deadline: float) -> Response:
    auth = "Bearer " + token if token else "ApiKey " + key()
    limit = 16384 if not token else MAX_BYTES if path.startswith("/download-") else 4 * 1024 * 1024
    connection = HTTPSConnection(HOST, timeout=min(15, max(0.1, deadline - time.monotonic())))
    try:
        connection.request("GET" if token else "POST", path, headers={"Authorization": auth})
        with connection.getresponse() as response:
            if response.status != 200:
                return Response(
                    response.status, delay=retry_delay(response.getheader("Retry-After"))
                )
            if response.length is not None and response.length > limit:
                raise PilotError("oversized_response")
            data = bytearray()
            while True:
                if time.monotonic() >= deadline:
                    raise PilotError("deadline")
                chunk = response.read1(min(65536, limit + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > limit:
                    raise PilotError("oversized_response")
            if response.length or not data:
                raise PilotError("incomplete_response")
            return Response(200, bytes(data))
    except OSError, HTTPException:
        return Response(0)
    finally:
        connection.close()
