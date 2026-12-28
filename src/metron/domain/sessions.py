"""Deterministic grouping and measurements over source recording facts."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise
from math import isfinite
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from metron.domain import intensity
from metron.domain.summary import Summary

METHOD = "treadmill-bracket-v1"
MEASUREMENT = "session-slices-v1"
MAX_MEMBERS = 12
MAX_SEGMENTS = 60
MAX_TRANSITION_S = 600
Role = Literal["warmup", "main", "work", "recovery", "cooldown", "other"]
MAIN_ROLES = {"main", "work"}


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    start_s: Annotated[float, Field(ge=0)]
    end_s: Annotated[float, Field(gt=0)]
    role: Role
    selection: Annotated[int, Field(strict=True, ge=1)]
    processing_id: UUID
    lap: Annotated[int, Field(strict=True, ge=0)] | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.start_s >= self.end_s:
            raise ValueError("segment_bounds")
        return self


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    activity_id: UUID
    role: Role
    segments: Annotated[tuple[Segment, ...], Field(max_length=MAX_SEGMENTS)] = ()

    @model_validator(mode="after")
    def disjoint(self):
        if any(
            a.end_s > b.start_s for a, b in pairwise(sorted(self.segments, key=lambda s: s.start_s))
        ):
            raise ValueError("segment_overlap")
        return self


@dataclass(frozen=True)
class Recording:
    id: UUID
    day: date | None
    summary: Summary
    purpose: str | None

    @property
    def start(self) -> datetime:
        return self.summary.start_at_utc

    @property
    def end(self) -> datetime | None:
        elapsed = self.summary.elapsed_duration_s
        return (
            self.start + timedelta(seconds=elapsed)
            if elapsed is not None and intensity.usable(elapsed)
            else None
        )

    @property
    def treadmill(self) -> bool:
        return self.summary.subtype == "treadmill"


def overlaps(recordings: Sequence[Recording]) -> bool:
    ordered = sorted(recordings, key=lambda r: r.start)
    return any(
        a.start == b.start or (a.end is not None and a.end > b.start) for a, b in pairwise(ordered)
    )


def proves_chronology(recordings: Sequence[Recording]) -> bool:
    return len(recordings) <= 1 or (
        not overlaps(recordings) and all(r.end is not None for r in recordings)
    )


@dataclass(frozen=True)
class Detection:
    anchor: UUID
    members: tuple[Member, ...]
    gaps_s: tuple[float, float]


def transition(before: Recording, after: Recording) -> float | None:
    end = before.end
    return (after.start - end).total_seconds() if end is not None else None


def bracket(before: Recording, main: Recording, after: Recording) -> Detection | None:
    if not main.treadmill or main.day is None or before.day != main.day or after.day != main.day:
        return None
    if main.purpose in {"Race", "Time trial", "Warm-up", "Cool-down"}:
        return None
    distance, timer = main.summary.distance_m, main.summary.timer_duration_s
    if distance is None or timer is None or timer < 720:
        return None
    for side, matching in ((before, "Warm-up"), (after, "Cool-down")):
        d, t = side.summary.distance_m, side.summary.timer_duration_s
        if (
            side.treadmill
            or side.summary.indoor is True
            or side.summary.subtype not in {"generic", "street", "trail"}
            or side.purpose not in {None, "Easy", "Recovery", matching}
            or d is None
            or not 500 <= d <= 4000
            or d >= distance
            or t is None
            or not 300 <= t <= 1200
            or t >= timer
        ):
            return None
    sides = [r.summary.distance_m for r in (before, after)]
    short, long = sorted(d for d in sides if d is not None)
    if short < 0.65 * long:
        return None
    first, second = transition(before, main), transition(main, after)
    if (
        first is None
        or second is None
        or not (0 <= first <= MAX_TRANSITION_S and 0 <= second <= MAX_TRANSITION_S)
    ):
        return None
    return Detection(
        main.id,
        (
            Member(activity_id=before.id, role="warmup"),
            Member(activity_id=main.id, role="main"),
            Member(activity_id=after.id, role="cooldown"),
        ),
        (first, second),
    )


def detect(recordings: Sequence[Recording], blocked: set[UUID], excluded_anchors: set[UUID]):
    ordered = sorted(recordings, key=lambda r: (r.start, r.id))
    candidates = [
        candidate
        for triple in zip(ordered, ordered[1:], ordered[2:], strict=False)
        if (candidate := bracket(*triple)) is not None
        and candidate.anchor not in excluded_anchors
        and all(member.activity_id not in blocked for member in candidate.members)
    ]
    owners = Counter(member.activity_id for candidate in candidates for member in candidate.members)
    return [
        candidate
        for candidate in candidates
        if all(owners[m.activity_id] == 1 for m in candidate.members)
    ]


class Effort(BaseModel):
    effective: float | None
    source: Literal["local", "fit"] | None
    local: int | None
    fit_raw: float | None
    connect_raw: float | None


def effort(local: int | None, fit: float | None, connect: object) -> Effort:
    # FIT workout_rpe explicitly encodes CR10 multiplied by ten. Connect remains raw.
    rating = fit / 10 if fit is not None and 10 <= fit <= 100 else None
    connect_raw = (
        float(connect)
        if isinstance(connect, int | float) and not isinstance(connect, bool) and isfinite(connect)
        else None
    )
    return Effort(
        effective=local if local is not None else rating,
        source="local" if local is not None else "fit" if rating is not None else None,
        local=local,
        fit_raw=fit,
        connect_raw=connect_raw,
    )


@dataclass(frozen=True)
class Lap:
    seq: int
    start_s: float
    end_s: float
    timer_s: float | None
    distance_m: float | None
    label: str | None
    step: int | None
    boundary_source: Literal["recorded_end", "lap_elapsed"]


def lap_bound(start: float, end: float | None, elapsed: float | None, following: float | None):
    if end is not None and end > start and (following is None or end <= following):
        if elapsed is None or abs(end - start - elapsed) <= 1:
            return end, "recorded_end"
    # Some FIT files repeat the workout start in every lap's end timestamp.
    if elapsed is not None and elapsed > 0 and following is not None and following > start:
        if abs(start + elapsed - following) <= 1:
            return following, "lap_elapsed"
    return None


@dataclass(frozen=True)
class Slice:
    timer_s: float | None = None
    distance_m: float | None = None
    distance_complete: bool = False
    paired_s: float = 0
    paired_m: float = 0
    hr_s: float = 0
    hr_integral: float = 0


class Metrics(BaseModel):
    pieces: int
    timer_s: float | None
    timer_complete: bool
    distance_m: float | None
    distance_complete: bool
    pace_s_km: float | None
    pace_complete: bool
    paired_s: float
    hr_bpm: float | None
    hr_s: float


def subtotal(values: list[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def combine(pieces: Sequence[Slice], *, chronology: bool = True) -> Metrics:
    timer = subtotal([piece.timer_s for piece in pieces]) if chronology else None
    distance = subtotal([piece.distance_m for piece in pieces]) if chronology else None
    timer_full = timer is not None and all(piece.timer_s is not None for piece in pieces)
    distance_full = distance is not None and all(piece.distance_complete for piece in pieces)
    paired_s = sum(piece.paired_s for piece in pieces) if chronology else 0
    paired_m = sum(piece.paired_m for piece in pieces) if chronology else 0
    hr_s = sum(piece.hr_s for piece in pieces) if chronology else 0
    return Metrics(
        pieces=len(pieces),
        timer_s=timer,
        timer_complete=timer_full,
        distance_m=distance,
        distance_complete=distance_full,
        pace_s_km=1000 * paired_s / paired_m if paired_m > 0 else None,
        pace_complete=bool(
            timer_full and distance_full and timer == paired_s and distance == paired_m
        ),
        paired_s=paired_s,
        hr_bpm=sum(piece.hr_integral for piece in pieces) / hr_s if hr_s else None,
        hr_s=hr_s,
    )


class Measurements:
    def __init__(
        self, recording: Recording, samples: list[intensity.Sample], events: list[intensity.Event]
    ):
        self.recording = recording
        self.windows, self.reason = intensity.active_windows(
            events, recording.summary.timer_duration_s
        )
        self.intervals = list(intensity.intervals(samples, self.windows))

    def measure(self, segment: Segment | None = None, lap: Lap | None = None) -> Slice:
        if segment is None:
            bounds = None
            timer = self.recording.summary.timer_duration_s
            distance = self.recording.summary.distance_m
        else:
            start = self.recording.start + timedelta(seconds=segment.start_s)
            end = self.recording.start + timedelta(seconds=segment.end_s)
            bounds = (start, end)
            timer = (
                lap.timer_s
                if lap
                else None
                if self.reason
                else sum(
                    max(0.0, (min(end, w.end) - max(start, w.start)).total_seconds())
                    for w in self.windows
                )
            )
            distance = lap.distance_m if lap else None
        hr_s = hr_integral = paired_m = paired_s = 0.0
        for seconds, a, b in self.intervals:
            assert a.at is not None and b.at is not None
            if bounds and (a.at < bounds[0] or b.at > bounds[1]):
                continue
            if intensity.usable(a.hr) and intensity.usable(b.hr):
                assert a.hr is not None
                hr_s += seconds
                hr_integral += seconds * a.hr
            if segment is not None and lap is None:
                d1, d2 = a.distance_m, b.distance_m
                if (
                    d1 is not None
                    and d2 is not None
                    and isfinite(d1)
                    and isfinite(d2)
                    and 0 <= d1 <= d2
                    and d2 - d1 <= 20 * seconds
                ):
                    paired_s += seconds
                    paired_m += d2 - d1
        if segment is not None and lap is None:
            distance = paired_m if paired_s else None
            distance_complete = distance is not None and timer == paired_s
        else:
            distance_complete = distance is not None
            if timer is not None and distance is not None:
                paired_s, paired_m = timer, distance
        return Slice(timer, distance, distance_complete, paired_s, paired_m, hr_s, hr_integral)
