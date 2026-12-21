"""Convert scaled FIT messages in source order, without interpolation."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import NamedTuple

from metron.domain.summary import Summary
from metron.ingestion.garmin import fit, mapping

VERSION = "fit-detail-v1"


class Lap(NamedTuple):
    seq: int
    source_index: int | None
    start_at: datetime | None
    end_at: datetime | None
    distance_m: float | None
    timer_s: float | None
    elapsed_s: float | None
    avg_hr_bpm: int | None
    max_hr_bpm: int | None
    intensity: str | None
    workout_step_index: int | None
    avg_cadence_steps_min: float | None


class Sample(NamedTuple):
    seq: int
    recorded_at: datetime | None
    distance_m: float | None
    speed_m_s: float | None
    altitude_m: float | None
    hr_bpm: int | None
    power_w: int | None
    cadence_steps_min: float | None
    vertical_oscillation_mm: float | None
    ground_contact_time_ms: float | None
    step_length_mm: float | None


class TimerEvent(NamedTuple):
    seq: int
    event_index: int
    recorded_at: datetime | None
    event_type: str | None
    status: str


class Issue(NamedTuple):
    section: str
    field_name: str
    first_seq: int
    last_seq: int
    code: str
    severity: str


@dataclass(frozen=True)
class Recording:
    summary: Summary
    laps: list[Lap]
    samples: list[Sample]
    events: list[TimerEvent]
    issues: list[Issue]
    offset: int | None

    def sections(self) -> dict[str, list]:
        return {
            "activity_lap": self.laps,
            "activity_sample": self.samples,
            "timer_event": self.events,
            "processing_issue": self.issues,
        }


def decode(data: bytes) -> Recording:
    messages = fit.messages_from(data)
    summary = mapping.map_session(messages["session_mesgs"][0])
    return convert(summary, messages)


def convert(summary: Summary, messages: dict) -> Recording:
    spans = defaultdict(list)

    def flag(section, field, index, code):
        ranges = spans[section, field, code]
        if ranges and ranges[-1][1] + 1 == index:
            ranges[-1][1] = index
        else:
            ranges.append([index, index])

    def stamp(row, key, section, index):
        value = row.get(key)
        if isinstance(value, datetime) and value.utcoffset() is not None:
            return value
        flag(section, key, index, "absent" if value is None else "invalid")

    def number(row, key, section, index, *, negative=False):
        value = row.get(key)
        if value is None:
            flag(section, key, index, "absent")
        elif (
            type(value) not in (float, int)
            or not isfinite(value)
            or (value < 0 and not negative)
            or ("heart_rate" in key and value == 0)
        ):
            flag(section, key, index, "invalid")
        else:
            return value

    def cadence(row, section, index, base, fraction):
        whole = number(row, base, section, index)
        part = number(row, fraction, section, index)
        if whole is None or part is None:
            return None
        if part >= 1:
            flag(section, fraction, index, "invalid")
            return None
        return 2 * (whole + part)

    laps = []
    for i, row in enumerate(messages.get("lap_mesgs", [])):
        laps.append(
            Lap(
                i,
                row.get("message_index"),
                stamp(row, "start_time", "lap", i),
                stamp(row, "timestamp", "lap", i),
                *(
                    number(row, key, "lap", i)
                    for key in (
                        "total_distance",
                        "total_timer_time",
                        "total_elapsed_time",
                        "avg_heart_rate",
                        "max_heart_rate",
                    )
                ),
                row.get("intensity"),
                row.get("wkt_step_index"),
                cadence(row, "lap", i, "avg_running_cadence", "avg_fractional_cadence"),
            )
        )

    def enhanced(row, key, index):
        value = number(row, "enhanced_" + key, "sample", index, negative=key == "altitude")
        if value is None and row.get(key) is not None:
            flag("sample", key, index, "fallback")
            return number(row, key, "sample", index, negative=key == "altitude")
        return value

    samples = []
    previous = last_distance = None
    for i, row in enumerate(messages.get("record_mesgs", [])):
        at = stamp(row, "timestamp", "sample", i)
        distance = number(row, "distance", "sample", i)
        if at and previous:
            delta = (at - previous).total_seconds()
            if delta != 1:
                flag(
                    "sample",
                    "timestamp",
                    i,
                    "gap" if delta > 1 else "duplicate" if delta == 0 else "reversal",
                )
        if distance is not None:
            if last_distance is not None and distance < last_distance:
                flag("sample", "distance", i, "reset")
            last_distance = distance
        previous = at
        samples.append(
            Sample(
                i,
                at,
                distance,
                enhanced(row, "speed", i),
                enhanced(row, "altitude", i),
                number(row, "heart_rate", "sample", i),
                number(row, "power", "sample", i),
                cadence(row, "sample", i, "cadence", "fractional_cadence"),
                *(
                    number(row, key, "sample", i)
                    for key in ("vertical_oscillation", "stance_time", "step_length")
                ),
            )
        )

    events = []
    opened = None
    for index, row in enumerate(messages.get("event_mesgs", [])):
        if row.get("event") != "timer":
            continue
        i = len(events)
        kind = row.get("event_type")
        status = "unknown"
        if kind == "start":
            status = "start"
            if opened is not None:
                flag("timer", "start", opened, "unpaired")
            opened = i
        elif kind in ("stop", "stop_all", "stop_disable", "stop_disable_all"):
            status = "stop"
            if opened is None:
                flag("timer", "stop", i, "unpaired")
            opened = None
        else:
            flag("timer", "event_type", i, "unsupported")
        events.append(TimerEvent(i, index, stamp(row, "timestamp", "timer", i), kind, status))
    if opened is not None:
        flag("timer", "start", opened, "unpaired")
    issues = [
        Issue(
            section,
            field,
            start,
            end,
            code,
            "info" if code in ("absent", "fallback", "gap") else "warning",
        )
        for (section, field, code), ranges in spans.items()
        for start, end in ranges
    ]
    offset = None
    for row in messages.get("activity_mesgs", []):
        local, utc = row.get("local_timestamp"), row.get("timestamp")
        # The SDK leaves local_date_time as seconds from the FIT epoch.
        if isinstance(local, int):
            local = datetime(1989, 12, 31) + timedelta(seconds=local)
        if isinstance(local, datetime) and isinstance(utc, datetime):
            diff = (local.replace(tzinfo=None) - utc.replace(tzinfo=None)).total_seconds()
            if abs(diff) <= 14 * 3600:
                offset = int(diff)
    return Recording(summary, laps, samples, events, issues, offset)
