"""Provisional training references from observed evidence and race equivalence."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from itertools import product
from typing import Literal
from uuid import UUID

from metron.domain import intensity, zone_evidence, zone_recency

VERSION = "provisional-zones-v1"
HALF_LIFE = 120
type Band = tuple[float, float]
type Signal = Literal["pace", "hr"]


@dataclass(frozen=True)
class Effort:
    id: UUID
    selection: int
    day: date
    indoor: bool | None
    easy: bool
    window: zone_evidence.Window


@dataclass(frozen=True)
class RaceAnchor:
    id: UUID
    revision: int
    name: str
    day: date
    distance_m: float
    finish_s: float
    pace_s_km: float


@dataclass(frozen=True)
class Example:
    activity_id: UUID
    selection: int
    day: date
    start_at: datetime
    seconds: float
    pace_s_km: float
    hr_bpm: float | None
    hr_covered_s: float
    indoor: bool | None


@dataclass(frozen=True)
class Reference:
    method: str
    range: Band | None
    centre: float | None
    stats: zone_recency.RecencySummary | None
    examples: list[Example]
    note: str


def weighted(rows: list[tuple[date, float]], as_of: date):
    return zone_recency.summarise(rows, as_of, half_life_days=HALF_LIFE)


def examples(efforts: list[Effort]) -> list[Example]:
    return [
        Example(
            effort.id,
            effort.selection,
            effort.day,
            effort.window.start_at,
            effort.window.seconds,
            effort.window.pace_s_km,
            effort.window.hr_bpm,
            effort.window.hr_covered_s,
            effort.indoor,
        )
        for effort in sorted(efforts, key=lambda e: (e.day, e.id), reverse=True)[:4]
    ]


def select(efforts: Sequence[Effort], *, band: Band | None = None, easy: bool = False):
    # One selected window per recording and group, even for long activities.
    best: dict[UUID, Effort] = {}
    for effort in efforts:
        view = effort.window
        if easy and not effort.easy:
            continue
        if band and not band[0] <= view.pace_s_km <= band[1]:
            continue
        old = best.get(effort.id)
        if old is None or stability(view) < stability(old.window):
            best[effort.id] = effort
    return list(best.values())


def stability(window: zone_evidence.Window) -> float:
    return abs(window.hr_half_change) if window.hr_half_change is not None else float("inf")


def reference_hr(efforts: list[Effort], as_of: date, *, upper: bool) -> Reference:
    efforts = [effort for effort in efforts if stability(effort.window) <= 0.05]
    rows = [(e.day, e.window.hr_bpm) for e in efforts if e.window.hr_bpm is not None]
    stats = weighted(rows, as_of)
    kind = "sustained_near_race_pace" if upper else "sustained_near_aerobic_pace"
    if stats is None:
        return Reference(kind, None, None, None, [], "No paired pace and HR window in this band.")
    if upper:
        # With sparse evidence retain the full observed spread. One workout
        # can otherwise make the weighted quartiles appear quite precise.
        values = [value for _, value in rows]
        lo, hi = min(values), max(values)
        note = "Observed spread of sustained efforts near the race pace reference."
    else:
        lo, _, hi = stats.quartiles
        note = "Weighted middle half of heart rates in the faster steady-run band."
    if stats.effective_count < 4:
        note += " Low support: a few workouts dominate."
    if (as_of - stats.latest).days > HALF_LIFE:
        note += " Latest contributing workout is older than the half-life."
        lo = hi
    return Reference(
        kind, (lo, hi) if lo < hi else None, stats.quartiles[1], stats, examples(efforts), note
    )


def references(efforts: Sequence[Effort], races: Sequence[RaceAnchor], as_of: date):
    comparable = [e for e in efforts if e.indoor is not True and e.day <= as_of]
    easy = select(comparable, easy=True)
    easy_stats = weighted([(e.day, e.window.pace_s_km) for e in easy], as_of)
    band = None
    if easy_stats and (as_of - easy_stats.latest).days <= HALF_LIFE:
        fast = easy_stats.quartiles[0]
        if fast > 20:
            band = (fast - 20, fast - 10)
    aerobic = (
        select(
            [
                e
                for e in comparable
                if e.window.altitude_span_m is not None and e.window.altitude_span_m <= 25
            ],
            band=band,
        )
        if band
        else []
    )
    if not aerobic:
        band = None
    low_pace = Reference(
        "faster_steady_training_band",
        band,
        sum(band) / 2 if band else None,
        easy_stats,
        examples(aerobic if aerobic else easy),
        "Trial band 10–20 sec/km faster than the fast quartile of easy running."
        if band
        else "The easy-running benchmark did not yield a supported faster band.",
    )

    race_stats = weighted([(r.day, r.pace_s_km) for r in races], as_of)
    race_band = None
    if race_stats and (as_of - race_stats.latest).days <= HALF_LIFE:
        lo, _, hi = race_stats.quartiles
        if lo < hi:
            race_band = (lo, hi)
    near = select(comparable, band=(race_band[0] - 5, race_band[1] + 5)) if race_band else []
    centre = race_stats.mean if race_stats else None
    if centre is not None and race_band:
        centre = min(max(centre, race_band[0]), race_band[1])
    high_pace = Reference(
        "riegel_60_minute_equivalence",
        race_band,
        centre,
        race_stats,
        examples(near),
        "Race-derived spread of 60-minute pace equivalents."
        if race_band
        else "Recent races do not supply a distinct provisional pace spread.",
    )
    return (low_pace, high_pace), (
        reference_hr(aerobic, as_of, upper=False),
        reference_hr(near, as_of, upper=True),
    )


@dataclass
class Coverage:
    active_s: float
    histograms: dict[Signal, dict[float, float]]

    def add(
        self,
        samples: Sequence[intensity.Sample],
        events: Sequence[intensity.Event],
        timer: float | None,
    ) -> None:
        windows, reason = intensity.active_windows(events, timer)
        if reason:
            return
        self.active_s += sum(w.seconds for w in windows)
        for seconds, a, b in intensity.intervals(samples, windows):
            if a.speed is not None and intensity.usable(a.speed) and intensity.usable(b.speed):
                self.histograms["pace"][1000 / a.speed] += seconds
            if a.hr is not None and intensity.usable(a.hr) and intensity.usable(b.hr):
                self.histograms["hr"][a.hr] += seconds


@dataclass(frozen=True)
class Distribution:
    seconds: tuple[float, float, float]
    sensitivity: tuple[Band, Band, Band]


def classify(
    histogram: dict[float, float],
    lt1: float,
    lt2: float,
    signal: Signal,
) -> tuple[float, float, float]:
    boundary = intensity.Boundary(lt1, lt2, None, None)
    counts = [0.0, 0.0, 0.0]
    for value, seconds in histogram.items():
        counts[boundary.bucket(value, pace=signal == "pace")] += seconds
    return counts[0], counts[1], counts[2]


def approved_distribution(
    histogram: dict[float, float],
    boundary: intensity.Boundary,
    signal: Signal,
) -> Distribution | None:
    if not histogram:
        return None
    seconds = classify(histogram, boundary.lt1, boundary.lt2, signal)
    total = sum(seconds)
    a, b, c = (value / total for value in seconds)
    return Distribution(seconds, ((a, a), (b, b), (c, c)))


def distribution(
    histogram: dict[float, float],
    low: Reference,
    high: Reference,
    signal: Signal,
) -> Distribution | None:
    if (
        not histogram
        or low.range is None
        or high.range is None
        or low.centre is None
        or high.centre is None
    ):
        return None
    pace = signal == "pace"
    if low.range[0] <= high.range[1] if pace else high.range[0] <= low.range[1]:
        return None

    total = sum(histogram.values())
    outcomes = list(
        zip(
            *(classify(histogram, lt1, lt2, signal) for lt1, lt2 in product(low.range, high.range)),
            strict=True,
        )
    )
    spans = [(min(bucket) / total, max(bucket) / total) for bucket in outcomes]
    return Distribution(
        classify(histogram, low.centre, high.centre, signal), (spans[0], spans[1], spans[2])
    )
