"""Recording-grain calendar aggregation without storage or display rounding."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import fsum
from typing import Literal

Method = Literal["week", "month"]
VERSION = "calendar-recordings-v1"
DAY = timedelta(days=1)


def month_after(day: date) -> date:
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def start_of(day: date, method: Method) -> date:
    return day - day.weekday() * DAY if method == "week" else day.replace(day=1)


@dataclass(frozen=True)
class Bounds:
    first: date
    end: date

    def through(self, as_of: date) -> date:
        return min(self.end - DAY, as_of)


def periods(as_of: date, method: Method, count: int) -> list[Bounds]:
    start = start_of(as_of, method)
    result = []
    for _ in range(count):
        end = start + 7 * DAY if method == "week" else month_after(start)
        result.append(Bounds(start, end))
        start = start_of(start - DAY, method)
    return result


@dataclass(frozen=True)
class Contribution:
    day: date
    distance_m: float | None
    timer_s: float | None
    elapsed_s: float | None
    elevation_m: float | None


@dataclass(frozen=True)
class Metric:
    value: float | None
    known: int
    eligible: int


@dataclass(frozen=True)
class Coverage:
    checked: int
    provisional: int
    unchecked: int
    unresolved: int
    oldest_check: datetime | None
    newest_check: datetime | None


@dataclass(frozen=True)
class Period:
    first: date
    last: date
    through: date
    in_progress: bool
    recordings: int
    running_days: int
    distance_m: Metric
    timer_s: Metric
    elapsed_s: Metric
    elevation_m: Metric
    coverage: Coverage


def total(values, *, checked_empty: bool) -> Metric:
    known = [value for value in values if value is not None]
    value = fsum(known) if known or checked_empty else None
    return Metric(value, len(known), len(values))


def summarise(
    bounds: list[Bounds],
    as_of: date,
    rows: list[Contribution],
    checks: dict[date, tuple[bool, bool, datetime]],
    issues: dict[date, set[str]],
    *,
    today: date,
    open_unknown: bool,
) -> list[Period]:
    result = []
    for span in bounds:
        through = span.through(as_of)
        days = [span.first + i * DAY for i in range((through - span.first).days + 1)]
        selected = [row for row in rows if span.first <= row.day <= through]
        observed = [checks[day] for day in days if day in checks]
        times = [entry[2] for entry in observed]
        provisional = sum(checks[day][0] or day == today for day in days if day in checks)
        unresolved = len(set().union(*(issues.get(day, set()) for day in days)))
        coverage = Coverage(
            checked=len(observed) - provisional,
            provisional=provisional,
            unchecked=len(days) - len(observed),
            unresolved=unresolved,
            oldest_check=min(times, default=None),
            newest_check=max(times, default=None),
        )
        in_progress = through < span.end - DAY or through == today
        empty = (
            not selected
            and not in_progress
            and not open_unknown
            and coverage.checked == len(days)
            and not unresolved
            and not any(occupied for _, occupied, _ in observed)
        )
        result.append(
            Period(
                span.first,
                span.end - DAY,
                through,
                in_progress,
                len(selected),
                len({r.day for r in selected}),
                total([r.distance_m for r in selected], checked_empty=empty),
                total([r.timer_s for r in selected], checked_empty=empty),
                total([r.elapsed_s for r in selected], checked_empty=empty),
                total([r.elevation_m for r in selected], checked_empty=empty),
                coverage,
            )
        )
    return result
