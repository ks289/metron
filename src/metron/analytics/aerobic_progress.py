"""Compare dated steady-run measures against an earlier personal baseline."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from statistics import median
from uuid import UUID

from pydantic import BaseModel

from metron.analytics.efficiency import LongPoint
from metron.domain.efficiency import Periods, Point

VERSION = "aerobic-progress-v2"
ROLLING_DAYS = 42
MIN_RUNS = 2


class Sample(BaseModel):
    id: UUID
    day: date
    title: str
    value: float
    context: float
    change: float | None = None
    distance_m: float | None = None
    avg_hr_bpm: int | None = None


class Rolling(BaseModel):
    day: date
    change: float | None
    count: int


class Series(BaseModel):
    band: tuple[int, int] | None = None
    baseline: float | None = None
    baseline_count: int = 0
    samples: list[Sample] = []
    rolling: list[Rolling] = []


class DurationBand(BaseModel):
    first: int
    end: int
    baseline_count: int
    recent_count: int


class Progress(BaseModel):
    version: str = VERSION
    baseline_last: date
    rolling_days: int = ROLLING_DAYS
    minimum_runs: int = MIN_RUNS
    efficiency: Series
    durability: Series
    duration_bands: list[DurationBand]


def change(value: float, baseline: float) -> float:
    return 100 * (value / baseline - 1)


def bands(samples: Sequence[Sample], span: Periods, width: int) -> dict[int, list[Sample]]:
    groups: dict[int, list[Sample]] = defaultdict(list)
    for sample in samples:
        if span.previous_first <= sample.day <= span.through:
            groups[int(sample.context // width) * width].append(sample)
    return groups


def series(
    groups: dict[int, list[Sample]], span: Periods, width: int, selected: int | None = None
) -> Series:
    if not groups or selected is not None and selected not in groups:
        return Series()
    counts = {
        first: sum(sample.day < span.recent_first for sample in group)
        for first, group in groups.items()
    }
    # Choose the most supported band using earlier runs alone.
    first = min(groups, key=lambda band: (-counts[band], band)) if selected is None else selected
    group = sorted(groups[first], key=lambda sample: sample.day)
    count = counts[first]
    result = Series(band=(first, first + width), baseline_count=count, samples=group)
    if count < MIN_RUNS:
        return result
    baseline = median(sample.value for sample in group if sample.day < span.recent_first)
    result.baseline = baseline
    result.samples = [
        sample.model_copy(update={"change": change(sample.value, baseline)}) for sample in group
    ]
    elapsed = (span.through - span.previous_first).days
    for offset in range(elapsed // 7 * 7, -1, -7):
        day = span.through - timedelta(days=offset)
        low = day - timedelta(days=ROLLING_DAYS - 1)
        window = [sample.value for sample in group if low <= sample.day <= day]
        result.rolling.append(
            Rolling(
                day=day,
                count=len(window),
                change=change(median(window), baseline) if len(window) >= MIN_RUNS else None,
            )
        )
    return result


def calculate(
    points: Sequence[Point], runs: Sequence[LongPoint], span: Periods, duration: int | None = None
) -> Progress:
    steady = [
        Sample(
            id=p.id,
            day=p.day,
            title=p.title,
            value=1000 / pace,
            context=hr,
            distance_m=p.distance_m,
            avg_hr_bpm=p.avg_hr_bpm,
        )
        for p in points
        if (pace := p.window.pace_s_km) and (hr := p.window.hr)
    ]
    long = [
        Sample(
            id=r.id,
            day=r.day,
            title=r.title,
            value=100 - drift,
            context=active / 60,
            distance_m=r.distance_m,
            avg_hr_bpm=r.avg_hr_bpm,
        )
        for r in runs
        if (drift := r.drift.percent) is not None and (active := r.main_s)
    ]
    duration_groups = bands(long, span, 30)
    options = []
    for first, group in sorted(duration_groups.items()):
        baseline_count = sum(sample.day < span.recent_first for sample in group)
        options.append(
            DurationBand(
                first=first,
                end=first + 30,
                baseline_count=baseline_count,
                recent_count=len(group) - baseline_count,
            )
        )
    return Progress(
        baseline_last=span.recent_first - timedelta(days=1),
        efficiency=series(bands(steady, span, 10), span, 10),
        durability=series(duration_groups, span, 30, duration),
        duration_bands=options,
    )
