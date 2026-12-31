from dataclasses import replace
from datetime import date
from typing import cast

import pytest

from metron.domain import training_insights as rules
from metron.domain import training_summary as training

REPEATS = rules.Prescription(
    "repeats", "treadmill", "fit_lap", (1000,) * 5, "metres", (90,) * 4, "moving"
)


@pytest.mark.parametrize(
    ("changes", "differences"),
    [
        ({}, ()),
        ({"environment": "unknown"}, ("environment_unknown",)),
        ({"environment": "trail"}, ("different_environment",)),
        ({"recovery": (180,) * 4}, ("different_recovery_duration",)),
        (
            {"work": (1000,) * 6, "recovery": (90,) * 5},
            ("different_total_work", "different_repeat_count"),
        ),
        (
            {"work": (400,) * 12},
            ("different_work_length", "different_repeat_count"),
        ),
        ({"shape": "continuous"}, None),
    ],
)
def test_matching_gates_and_explains_differences(changes, differences):
    result = rules.similarity(REPEATS, replace(REPEATS, **changes))
    assert (result.differences if result else None) == differences


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([245, 240, 240, 235], rules.Shift(242.5, 237.5, 235, 245, 4)),
        ([None, 240, 240, 235], None),
        ([245, 240, 235], None),
    ],
)
def test_a_trend_needs_two_usable_efforts_on_each_side(values, expected):
    assert rules.shift(values) == expected


def test_unknown_day_breaks_a_rest_run():
    first = date(2026, 1, 5)
    days = [first + n * training.DAY for n in range(7)]
    from datetime import UTC, datetime

    coverage = {day: (False, False, datetime(2026, 1, 20, tzinfo=UTC)) for day in days}
    del coverage[days[3]]
    periods = training.summarise(
        [training.Bounds(day, day + training.DAY) for day in days],
        days[-1],
        [],
        coverage,
        {},
        today=days[-1] + training.DAY,
        open_unknown=False,
    )
    assert not rules.rest_breaks(periods)
    result = rules.week(periods)
    assert (result.rest_days, result.unknown_days, result.complete) == (6, 1, False)


@pytest.mark.parametrize("moving", [True, False], ids=["moving-rest", "paused-only"])
def test_recorded_laps_distinguish_repetitions_from_pauses(moving):
    from types import SimpleNamespace
    from uuid import uuid4

    from metron.analytics.workout_comparison import lap_pattern
    from metron.persistence.explorer import Recording
    from metron.persistence.schema import Connection

    work = (1000, 230, 160)
    recovery = (200 if moving else 0, 90, 130)
    raw = [(*lap, i, "interval") for i, lap in enumerate([work, recovery, work, recovery, work])]
    db = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchall=lambda: raw))
    row = SimpleNamespace(processing=uuid4(), summary=SimpleNamespace(timer_duration_s=870))
    expected = ((work,) * 3, (90, 90), (0, 2, 4)) if moving else ((), (), ())
    assert lap_pattern(cast(Connection, db), cast(Recording, row)) == expected


def test_workout_candidates_exclude_future_and_owned_members():
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace
    from uuid import uuid4

    from metron.analytics.workout_comparison import earlier
    from metron.api.sessions import Catalogue

    anchor, prior, future, child, overlapping = (uuid4() for _ in range(5))
    start = datetime(2026, 2, 1, 9, tzinfo=UTC)

    def fact(offset, length):
        return SimpleNamespace(
            start=start + timedelta(hours=offset), end=start + timedelta(hours=offset + length)
        )

    cat = SimpleNamespace(
        facts={
            anchor: fact(0, 2),
            prior: fact(-24, 1),
            future: fact(1, 1),
            child: fact(-23, 1),
            overlapping: fact(-1, 2),
        },
        owner_ids={prior: prior, child: prior},
        states={
            prior: SimpleNamespace(
                members=[SimpleNamespace(activity_id=prior), SimpleNamespace(activity_id=child)]
            )
        },
    )
    assert earlier(cast(Catalogue, cat), anchor, 12) == [prior]
