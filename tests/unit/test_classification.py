from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from metron.domain import classification as rules
from metron.domain.intensity import Event, Sample
from metron.domain.sessions import Lap

BASE = rules.Context(2400, 8000, 3, None, 250, None, None, 2700, 9000)
STEADY = rules.Structure("steady", "samples", pace_s_km=330, main_s=1800)
START = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("context", "structure", "purpose", "status"),
    [
        (BASE, STEADY, "Easy", "suggested"),
        (replace(BASE, race_pace=None), STEADY, "Easy", "suggested"),
        (replace(BASE, rpe=8), STEADY, None, "unclassified"),
        (replace(BASE, rpe=7), replace(STEADY, pace_s_km=257), "Tempo", "suggested"),
        (BASE, replace(STEADY, shape="repeats"), "Intervals", "suggested"),
        (BASE, replace(STEADY, shape="progression"), "Progression", "suggested"),
        (replace(BASE, timer_s=5000, distance_m=14000, rpe=None), STEADY, "Long run", "suggested"),
        (replace(BASE, timer_s=5000), STEADY, "Easy", "suggested"),
        (replace(BASE, explicit="Race"), STEADY, "Race", "suggested"),
    ],
    ids=[
        "concordant-easy",
        "missing-reference",
        "conflicting-effort",
        "sustained-tempo",
        "repeat-shape",
        "progression-shape",
        "longer-time-and-distance",
        "duration-only",
        "explicit-intent",
    ],
)
def test_purpose_precedence(context, structure, purpose, status):
    proposal = rules.classify(context, structure)
    assert (proposal.purpose, proposal.status) == (purpose, status)


@pytest.mark.parametrize("step", [None, 0], ids=["auto-lap", "indexed-workout-step"])
def test_only_explicit_work_steps_supply_lap_roles(step):
    lap = Lap(0, 0, 60, 60, 200, "active", step, "recorded_end")
    blocks = rules.fit_blocks([lap])
    assert [block.role for block in blocks] == ([] if step is None else ["work"])


def test_paused_samples_never_make_one_continuous_segment():
    def at(seconds):
        return START + timedelta(seconds=seconds)

    events = [
        Event(at(0), "start"),
        Event(at(30), "stop"),
        Event(at(60), "start"),
        Event(at(90), "stop"),
    ]
    samples = [Sample(at(i), 3, 130) for i in range(91)]
    groups = rules.window_groups(samples, events, START, 60)
    assert [(group[0].first, group[-1].last) for group in groups] == [(0, 30), (60, 90)]
    assert sum(window.last - window.first for group in groups for window in group) == 60


@pytest.mark.parametrize(
    ("paces", "expected"),
    [
        ([3.0] * 30 + [3.3] * 30 + [3.65] * 30, "progression"),
        ([3.0] * 90, "steady"),
        ([3.0] * 30 + [3.65] * 30 + [3.0] * 30, "unknown"),
    ],
    ids=["three-rising-blocks", "continuous-steady", "one-fast-block"],
)
def test_sustained_pattern_uses_all_three_parts(paces, expected):
    windows = [rules.Window(i * 10, (i + 1) * 10, speed) for i, speed in enumerate(paces)]
    shape, blocks = rules.sustained(windows)
    assert shape == expected
    assert len(blocks) == {"progression": 3, "steady": 1, "unknown": 0}[shape]


def test_sample_repeats_require_moving_recovery():
    speeds = [3.0] * 18 + [4.6] * 6 + [2.4] * 5 + [4.6] * 6 + [2.4] * 5 + [4.6] * 6
    windows = [rules.Window(i * 10, (i + 1) * 10, speed) for i, speed in enumerate(speeds)]
    assert [block.role for block in rules.sample_repeats(windows)] == [
        "work",
        "recovery",
        "work",
        "recovery",
        "work",
    ]
    stopped = [replace(window, speed=0) if window.speed == 2.4 else window for window in windows]
    assert not rules.sample_repeats(stopped)


@pytest.mark.parametrize(
    ("rpe", "distance", "structure", "purpose"),
    [
        (1, 8000, "unknown", "Recovery"),
        (2, 8000, "unknown", "Recovery"),
        (3, 8000, "unknown", "Easy"),
        (4, 20000, "unknown", "Easy"),
        (4, 20001, "unknown", "Easy long run"),
        (4, 8000, "steady", "Steady"),
        (4.5, 8000, "unknown", "Steady"),
        (5, 20000, "unknown", "Steady"),
        (5, 20001, "unknown", "Easy long run"),
        (2, 8000, "repeats", "Intervals"),
    ],
    ids=[
        "one-is-recovery",
        "recovery-without-pace",
        "easy-without-pace",
        "four-at-exactly-20km",
        "four-over-20km",
        "four-with-steady-evidence",
        "fractional-steady-rpe",
        "five-at-exactly-20km",
        "five-over-20km",
        "specific-workout-shape",
    ],
)
def test_athlete_rpe_bands(rpe, distance, structure, purpose):
    context = replace(BASE, rpe=rpe, distance_m=distance)
    detected = replace(STEADY, shape=structure, pace_s_km=275 if structure == "steady" else None)
    proposal = rules.classify(context, detected)
    assert proposal.status == "suggested"
    assert proposal.purpose == purpose
