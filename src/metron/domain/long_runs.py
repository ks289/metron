"""Eligibility and paired steady-window measurements for long running sessions."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import fsum

VERSION = "long-run-comparisons-v1"
WARMUP_S = 900
WINDOW_S = 1200
MIN_COVERAGE = 0.8
MAX_GRADE_DIFFERENCE = 0.015


def eligibility(
    distance: float | None,
    timer: float | None,
    typical_distance: float | None,
    typical_timer: float | None,
    purpose: str | None,
    review: str | None,
) -> tuple[str, ...]:
    if review == "long_run_excluded":
        return ()
    reasons = []
    if review == "long_run_included":
        reasons.append("athlete_included")
    if purpose in {"Long run", "Easy long run"}:
        reasons.append("intended_long_run")
    if distance is not None and distance > 20_000:
        reasons.append("distance_over_20km")
    if timer is not None and timer >= 7200:
        reasons.append("time_at_least_two_hours")
    if (
        timer is not None
        and distance is not None
        and typical_distance
        and typical_timer
        and timer >= max(4500, 1.45 * typical_timer)
        and distance >= 1.45 * typical_distance
    ):
        reasons.append("relative_to_prior_training")
    return tuple(reasons)


@dataclass(frozen=True)
class Piece:
    first: float
    end: float
    metres: float | None
    hr: float | None
    ascent: float | None
    descent: float | None

    @property
    def seconds(self) -> float:
        return self.end - self.first


@dataclass(frozen=True)
class Window:
    first: float
    end: float
    paired_s: float
    pace_s_km: float | None
    hr: float | None
    ascent_per_m: float | None
    descent_per_m: float | None
    moving_pace_s_km: float | None


@dataclass(frozen=True)
class Drift:
    early: Window | None = None
    late: Window | None = None
    percent: float | None = None
    pace_fade_s_km: float | None = None
    pace_change_at_similar_hr: float | None = None
    hr_change_at_similar_pace: float | None = None
    reason: str | None = None
    qualification: str | None = None


def measure(pieces: Sequence[Piece], first: float, end: float) -> Window:
    covered = metres = integral = movement_m = movement_s = grade_m = up = down = 0.0
    for piece in pieces:
        seconds = min(end, piece.end) - max(first, piece.first)
        if seconds <= 0 or piece.metres is None or piece.metres <= 0:
            continue
        part = piece.metres * seconds / piece.seconds
        movement_m += part
        movement_s += seconds
        if piece.ascent is not None and piece.descent is not None:
            grade_m += part
            up += piece.ascent * seconds / piece.seconds
            down += piece.descent * seconds / piece.seconds
        if piece.hr is not None:
            covered += seconds
            metres += part
            integral += piece.hr * seconds
    return Window(
        first,
        end,
        covered,
        1000 * covered / metres if metres else None,
        integral / covered if covered else None,
        up / grade_m if grade_m and grade_m >= MIN_COVERAGE * movement_m else None,
        down / grade_m if grade_m and grade_m >= MIN_COVERAGE * movement_m else None,
        1000 * movement_s / movement_m if movement_s >= MIN_COVERAGE * (end - first) else None,
    )


def check_windows(early: Window, late: Window, *, treadmill: bool) -> Drift:
    if (
        min(early.paired_s, late.paired_s) < MIN_COVERAGE * WINDOW_S
        or not early.pace_s_km
        or not late.pace_s_km
        or not early.hr
        or not late.hr
    ):
        return Drift(early, late, reason="insufficient_paired_coverage")
    grade = (early.ascent_per_m, late.ascent_per_m, early.descent_per_m, late.descent_per_m)
    known_grade = None not in grade
    if (
        not treadmill
        and known_grade
        and (
            abs((grade[0] or 0) - (grade[1] or 0)) > MAX_GRADE_DIFFERENCE
            or abs((grade[2] or 0) - (grade[3] or 0)) > MAX_GRADE_DIFFERENCE
        )
    ):
        return Drift(early, late, reason="grade_changed")
    pace_fade = late.pace_s_km - early.pace_s_km
    hr_change = late.hr - early.hr
    if abs(pace_fade) / early.pace_s_km > 0.18:
        return Drift(early, late, reason="pace_pattern_changed")
    return Drift(
        early,
        late,
        100 * (1 - early.pace_s_km * early.hr / (late.pace_s_km * late.hr)),
        pace_fade,
        pace_fade if abs(hr_change) <= 3 else None,
        hr_change if abs(pace_fade) / early.pace_s_km <= 0.03 else None,
        qualification="grade_unavailable" if not treadmill and not known_grade else None,
    )


def choose_windows(
    chunks: Sequence[Sequence[Piece]], allowed: Sequence[tuple[float, float]], *, treadmill: bool
) -> Drift:
    # Use the longest uninterrupted eligible span, breaking ties by earliest start.
    spans = [
        (min(chunk[-1].end, end), max(chunk[0].first, first), chunk)
        for chunk in chunks
        if chunk
        for first, end in allowed
        if min(chunk[-1].end, end) - max(chunk[0].first, first) >= 2 * WINDOW_S
    ]
    if not spans:
        return Drift(reason="no_comparable_steady_windows")
    end, first, chunk = max(spans, key=lambda span: (span[0] - span[1], -span[1]))
    return check_windows(
        measure(chunk, first, first + WINDOW_S),
        measure(chunk, end - WINDOW_S, end),
        treadmill=treadmill,
    )


def total(values: Sequence[float | None]) -> float | None:
    return (
        fsum(value for value in values if value is not None)
        if values and None not in values
        else None
    )
