"""Calendar and trailing aggregates over an explicitly covered daily ledger."""

from dataclasses import dataclass
from datetime import date
from math import fsum
from statistics import pstdev

from metron.domain.training_summary import DAY, Bounds


@dataclass(frozen=True)
class Daily:
    value: float | None
    complete: bool
    covered_s: float | None = None
    timer_s: float | None = None
    profiles: tuple[int, ...] = ()
    rest: bool = False


UNKNOWN_DAY = Daily(None, False)


@dataclass(frozen=True)
class Point:
    first: date
    last: date
    through: date
    value: float | None
    known_days: int
    complete_days: int
    days: int
    partial: bool
    covered_s: float | None
    timer_s: float | None
    profiles: tuple[int, ...]


def trailing(end: date, width: int) -> Bounds:
    return Bounds(end - (width - 1) * DAY, end + DAY)


def aggregate(ledger: dict[date, Daily], span: Bounds, cutoff: date) -> Point:
    through = span.through(cutoff)
    length = (through - span.first).days + 1
    days = [ledger.get(span.first + i * DAY, UNKNOWN_DAY) for i in range(length)]
    known = [d.value for d in days if d.value is not None]
    closed = sum(d.complete for d in days)
    measured = any(d.value is not None and not d.rest for d in days)
    covered = [d.covered_s for d in days if d.covered_s is not None]
    timers = [d.timer_s for d in days if d.timer_s is not None]
    return Point(
        span.first,
        span.end - DAY,
        through,
        fsum(known) if measured or closed == length else None,
        len(known),
        closed,
        length,
        closed != length or through < span.end - DAY,
        fsum(covered) if covered else None,
        fsum(timers) if timers else None,
        tuple(sorted({version for day in days for version in day.profiles})),
    )


def mean(point: Point) -> float | None:
    if point.partial or point.value is None or len(point.profiles) > 1:
        return None
    return point.value / point.days


@dataclass(frozen=True)
class Week:
    point: Point
    monotony: float | None = None
    strain: float | None = None


def variability(ledger: dict[date, Daily], point: Point) -> Week:
    average = mean(point)
    if average is None or point.days != 7 or point.value is None:
        return Week(point)
    values = [ledger[point.first + i * DAY].value for i in range(7)]
    deviation = pstdev(value for value in values if value is not None)
    if not deviation:
        return Week(point)
    monotony = average / deviation
    return Week(point, monotony, point.value * monotony)
