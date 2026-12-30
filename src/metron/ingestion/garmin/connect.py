"""Decode archived Connect evidence without network or storage dependencies."""

import json
import math
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from metron.domain.summary import Summary
from metron.ingestion.garmin.personal import PilotError, Window

VERSION = "connect-v1"


def decode(data: bytes, expected: type):
    try:
        value = json.loads(data)
    except ValueError, RecursionError:
        raise PilotError("invalid_json") from None
    if not isinstance(value, expected):
        raise PilotError("invalid_response")
    return value


def route_environment(row: dict) -> str | None:
    """Project an environment label from listing evidence without retaining coordinates."""
    activity_type = row.get("activityType")
    key = activity_type.get("typeKey") if isinstance(activity_type, dict) else None
    if key == "treadmill_running":
        return "treadmill"
    if key == "trail_running":
        return "trail"
    latitude, longitude = row.get("startLatitude"), row.get("startLongitude")
    if (
        isinstance(latitude, (int, float))
        and not isinstance(latitude, bool)
        and isinstance(longitude, (int, float))
        and not isinstance(longitude, bool)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
        and (latitude, longitude) != (0, 0)
    ):
        return "outdoor"
    return None


def identifier(value) -> str:
    if type(value) is not int or not 0 < value < 2**63:
        raise PilotError("invalid_id")
    return str(value)


@dataclass(frozen=True)
class Entry:
    page: UUID
    position: int
    row: dict

    def check(self, window: Window) -> str:
        try:
            day = date.fromisoformat(self.row["startTimeLocal"][:10]).isoformat()
        except KeyError, TypeError, ValueError:
            raise PilotError("invalid_local_date") from None
        if not window.first <= day <= window.last:
            raise PilotError("outside_window")
        return identifier(self.row.get("activityId"))

    def owner(self) -> str:
        return identifier(self.row.get("ownerId"))

    def validate(self, detail: dict) -> None:
        if identifier(detail.get("activityId")) != identifier(self.row.get("activityId")):
            raise PilotError("id_conflict")
        if identifier(detail.get("userProfileId")) != self.owner():
            raise PilotError("owner_conflict")
        if (
            self.row.get("isParent")
            or self.row.get("parentId")
            or detail.get("parentId")
            or detail.get("isMultiSportParent")
        ):
            raise PilotError("multisport_review")


def evidence(search: dict, detail: dict, workouts: list | None) -> str:
    summary = detail.get("summaryDTO")
    meta = detail.get("metadataDTO") or {}
    if not isinstance(summary, dict) or not isinstance(meta, dict):
        raise PilotError("invalid_detail")

    def number(row, key):
        value = row.get(key)
        if value is not None and (
            type(value) not in (int, float) or not 0 <= value <= 1e15 or not math.isfinite(value)
        ):
            raise PilotError("invalid_measurement")
        return value

    moving = number(summary, "movingDuration")
    values = {
        "moving_duration_s": moving if moving is not None else number(search, "movingDuration"),
        "moving_source": "detail"
        if moving is not None
        else "search"
        if search.get("movingDuration") is not None
        else None,
        "avg_cadence_steps_min": number(summary, "averageRunCadence"),
        "vendor_vo2max": number(search, "vO2MaxValue"),
        "name": detail.get("activityName"),
        "description": detail.get("description"),
        "workouts": workouts,
        **{field: summary.get(field) for field in ("startTimeGMT", "startTimeLocal")},
        **{field: meta.get(field) for field in ("trimmed", "manualActivity")},
        **{
            field: number(summary, field)
            for field in (
                "distance",
                "duration",
                "elapsedDuration",
                "averageHR",
                "maxHR",
                "directWorkoutRpe",
                "directWorkoutFeel",
                "perceivedWorkoutEffort",
            )
        },
    }
    try:
        return json.dumps(values, sort_keys=True, allow_nan=False)
    except ValueError, RecursionError:
        raise PilotError("invalid_detail") from None


def overlay(summary: Summary, evidence_json: str) -> Summary:
    data = json.loads(evidence_json)
    updates = {
        key: data[key]
        for key in ("moving_duration_s", "avg_cadence_steps_min")
        if data[key] is not None
    }
    notes = tuple(n for n in summary.field_notes if n.field not in updates)
    return summary.model_copy(update={**updates, "field_notes": notes})
