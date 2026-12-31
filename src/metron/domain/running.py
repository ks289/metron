"""Observed running distance by timer interval. No changes to recorded mileage."""

from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

from pydantic import BaseModel

from metron.domain.intensity import Event, Sample, active_windows, intervals


@dataclass(frozen=True)
class Correction:
    start: datetime
    end: datetime
    pace: float


class Split(BaseModel):
    number: int
    distance_m: float
    time_s: float
    pace_s_km: float


class Breakdown(BaseModel):
    version: str = "running-intervals-v1"
    corrected_s: float = 0
    issue: str | None = None
    active_s: float | None = None
    pause_s: float | None = None
    running_s: float | None = None
    walking_s: float | None = None
    stationary_s: float | None = None
    uncertain_s: float | None = None
    running_m: float | None = None
    pace_s_km: float | None = None
    splits: list[Split] = []


def breakdown(
    samples: list[Sample],
    events: list[Event],
    timer: float | None,
    corrections: tuple[Correction, ...] = (),
) -> Breakdown:
    windows, issue = active_windows(events, timer)
    if issue or not windows:
        return Breakdown(issue=issue or "missing_timer")
    active = sum(w.seconds for w in windows)
    pause = sum((b.start - a.end).total_seconds() for a, b in pairwise(windows))
    run = walk = still = distance = partial_s = partial_m = 0.0
    splits = []
    corrected = 0.0
    for dt, a, b in intervals(samples, windows):
        speed, cadence = a.speed, a.cadence
        if speed is None or cadence is None or a.distance_m is None or b.distance_m is None:
            continue
        metres = b.distance_m - a.distance_m
        if not 0 <= metres <= 10 * dt:
            continue
        if speed == cadence == metres == 0:
            still += dt
        elif 0 < speed < 2.2 and 0 < cadence < 140 and metres > 0:
            walk += dt
        elif 1.8 <= speed <= 10 and 150 <= cadence <= 250 and metres > 0:
            # A lap override changes only distance for already classified running.
            if corrections and a.at and b.at:
                matching = [c for c in corrections if c.start <= a.at and b.at <= c.end]
                if len(matching) == 1:
                    metres = 1000 * dt / matching[0].pace
                    corrected += dt
            run += dt
            distance += metres
            # Split a crossing sample proportionally. No interval spans two full km.
            if partial_m + metres >= 1000:
                fraction = (1000 - partial_m) / metres
                seconds = partial_s + fraction * dt
                splits.append(
                    Split(
                        number=len(splits) + 1, distance_m=1000, time_s=seconds, pace_s_km=seconds
                    )
                )
                partial_s = (1 - fraction) * dt
                partial_m = partial_m + metres - 1000
            else:
                partial_s += dt
                partial_m += metres
    if partial_m > 1e-6:
        splits.append(
            Split(
                number=len(splits) + 1,
                distance_m=partial_m,
                time_s=partial_s,
                pace_s_km=1000 * partial_s / partial_m,
            )
        )
    known = run + walk + still
    return Breakdown(
        corrected_s=corrected,
        active_s=active,
        pause_s=pause,
        running_s=run if known else None,
        walking_s=walk if known else None,
        stationary_s=still if known else None,
        uncertain_s=max(0, active - known),
        running_m=distance if known else None,
        pace_s_km=1000 * run / distance if distance else None,
        splits=splits,
    )
