"""Explainable matching and observations over verified personal history."""

from dataclasses import dataclass
from datetime import date
from math import fsum
from statistics import median

from metron.domain.training_summary import DAY, Period

VERSION = "training-insights-v1"


@dataclass(frozen=True)
class Prescription:
    shape: str
    environment: str
    pace_basis: str
    work: tuple[float, ...]
    work_unit: str
    recovery: tuple[float, ...]
    recovery_type: str


@dataclass(frozen=True)
class Similarity:
    differences: tuple[str, ...]
    distance: float

    @property
    def close(self) -> bool:
        return not self.differences


def relative(anchor: float, candidate: float) -> float:
    return abs(candidate - anchor) / anchor


def similarity(anchor: Prescription, candidate: Prescription) -> Similarity | None:
    if anchor.shape != candidate.shape or not anchor.work or not candidate.work:
        return None
    differences = []
    if "unknown" in (anchor.environment, candidate.environment):
        differences.append("environment_unknown")
    elif anchor.environment != candidate.environment:
        differences.append("different_environment")
    if "unknown" in (anchor.pace_basis, candidate.pace_basis):
        differences.append("pace_source_unknown")
    elif anchor.pace_basis != candidate.pace_basis:
        differences.append("different_pace_source")
    score = 1.0
    if anchor.work_unit != candidate.work_unit:
        differences.append("different_repeat_basis")
    else:
        score = relative(median(anchor.work), median(candidate.work))
        if score > 0.15 or any(
            relative(a, b) > 0.15 for a, b in zip(anchor.work, candidate.work, strict=False)
        ):
            differences.append("different_work_length")
        if relative(sum(anchor.work), sum(candidate.work)) > 0.15:
            differences.append("different_total_work")
    if len(anchor.work) != len(candidate.work):
        differences.append("different_repeat_count")
    if anchor.shape == "repeats":
        if (
            not anchor.recovery
            or not candidate.recovery
            or "unknown" in (anchor.recovery_type, candidate.recovery_type)
        ):
            differences.append("recovery_unknown")
        else:
            recovery = relative(median(anchor.recovery), median(candidate.recovery))
            score += recovery
            if (
                recovery > 0.25
                or any(
                    relative(a, b) > 0.25
                    for a, b in zip(anchor.recovery, candidate.recovery, strict=False)
                )
                or (
                    len(anchor.work) == len(candidate.work)
                    and len(anchor.recovery) != len(candidate.recovery)
                )
            ):
                differences.append("different_recovery_duration")
            if anchor.recovery_type != candidate.recovery_type:
                differences.append("different_recovery_type")
    return Similarity(tuple(differences), score)


@dataclass(frozen=True)
class Shift:
    earlier: float
    later: float
    minimum: float
    maximum: float
    count: int


def shift(values: list[float | None]) -> Shift | None:
    # Preserve consistent time windows even when HR or RPE is absent.
    if len(values) < 4:
        return None
    mid = len(values) // 2
    early = [v for v in values[:mid] if v is not None]
    late = [v for v in values[mid:] if v is not None]
    if len(early) < 2 or len(late) < 2:
        return None
    return Shift(
        median(early), median(late), min(early + late), max(early + late), len(early) + len(late)
    )


def checked(day: Period) -> bool:
    return day.coverage.checked == 1 and not day.coverage.unresolved


@dataclass(frozen=True)
class Week:
    first: date
    through: date
    days: int
    checked_days: int
    running_days: int
    rest_days: int
    unknown_days: int
    distance_m: float | None
    timer_s: float | None
    complete: bool


def week(days: list[Period]) -> Week:
    count = sum(checked(day) for day in days)
    recorded = sum(day.recordings > 0 for day in days)
    rest = sum(checked(day) and day.recordings == 0 and day.distance_m.value == 0 for day in days)
    distance = [day.distance_m.value for day in days if day.distance_m.value is not None]
    timer = [day.timer_s.value for day in days if day.timer_s.value is not None]
    complete = (
        count == len(days) == 7
        and recorded + rest == 7
        and all(
            day.distance_m.value is not None
            and day.distance_m.known == day.distance_m.eligible
            and day.timer_s.value is not None
            and day.timer_s.known == day.timer_s.eligible
            for day in days
        )
    )
    return Week(
        days[0].first,
        days[-1].first,
        len(days),
        count,
        recorded,
        rest,
        len(days) - recorded - rest,
        fsum(distance) if distance else None,
        fsum(timer) if timer else None,
        complete,
    )


def rest_breaks(days: list[Period], minimum: int = 4) -> list[tuple[date, date]]:
    runs: list[list[date]] = []
    for day in days:
        if checked(day) and not day.recordings and day.distance_m.value == 0:
            if runs and runs[-1][-1] + DAY == day.first:
                runs[-1].append(day.first)
            else:
                runs.append([day.first])
    return [(run[0], run[-1]) for run in runs if len(run) >= minimum]
