"""Paired observation selection, period comparisons and validated interpolation."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from math import floor
from statistics import median
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from metron.domain import long_runs as rules

VERSION = "paired-efficiency-v1"
WINDOW_S = 1200
MIN_RUNS = 3
GRADE = rules.MAX_GRADE_DIFFERENCE
Axis = Literal["hr", "pace"]
Terrain = Literal["lower_climbing", "rolling", "unknown", "treadmill"]


class Point(BaseModel):
    id: UUID
    session_id: UUID
    day: date
    title: str
    environment: str
    terrain: Terrain
    selection: int
    window: rules.Window
    override_revision: int | None = None
    distance_m: float | None = None
    avg_hr_bpm: int | None = None


class Band(BaseModel):
    first: int
    end: int
    recent_count: int
    previous_count: int
    recent_input: float | None
    previous_input: float | None
    recent_value: float | None
    previous_value: float | None
    recent_range: tuple[float, float] | None
    previous_range: tuple[float, float] | None
    change: float | None
    reason: str | None


class Curve(BaseModel):
    points: list[tuple[float, float]]
    checked_runs: int
    band_error: float
    curve_error: float


class Periods(BaseModel):
    previous_first: date
    recent_first: date
    through: date


def periods(through: date, days: int) -> Periods:
    return Periods(
        recent_first=through - timedelta(days=days - 1),
        previous_first=through - timedelta(days=2 * days - 1),
        through=through,
    )


def terrain(window: rules.Window, treadmill: bool) -> Terrain:
    if treadmill:
        return "treadmill"
    ascent, descent = window.ascent_per_m, window.descent_per_m
    if ascent is None or descent is None:
        return "unknown"
    return "rolling" if max(ascent, descent) >= GRADE else "lower_climbing"


def corrected(
    pieces: Sequence[rules.Piece], edits: Sequence[tuple[float, float, float]]
) -> list[rules.Piece]:
    """Apply a paced lap only to moving intervals fully inside that lap."""
    return [
        replace(piece, metres=1000 * piece.seconds / pace)
        if piece.metres
        and (
            pace := next(
                (pace for start, end, pace in edits if start <= piece.first and piece.end <= end),
                None,
            )
        )
        else piece
        for piece in pieces
    ]


def first_steady(
    chunks: Sequence[Sequence[rules.Piece]],
    allowed: Sequence[tuple[float, float]],
    size: int,
) -> tuple[rules.Window | None, str]:
    reason = "short_steady_span"
    for chunk in chunks:
        for low, high in allowed:
            first = max(chunk[0].first, low)
            last = min(chunk[-1].end, high)
            while first + size <= last:
                middle = first + size / 2
                a = rules.measure(chunk, first, middle)
                b = rules.measure(chunk, middle, first + size)
                if min(a.paired_s, b.paired_s) < rules.MIN_COVERAGE * size / 2:
                    reason = "insufficient_paired_coverage"
                elif a.pace_s_km and b.pace_s_km:
                    grade_pairs = (
                        (a.ascent_per_m, b.ascent_per_m),
                        (a.descent_per_m, b.descent_per_m),
                    )
                    if abs(b.pace_s_km / a.pace_s_km - 1) <= 0.08 and all(
                        x is None or y is None or abs(x - y) <= GRADE for x, y in grade_pairs
                    ):
                        return rules.measure(chunk, first, first + size), ""
                    reason = "changing_pace_or_grade"
                first += 300
    return None, reason


def coordinates(point: Point, axis: Axis) -> tuple[float, float]:
    pace, hr = point.window.pace_s_km, point.window.hr
    assert pace is not None and hr is not None
    return (hr, pace) if axis == "hr" else (pace, hr)


def bucket(points: Sequence[Point], axis: Axis, width: int):
    bins: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for point in points:
        x, y = coordinates(point, axis)
        bins[floor(x / width) * width].append((x, y))
    return bins


def summaries(previous: Sequence[Point], recent: Sequence[Point], axis: Axis, width: int):
    a, b = bucket(previous, axis, width), bucket(recent, axis, width)
    result = []
    for key in sorted(a.keys() | b.keys()):
        old, new = a[key], b[key]
        old_x = median(x for x, _ in old) if old else None
        new_x = median(x for x, _ in new) if new else None
        old_y = median(y for _, y in old) if old else None
        new_y = median(y for _, y in new) if new else None
        reason = None
        if min(len(old), len(new)) < MIN_RUNS:
            reason = "too_few_runs"
        elif (
            old_x is not None
            and new_x is not None
            and abs(new_x - old_x) > (3 if axis == "hr" else 5)
        ):
            reason = "different_typical_effort"
        result.append(
            Band(
                first=key,
                end=key + width,
                recent_count=len(new),
                previous_count=len(old),
                recent_input=new_x,
                previous_input=old_x,
                recent_value=new_y,
                previous_value=old_y,
                recent_range=(min(y for _, y in new), max(y for _, y in new)) if new else None,
                previous_range=(min(y for _, y in old), max(y for _, y in old)) if old else None,
                change=new_y - old_y
                if reason is None and new_y is not None and old_y is not None
                else None,
                reason=reason,
            )
        )
    return result


def knots(bins: dict[int, list[tuple[float, float]]], width: int):
    # A missing band breaks the curve. Use the longest contiguous supported segment.
    groups: list[list[tuple[float, float]]] = []
    previous = None
    for start, pairs in sorted(bins.items()):
        if len(pairs) < MIN_RUNS:
            continue
        if previous is None or start - previous != width:
            groups.append([])
        groups[-1].append((median(x for x, _ in pairs), median(y for _, y in pairs)))
        previous = start
    return max(groups, key=len, default=[])


def interpolate(points: Sequence[tuple[float, float]], x: float) -> float | None:
    for (a, y), (b, z) in zip(points, points[1:], strict=False):
        if a <= x <= b:
            return y + (z - y) * (x - a) / (b - a)
    return None


def validation(points: list[Point], axis: Axis, width: int) -> Curve | None:
    """Compare on identical held-out sessions. Never extrapolate or join gaps."""
    fitted = knots(bucket(points, axis, width), width)
    if len(fitted) < 2:
        return None
    band_errors, curve_errors = [], []
    for i, held in enumerate(points):
        x, y = coordinates(held, axis)
        bins = bucket(points[:i] + points[i + 1 :], axis, width)
        band = bins[floor(x / width) * width]
        guess = interpolate(knots(bins, width), x)
        if guess is not None and len(band) >= MIN_RUNS:
            band_errors.append(abs(y - median(v for _, v in band)))
            curve_errors.append(abs(y - guess))
    if len(curve_errors) < 5:
        return None
    return Curve(
        points=fitted,
        checked_runs=len(curve_errors),
        band_error=median(band_errors),
        curve_error=median(curve_errors),
    )


def shared_curves(previous: list[Point], recent: list[Point], axis: Axis, width: int):
    curves = [validation(group, axis, width) for group in (previous, recent)]
    if any(c is None or c.curve_error >= c.band_error for c in curves):
        return []
    a, b = [c for c in curves if c]
    lo = max(a.points[0][0], b.points[0][0])
    hi = min(a.points[-1][0], b.points[-1][0])
    if lo >= hi:
        return []
    return [
        [
            (x, y)
            for x in sorted({lo, hi, *(x for x, _ in curve.points if lo < x < hi)})
            if (y := interpolate(curve.points, x)) is not None
        ]
        for curve in (a, b)
    ]
