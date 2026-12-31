"""Sensitivity control for scarce exact matches. Continuous, elapsed-time windows."""

from itertools import batched

from metron.api.intensity import streams
from metron.domain import intensity, sessions
from metron.domain.zone_evidence import MAX_HALF_SPEED_DIFFERENCE
from metron.performance.reference import LADDER
from metron.persistence import annotations

DURATIONS = dict(zip(LADDER, (180, 300, 480, 1200, 2400, 4500), strict=True))


def fastest(samples, events, timer, durations):
    windows, _ = intensity.active_windows(events, timer)
    best = {}
    previous = None
    metres = [0.0]
    beats = [0.0]
    for seconds, a, b in intensity.intervals(samples, windows):
        if previous != a.at:
            metres = [0.0]
            beats = [0.0]
        previous = None
        if (
            seconds != 1
            or a.distance_m is None
            or b.distance_m is None
            or not 0 < b.distance_m - a.distance_m < 10
            or not a.hr
            or not 0 < a.hr <= 240
        ):
            continue
        previous = b.at
        metres.append(metres[-1] + (b.distance_m - a.distance_m))
        beats.append(beats[-1] + a.hr)
        for length in durations:
            if len(metres) <= length:
                continue
            distance = metres[-1] - metres[-length - 1]
            pace = 1000 * length / distance
            if length in best and best[length][0] <= pace:
                continue
            second = metres[-1] - metres[-1 - length // 2]
            if abs(distance - 2 * second) <= MAX_HALF_SPEED_DIFFERENCE * distance / 2:
                best[length] = (pace, (beats[-1] - beats[-length - 1]) / length)
    return best


def collect_windows(db, cat, blocked):
    # Exclude grouped members and treadmill distances from this outdoor sensitivity test.
    rows = [
        r
        for r in cat.recordings.values()
        if r.id not in blocked
        and r.id not in cat.owner_ids
        and r.listing_environment == "outdoor"
        and r.local_date
    ]
    for batch in batched(rows, 20, strict=False):
        samples, events = streams(db, [r.processing for r in batch])
        for row in batch:
            rpe = sessions.effort(
                annotations.current(db, row.id).rpe, row.summary.workout_rpe_raw, None
            ).effective
            if rpe is None or rpe < 3:
                continue
            best = fastest(
                samples.get(row.processing, []),
                events.get(row.processing, []),
                row.summary.timer_duration_s,
                DURATIONS.values(),
            )
            for length, (pace, hr) in best.items():
                yield row, length, pace, hr, rpe
