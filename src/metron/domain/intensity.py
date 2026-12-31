"""Deterministic time accounting for selected, canonical recording samples."""

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from math import isfinite

VERSION = "sample-interval-zones-v1"
MAX_GAP_S = 1
type Band = tuple[float, float]


@dataclass(frozen=True)
class Sample:
    at: datetime | None
    speed: float | None
    hr: float | None
    altitude: float | None = None
    distance_m: float | None = None
    cadence: float | None = None


@dataclass(frozen=True)
class Event:
    at: datetime | None
    status: str


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()


def active_windows(
    events: Sequence[Event], timer_total: float | None
) -> tuple[list[Interval], str | None]:
    if not events:
        return [], "no_timer_events"
    windows = []
    previous = opened = None
    for event in events:
        at = event.at
        if at is None or (previous is not None and at < previous):
            return [], "ambiguous_timer_events"
        if event.status == "start" and opened is None:
            opened = at
        elif event.status == "stop" and opened is not None and at > opened:
            windows.append(Interval(opened, at))
            opened = None
        else:
            return [], "ambiguous_timer_events"
        previous = at
    if opened is not None:
        return [], "ambiguous_timer_events"
    # FIT event endpoints are at whole seconds. Each stop-start duration can
    # differ by up to a second from its fractional timer contribution.
    active = sum(window.seconds for window in windows)
    if timer_total is not None and abs(active - timer_total) > len(windows):
        return [], "timer_summary_mismatch"
    return windows, None


def intervals(
    samples: Sequence[Sample], windows: Sequence[Interval], gap_s: int = MAX_GAP_S
) -> Iterator[tuple[float, Sample, Sample]]:
    counts = Counter(sample.at for sample in samples if sample.at is not None)
    high_water = None
    window = 0
    for previous, current in pairwise(samples):
        start, end = previous.at, current.at
        ordered = start is not None and (high_water is None or start >= high_water)
        if start is not None and (high_water is None or start > high_water):
            high_water = start
        if not ordered or start is None or end is None or not start < end:
            continue
        if counts[start] != 1 or counts[end] != 1:
            continue
        seconds = (end - start).total_seconds()
        if seconds > gap_s:
            continue
        while window < len(windows) and windows[window].end <= start:
            window += 1
        if window < len(windows) and windows[window].start <= start and end <= windows[window].end:
            yield seconds, previous, current


def usable(value: float | None) -> bool:
    return value is not None and isfinite(value) and value > 0


@dataclass(frozen=True)
class Boundary:
    lt1: float
    lt2: float
    near_lt1: Band | None
    near_lt2: Band | None

    def bucket(self, value: float, *, pace: bool) -> int:
        # Bucket index increases with effort. The seconds/km axis is reversed.
        if pace:
            return int(value <= self.lt1) + int(value <= self.lt2)
        return int(value >= self.lt1) + int(value >= self.lt2)


@dataclass
class Exposure:
    eligible_s: float = 0
    in_band_s: float = 0

    def add(self, value: float, seconds: float, band: Band | None) -> None:
        if band is not None:
            self.eligible_s += seconds
            if band[0] <= value <= band[1]:
                self.in_band_s += seconds

    @property
    def time(self) -> float | None:
        return self.in_band_s if self.eligible_s else None


@dataclass
class Axis:
    usable_s: float = 0
    zero_s: float = 0
    domains: list[float] = field(default_factory=lambda: [0, 0, 0])
    near_lt1: Exposure = field(default_factory=Exposure)
    near_lt2: Exposure = field(default_factory=Exposure)

    def add(self, value: float, seconds: float, boundary: Boundary | None, *, pace: bool) -> None:
        self.usable_s += seconds
        if boundary is not None:
            self.domains[boundary.bucket(value, pace=pace)] += seconds
            self.near_lt1.add(value, seconds, boundary.near_lt1)
            self.near_lt2.add(value, seconds, boundary.near_lt2)


@dataclass
class Ledger:
    active_s: float = 0
    timed_recordings: int = 0
    eligible_s: float = 0
    elapsed_s: float = 0
    elapsed_recordings: int = 0
    pace: Axis = field(default_factory=Axis)
    hr: Axis = field(default_factory=Axis)
    marathon: Exposure = field(default_factory=Exposure)
    reasons: Counter[str] = field(default_factory=Counter)

    def add(
        self,
        samples: Sequence[Sample],
        events: Sequence[Event],
        timer: float | None,
        elapsed: float | None,
        pace: Boundary | None,
        hr: Boundary | None,
        marathon: Band | None,
        *,
        gap_s: int = MAX_GAP_S,
    ) -> None:
        if elapsed is not None:
            self.elapsed_s += elapsed
            self.elapsed_recordings += 1
        windows, reason = active_windows(events, timer)
        if reason:
            self.reasons[reason] += 1
            return
        self.timed_recordings += 1
        self.active_s += sum(window.seconds for window in windows)
        for seconds, a, b in intervals(samples, windows, gap_s):
            self.eligible_s += seconds
            if a.speed is not None and usable(a.speed) and usable(b.speed):
                value = 1000 / a.speed
                self.pace.add(value, seconds, pace, pace=True)
                self.marathon.add(value, seconds, marathon)
            elif a.speed == 0 or b.speed == 0:
                self.pace.zero_s += seconds
            if a.hr is not None and usable(a.hr) and usable(b.hr):
                self.hr.add(a.hr, seconds, hr, pace=False)
