from datetime import date, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from experiments import forecast_replay as replay

from metron.performance.reference import Mark, equivalent
from metron.persistence.performance import Result

DAY = date(2026, 7, 18)


def result(number, days, distance, time_s, *, effort="Maximal", activity=None, kind="race"):
    return Result(
        result_id=UUID(int=number),
        revision=1,
        saved_at="2026-12-31T16:00:00Z",
        event_day=DAY - timedelta(days=days),
        event_name="Fixture",
        kind=kind,
        distance_mm=round(distance * 1000),
        finish_ms=round(time_s * 1000),
        timing="chip",
        effort=effort,
        relevance="Representative",
        activity_id=activity,
    )


def test_cutoff_filters_future_events_group_members_and_trials():
    group = UUID(int=201)
    target = result(1, 0, 10000, 3000, activity=group)
    same_group = result(2, 7, 5000, 1250, activity=UUID(int=202))
    boundary = result(3, 7, 5000, 1200)
    future = result(4, 6, 5000, 1000)
    trial = result(5, 8, 5000, 1255, kind="trial")
    hard = result(6, 9, 10000, 3000, effort="Hard")
    prior = replay.pools(
        [target, same_group, boundary, future, trial, hard],
        target,
        DAY - timedelta(days=7),
        {same_group.activity_id: group},
    )
    assert prior == [boundary, hard]
    [forecast] = replay.forecasts(prior, 10000, DAY - timedelta(days=7))
    assert forecast.model == "fixed_riegel"
    assert forecast.anchors == (boundary,)
    assert forecast.time_s == pytest.approx(equivalent(Mark(5000, 1200), 10000).time_s)


@pytest.mark.parametrize("within_block", [True, False], ids=["paired", "separate-periods"])
def test_personal_fit_requires_within_period_distance_contrast(within_block):
    base = result(1, 10, 5000, 1200)
    later = result(2, 24 if within_block else 94, 10000, 1200 * 2**1.12)
    prior = [base, later]
    model = {p.model: p for p in replay.forecasts(prior, 5000, DAY)}
    assert {"last_exact", "fixed_riegel", "weighted_fixed"} <= model.keys()
    if within_block:
        slope, _ = replay.within_period_slope(prior, DAY)
        assert slope == pytest.approx((1.12 + 3 * 1.06) / 4, abs=0.00001)
        assert "personal" in model
        assert "personal" not in {p.model for p in replay.forecasts(prior, 3000, DAY)}
    else:
        assert replay.within_period_slope(prior, DAY) is None
        assert "personal" not in model


def test_london_summer_end_of_day_and_adjacent_event_cluster():
    london = ZoneInfo("Europe/London")
    assert replay.boundary(DAY, london).isoformat() == "2026-07-18T22:59:59.999999+00:00"
    events = [result(1, 0, 21097.5, 5000), result(2, 6, 10000, 2500), result(3, 18, 5000, 1300)]
    assert list(dict(replay.clusters(events)).values()) == [1, 2, 2]
