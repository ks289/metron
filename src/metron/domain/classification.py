"""Deterministic running-purpose evidence from verified workout structure and effort."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from statistics import median
from typing import Literal

from pydantic import BaseModel, ConfigDict

from metron.domain import intensity, sessions

VERSION = "workout-purpose-v3"
STRUCTURE_METHOD = "workout-structure-v1"
BIN_S = 10
TEMPO_MIN_S = 720
Shape = Literal["unknown", "steady", "progression", "repeats", "strides"]


class Block(BaseModel):
    model_config = ConfigDict(frozen=True)
    start_s: float
    end_s: float
    role: sessions.Role
    lap: int | None = None


@dataclass(frozen=True)
class Window:
    first: float
    last: float
    speed: float


@dataclass(frozen=True)
class Structure:
    shape: Shape
    method: Literal["unknown", "samples", "fit", "athlete"]
    blocks: tuple[Block, ...] = ()
    pace_s_km: float | None = None
    main_s: float = 0
    coverage_s: float = 0
    main_hr: float | None = None


@dataclass(frozen=True)
class Context:
    timer_s: float | None
    distance_m: float | None
    rpe: float | None
    hr: float | None
    race_pace: float | None
    hr_lt1: float | None
    hr_lt2: float | None
    typical_duration: float | None
    typical_distance: float | None
    explicit: str | None = None
    explicit_reason: str = "source_title"


class Proposal(BaseModel):
    model_config = ConfigDict(frozen=True)
    purpose: str | None = None
    status: Literal["suggested", "candidate", "unclassified"] = "unclassified"
    reason: str


def window_groups(
    samples: Sequence[intensity.Sample],
    events: Sequence[intensity.Event],
    start: datetime,
    timer_s: float | None,
) -> list[list[Window]]:
    active, _ = intensity.active_windows(events, timer_s)
    groups: list[list[Window]] = []
    speeds: list[float] = []
    begin = previous = None
    for seconds, a, b in intensity.intervals(samples, active):
        assert a.at is not None and b.at is not None
        first, last = (a.at - start).total_seconds(), (b.at - start).total_seconds()
        # Pace changes use valid speed samples. No interpolation across stops or corrupt gaps.
        if previous != first or begin is None:
            groups.append([])
            speeds = []
            begin = first
        if a.speed is None or not 0 <= a.speed <= 12 or first < 0:
            begin = previous = None
            continue
        speeds.append(a.speed)
        previous = last
        if last - begin >= BIN_S and seconds > 0:
            groups[-1].append(Window(begin, last, median(speeds)))
            speeds = []
            begin = last
    return [group for group in groups if group]


def fit_blocks(laps: Sequence[sessions.Lap]) -> tuple[Block, ...]:
    roles: dict[str, sessions.Role] = {
        "active": "work",
        "interval": "work",
        "rest": "recovery",
        "recovery": "recovery",
        "warmup": "warmup",
        "cooldown": "cooldown",
    }
    # Plain distance auto-laps often say active. Only prescribed work steps get that role.
    return tuple(
        Block(start_s=lap.start_s, end_s=lap.end_s, role=roles[lap.label], lap=lap.seq)
        for lap in laps
        if lap.step is not None and lap.label in roles
    )


def alternating(blocks: Sequence[Block]) -> int:
    return sum(
        block.role == "work" and (i == 0 or blocks[i - 1].role != "work")
        for i, block in enumerate(blocks)
    )


def sample_repeats(group: Sequence[Window]) -> tuple[Block, ...]:
    if len(group) < 9:
        return ()
    ordered = sorted(w.speed for w in group)
    low, high = ordered[len(ordered) // 4], ordered[4 * len(ordered) // 5]
    if low < 1.5 or high - low < max(0.65, low * 0.18):
        return ()
    # A neutral band rejects small changes. Slow portions must still be moving.
    blocks = []
    for w in group:
        role: sessions.Role
        if w.speed >= low + (high - low) * 0.72:
            role = "work"
        elif 1.5 <= w.speed <= low + (high - low) * 0.40:
            role = "recovery"
        else:
            continue
        if blocks and blocks[-1].role == role and blocks[-1].end_s == w.first:
            blocks[-1] = blocks[-1].model_copy(update={"end_s": w.last})
        else:
            blocks.append(Block(start_s=w.first, end_s=w.last, role=role))
    # Require three efforts directly bracketed by moving recoveries in the same timer span.
    work = [
        index
        for index, block in enumerate(blocks)
        if block.role == "work" and block.end_s - block.start_s >= 20
    ]
    if len(work) < 3 or any(
        j != i + 2
        or blocks[i + 1].role != "recovery"
        or blocks[i + 1].start_s - blocks[i].end_s > BIN_S * 2
        or blocks[j].start_s - blocks[i + 1].end_s > BIN_S * 2
        or blocks[i + 1].end_s - blocks[i + 1].start_s < 20
        for i, j in zip(work, work[1:], strict=False)
    ):
        return ()
    return tuple(blocks[work[0] : work[-1] + 1])


def sustained(group: Sequence[Window]) -> tuple[Shape, tuple[Block, ...]]:
    # Compare three sustained parts of the main active span, excluding its edges.
    trim = len(group) // 10
    center = group[trim : len(group) - trim]
    if len(center) < 72:
        return "unknown", ()
    size = len(center) // 3
    thirds = [center[i * size : (i + 1) * size] for i in range(3)]
    speeds = [median(w.speed for w in part) for part in thirds]
    if speeds[0] >= 1.5 and speeds[1] > speeds[0] * 1.04 and speeds[2] > speeds[1] * 1.04:
        if all(
            sum(abs(w.speed - speed) <= speed * 0.12 for w in part) >= size * 0.8
            for part, speed in zip(thirds, speeds, strict=True)
        ):
            return "progression", tuple(
                Block(start_s=part[0].first, end_s=part[-1].last, role="main") for part in thirds
            )
    speed = median(w.speed for w in center)
    if speed > 0 and sum(abs(w.speed - speed) <= speed * 0.12 for w in center) >= len(center) * 0.8:
        return "steady", (Block(start_s=center[0].first, end_s=center[-1].last, role="main"),)
    return "unknown", ()


def structure(
    recording: sessions.Recording,
    samples: Sequence[intensity.Sample],
    events: Sequence[intensity.Event],
    laps: Sequence[sessions.Lap],
    saved: Sequence[sessions.Segment],
) -> Structure:
    timer = recording.summary.timer_duration_s
    groups = window_groups(samples, events, recording.start, timer)
    coverage = sum(w.last - w.first for group in groups for w in group)
    blocks = (
        tuple(Block.model_validate(s.model_dump(include=set(Block.model_fields))) for s in saved)
        if saved
        else fit_blocks(laps)
    )
    method: Literal["unknown", "samples", "fit", "athlete"] = "athlete" if saved else "fit"
    shape: Shape = "unknown"
    lap_timers = {lap.seq: lap.timer_s for lap in laps}
    active, _ = intensity.active_windows(events, timer)
    bounds = [
        ((w.start - recording.start).total_seconds(), (w.end - recording.start).total_seconds())
        for w in active
    ]

    def active_duration(block: Block) -> float:
        duration = lap_timers.get(block.lap)
        if duration is not None and 0 <= duration <= block.end_s - block.start_s + 1:
            return min(duration, block.end_s - block.start_s)
        return sum(
            max(0.0, min(end, block.end_s) - max(start, block.start_s)) for start, end in bounds
        )

    main = [b for b in blocks if b.role in sessions.MAIN_ROLES]
    if alternating(blocks) >= 2 and any(b.role == "recovery" for b in blocks):
        short = all(0 < active_duration(b) <= 45 for b in main)
        shape = "strides" if short else "repeats"
    elif main:
        shape = "steady"
    elif not saved:
        method = "samples" if groups else "unknown"
        blocks = max((sample_repeats(group) for group in groups), key=len, default=())
        if blocks:
            shape = "repeats"
        elif groups:
            shape, blocks = sustained(max(groups, key=len))
        main = [b for b in blocks if b.role in sessions.MAIN_ROLES]
    if shape == "strides":
        # Use the surrounding aerobic run as context, excluding the stride block.
        main = [b for b in blocks if b.role not in {"work", "recovery"}]
    matched = [
        w
        for group in groups
        for w in group
        if any(b.start_s <= w.first and w.last <= b.end_s for b in main)
    ]
    main_s = sum(active_duration(b) for b in main)
    heart = [
        (seconds, a.hr, b.hr)
        for seconds, a, b in intensity.intervals(samples, active)
        if a.at is not None
        and b.at is not None
        and a.hr is not None
        and b.hr is not None
        and 0 < a.hr <= 240
        and 0 < b.hr <= 240
        and any(
            block.start_s <= (a.at - recording.start).total_seconds()
            and (b.at - recording.start).total_seconds() <= block.end_s
            for block in main
        )
    ]
    timer_covered = sum(w.last - w.first for w in matched)
    speed = median(w.speed for w in matched) if matched and timer_covered >= main_s * 0.65 else None
    covered_hr = sum(seconds for seconds, _, _ in heart)
    hr = (
        sum(seconds * (a + b) / 2 for seconds, a, b in heart) / covered_hr
        if covered_hr and covered_hr >= main_s * 0.65
        else None
    )
    return Structure(shape, method, blocks, 1000 / speed if speed else None, main_s, coverage, hr)


def classify(c: Context, s: Structure) -> Proposal:
    if c.explicit:
        return Proposal(purpose=c.explicit, status="suggested", reason=c.explicit_reason)
    ratio = s.pace_s_km / c.race_pace if s.pace_s_km and c.race_pace else None
    hr = s.main_hr if s.main_hr is not None else c.hr
    low_hr = hr is not None and c.hr_lt1 is not None and hr <= c.hr_lt1
    high_hr = hr is not None and c.hr_lt2 is not None and hr >= c.hr_lt2
    easy_rpe = c.rpe is not None and c.rpe <= 4
    hard_rpe = c.rpe is not None and c.rpe >= 6
    tempo_hr = hr is not None and c.hr_lt1 is not None and not low_hr
    if (
        s.main_s >= TEMPO_MIN_S
        and ratio is not None
        and 0.95 <= ratio <= 1.10
        and (hard_rpe or c.rpe is None and tempo_hr)
        and s.shape in {"steady", "repeats"}
        and (s.shape != "repeats" or sum(b.role == "work" for b in s.blocks) <= s.main_s / 180)
    ):
        return Proposal(
            purpose="Tempo", status="suggested", reason="sustained_race_relative_effort"
        )
    if s.shape == "repeats":
        return Proposal(
            purpose="Intervals", status="suggested", reason="repeated_work_and_recovery"
        )
    if s.shape == "progression":
        return Proposal(
            purpose="Progression", status="suggested", reason="sustained_pace_progression"
        )
    rpe = c.rpe
    if rpe is not None and 1 <= rpe <= 2:
        return Proposal(purpose="Recovery", status="suggested", reason="rpe_recovery")
    if rpe is not None and 3 <= rpe <= 5:
        if rpe >= 4 and c.distance_m is not None and c.distance_m > 20_000:
            return Proposal(purpose="Easy long run", status="suggested", reason="rpe_easy_long_run")
        # Four is shared by Easy and Steady. A steady trace needs intensity context
        # before it can break the tie because easy runs can also be evenly paced.
        steady_at_four = (
            s.shape == "steady"
            and not high_hr
            and (tempo_hr or ratio is not None and 1.0 <= ratio < 1.12)
        )
        if rpe > 4 or rpe == 4 and steady_at_four:
            return Proposal(purpose="Steady", status="suggested", reason="rpe_steady")
        return Proposal(purpose="Easy", status="suggested", reason="rpe_easy")
    if (
        c.timer_s is not None
        and c.distance_m is not None
        and c.typical_duration is not None
        and c.typical_distance is not None
        and c.timer_s >= max(4500, c.typical_duration * 1.45)
        and c.distance_m >= c.typical_distance * 1.45
        and s.shape in {"steady", "strides", "unknown"}
    ):
        return Proposal(
            purpose="Long run", status="suggested", reason="duration_and_distance_vs_history"
        )
    if s.shape in {"steady", "strides"}:
        if (low_hr or easy_rpe) and not (high_hr or hard_rpe):
            if low_hr or (ratio is not None and ratio >= 1.12):
                return Proposal(
                    purpose="Easy", status="suggested", reason="steady_with_easy_effort"
                )
            return Proposal(
                purpose="Easy", status="candidate", reason="easy_effort_without_reference"
            )
        if ratio is not None and ratio >= 1.12 and not (high_hr or hard_rpe):
            return Proposal(
                purpose="Easy", status="candidate", reason="steady_without_effort_confirmation"
            )
    return Proposal(reason="insufficient_or_conflicting_evidence")


class Evidence(BaseModel):
    """Compact, rebuildable evidence for the effective purpose and detail view."""

    proposal: Proposal
    structure: Structure
    rpe: float | None
    race_day: date | None
    reference_pace_s_km: float | None
    hr_zone_revision: int | None
