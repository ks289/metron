from datetime import UTC, date, datetime

import pytest

from metron.domain.training_summary import Bounds, Contribution, periods, summarise, total

MON = date(2026, 12, 7)
SUN = date(2026, 12, 13)
NEXT = date(2026, 12, 14)
CHECK = datetime(2026, 12, 14, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    ("as_of", "method", "expected"),
    [
        (date(2027, 1, 1), "week", (date(2026, 12, 28), date(2027, 1, 4))),
        (date(2028, 2, 29), "month", (date(2028, 2, 1), date(2028, 3, 1))),
        (date(2026, 12, 1), "month", (date(2026, 12, 1), date(2027, 1, 1))),
    ],
)
def test_boundaries(as_of, method, expected):
    current, previous = periods(as_of, method, 2)
    assert (current.first, current.end) == expected and previous.end == current.first


@pytest.mark.parametrize(
    ("values", "known", "value"),
    [([None, None], 0, None), ([0, None], 1, 0), ([0.1, 0.2], 2, 0.30000000000000004)],
    ids=["missing", "zero", "unrounded"],
)
def test_metric_availability(values, known, value):
    metric = total(values, checked_empty=False)
    assert (metric.known, metric.eligible, metric.value) == (known, len(values), value)


def test_reconciles_week_and_excludes_future():
    rows = [
        Contribution(MON, 1500, 480, 500, 12),
        Contribution(MON, 5000, 1500, 1550, 0),
        Contribution(SUN, None, 780, 830, None),
        Contribution(date(2026, 12, 15), 1000, 180, 200, 8),
    ]
    checks = {MON: (False, True, CHECK), SUN: (False, True, CHECK), NEXT: (True, False, CHECK)}
    report = summarise(
        periods(NEXT, "week", 2),
        NEXT,
        rows,
        checks,
        {SUN: {"same-issue"}},
        today=NEXT,
        open_unknown=False,
    )
    current, prior = report
    assert current.in_progress and current.through == NEXT and current.recordings == 0
    assert current.coverage.provisional == 1 and current.coverage.unchecked == 0
    assert current.timer_s.value is None
    assert (prior.distance_m.value, prior.distance_m.known, prior.distance_m.eligible) == (
        6500,
        2,
        3,
    )
    assert (
        prior.timer_s.value == 2760
        and prior.elapsed_s.value == 2880
        and prior.elevation_m.value == 12
    )
    assert prior.recordings == 3 and prior.running_days == 2
    assert (prior.coverage.checked, prior.coverage.unchecked, prior.coverage.unresolved) == (
        2,
        5,
        1,
    )


@pytest.mark.parametrize("case", ["empty", "discrepancy", "listed", "unchecked", "unknown"])
def test_checked_empty_requires_evidence(case):
    checks = {MON: (False, case == "listed", CHECK)}
    if case == "unchecked":
        checks = {}
    issues = {MON: {"pending"}} if case == "discrepancy" else {}
    (row,) = summarise(
        [Bounds(MON, MON.replace(day=8))],
        NEXT,
        [],
        checks,
        issues,
        today=NEXT,
        open_unknown=case == "unknown",
    )
    assert row.recordings == 0
    assert row.distance_m.value == (0 if case == "empty" else None)


def test_historical_cutoff_does_not_make_checked_date_provisional():
    (period,) = summarise(
        periods(SUN, "week", 1),
        SUN,
        [],
        {SUN: (False, False, CHECK)},
        {},
        today=NEXT,
        open_unknown=False,
    )
    assert not period.in_progress and period.coverage.checked == 1
