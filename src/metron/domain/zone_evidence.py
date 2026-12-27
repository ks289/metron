"""Transparent evidence screening. Observations here are not threshold estimates."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite

from metron.domain import intensity

VERSION = "starting-zone-evidence-v1"
LOOKBACK_DAYS = 84
WINDOW_S = 1200
MAX_HALF_SPEED_DIFFERENCE = 0.05


def plausible_match(
    race_day: date,
    official_m: float,
    official_s: float,
    local_day: date | None,
    recording_m: float | None,
    elapsed_s: float | None,
    timer_s: float | None,
) -> bool:
    return (
        local_day == race_day
        and recording_m is not None
        and abs(recording_m - official_m) <= official_m * 0.05
        and any(
            value is not None and abs(value - official_s) <= official_s * 0.03
            for value in (elapsed_s, timer_s)
        )
    )


@dataclass(frozen=True)
class Window:
    start_at: datetime
    seconds: float
    pace_s_km: float
    hr_bpm: float | None
    hr_covered_s: float
    altitude_span_m: float | None
    half_speed_difference: float
    hr_half_change: float | None = None


def observations(
    samples: Sequence[intensity.Sample],
    events: Sequence[intensity.Event],
    timer: float | None,
) -> tuple[Window | None, str | None]:
    windows, reason = intensity.active_windows(events, timer)
    if reason:
        return None, reason
    found = max(steady_windows(samples, windows), key=lambda item: -item.pace_s_km, default=None)
    return (found, None) if found else (None, "no_steady_covered_window")


def steady_windows(
    samples: Sequence[intensity.Sample], windows: Sequence[intensity.Interval]
) -> Iterator[Window]:
    start = previous_end = None
    seconds = metres = first_half_m = hr_sum = hr_time = 0.0
    lowest = highest = None
    altitude_complete = True
    first_hr_sum = first_hr_time = 0.0
    for delta, a, b in intensity.intervals(samples, windows):
        valid_speed = (
            a.speed is not None and intensity.usable(a.speed) and intensity.usable(b.speed)
        )
        if a.at != previous_end or not valid_speed or seconds + delta > WINDOW_S:
            start = None
            seconds = metres = first_half_m = hr_sum = hr_time = 0.0
            lowest = highest = None
            altitude_complete = True
            first_hr_sum = first_hr_time = 0.0
        previous_end = b.at
        if not valid_speed or a.speed is None or a.at is None:
            continue
        if start is None:
            start = a.at
        first_half = max(0, min(delta, WINDOW_S / 2 - seconds))
        first_half_m += a.speed * first_half
        metres += a.speed * delta
        seconds += delta
        if a.hr is not None and intensity.usable(a.hr) and intensity.usable(b.hr):
            hr_sum += a.hr * delta
            hr_time += delta
            first_hr_sum += a.hr * first_half
            first_hr_time += first_half
        for altitude in (a.altitude, b.altitude):
            if altitude is None or not isfinite(altitude):
                altitude_complete = False
            else:
                lowest = altitude if lowest is None else min(lowest, altitude)
                highest = altitude if highest is None else max(highest, altitude)
        if seconds == WINDOW_S:
            difference = abs(metres - 2 * first_half_m) / (metres / 2)
            if difference <= MAX_HALF_SPEED_DIFFERENCE:
                later_hr_time = hr_time - first_hr_time
                change = None
                if min(first_hr_time, later_hr_time) >= 0.95 * WINDOW_S / 2:
                    change = ((hr_sum - first_hr_sum) / later_hr_time) / (
                        first_hr_sum / first_hr_time
                    ) - 1
                yield Window(
                    start,
                    seconds,
                    1000 * seconds / metres,
                    hr_sum / hr_time if hr_time else None,
                    hr_time,
                    highest - lowest
                    if altitude_complete and lowest is not None and highest is not None
                    else None,
                    difference,
                    change,
                )
