"""Session-only mappings from scaled Garmin SDK fields."""

from collections.abc import Mapping
from datetime import UTC, datetime
from math import isfinite

from metron.domain.summary import FieldNote, Summary

VERSION = "fit-session-v1"


class MappingError(Exception):
    """Stable processing code with no source data."""


def map_session(session: Mapping[str, object]) -> Summary:
    if session.get("sport") != "running":
        raise MappingError("unsupported_sport")
    start = session.get("start_time")
    if not isinstance(start, datetime) or start.utcoffset() is None:
        raise MappingError("invalid_start")
    notes: list[FieldNote] = []

    def note(field: str, code: str, source: str) -> None:
        notes.append(FieldNote.model_validate(dict(field=field, code=code, source_field=source)))

    def number(field: str, key: str) -> float | None:
        value = session.get(key)
        if value is None:
            note(field, "absent", key)
        elif (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not 0 <= value
            or not isfinite(value)
        ):
            note(field, "invalid", key)
        else:
            return value
        return None

    def bpm(prefix: str) -> int | None:
        field = f"{prefix}_hr_bpm"
        key = f"{prefix}_heart_rate"
        value = number(field, key)
        if value is None:
            return None
        if value == 0 or not float(value).is_integer():
            note(field, "invalid", key)
            return None
        return int(value)

    def cadence(prefix: str) -> float | None:
        field = f"{prefix}_cadence_steps_min"
        base = number(field, f"{prefix}_running_cadence")
        key = f"{prefix}_fractional_cadence"
        fraction = number(field, key)
        if base is None or fraction is None:
            return None
        if fraction >= 1:
            note(field, "invalid", key)
            return None
        return 2 * (base + fraction)

    def speed(prefix: str) -> float | None:
        field = f"{prefix}_speed_m_s"
        key = f"{prefix}_speed"
        value = number(field, f"enhanced_{key}")
        if value is None and session.get(key) is not None:
            value = number(field, key)
            if value is not None:
                note(field, "fallback", key)
        return value

    subtype = session.get("sub_sport")
    if not isinstance(subtype, str):
        note("subtype", "absent" if subtype is None else "unsupported", "sub_sport")
        subtype = None
    indoor = {"treadmill": True, "indoor_running": True, "street": False, "trail": False}.get(
        subtype or ""
    )
    if indoor is None:
        note("indoor", "unsupported", "sub_sport")
    timer = number("timer_duration_s", "total_timer_time")
    elapsed = number("elapsed_duration_s", "total_elapsed_time")
    if timer is not None and elapsed is not None and elapsed < timer:
        note("elapsed_duration_s", "conflicting", "total_elapsed_time")
        note("timer_duration_s", "conflicting", "total_timer_time")
    note("moving_duration_s", "not_fetched", "movingDuration")
    return Summary(
        sport="running",
        start_at_utc=start.astimezone(UTC),
        subtype=subtype,
        indoor=indoor,
        distance_m=number("distance_m", "total_distance"),
        timer_duration_s=timer,
        elapsed_duration_s=elapsed,
        moving_duration_s=None,
        avg_hr_bpm=bpm("avg"),
        max_hr_bpm=bpm("max"),
        avg_speed_m_s=speed("avg"),
        max_speed_m_s=speed("max"),
        elevation_gain_m=number("elevation_gain_m", "total_ascent"),
        elevation_loss_m=number("elevation_loss_m", "total_descent"),
        avg_cadence_steps_min=cadence("avg"),
        max_cadence_steps_min=cadence("max"),
        workout_rpe_raw=number("workout_rpe_raw", "workout_rpe"),
        workout_feel_raw=number("workout_feel_raw", "workout_feel"),
        field_notes=tuple(notes),
    )
