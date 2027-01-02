from datetime import date, timedelta
from uuid import UUID

import pytest

from metron.analytics.aerobic_progress import Sample, bands, change, series
from metron.domain.efficiency import periods

CUTOFF = date(2026, 12, 31)
SPAN = periods(CUTOFF, 56)


def sample(offset: int, context: int = 135, value: float = 3.2) -> Sample:
    return Sample(
        id=UUID(int=offset),
        day=SPAN.previous_first + timedelta(days=offset),
        title="Fixture run",
        context=context,
        value=value,
    )


def test_progress_uses_a_shared_prior_period_and_does_not_bridge_sparse_weeks():
    runs = [
        sample(1, value=3.0),
        sample(2),
        sample(3, value=3.4),
        sample(85, value=3.52),
        sample(95, value=3.52),
        sample(100, value=3.52),
        *[sample(offset, context=145) for offset in range(85, 105)],
    ]
    result = series(bands(runs, SPAN, 10), SPAN, 10)
    assert result.band == (130, 140)
    assert result.baseline == 3.2 and result.baseline_count == 3
    assert result.samples[-1].change == pytest.approx(10)
    assert result.rolling[-1].change == pytest.approx(10)
    assert any(row.change is None and row.count == 1 for row in result.rolling)
    two_runs = [row for row in result.rolling if row.count == 2]
    assert two_runs and all(row.change is not None for row in two_runs)
    assert change(98, 98) == 0


@pytest.mark.parametrize("runs", [[], [sample(1), sample(90)]], ids=["no_runs", "sparse"])
def test_progress_requires_two_baseline_runs(runs):
    result = series(bands(runs, SPAN, 10), SPAN, 10)
    assert result.baseline is None and result.rolling == []
    assert [point.change for point in result.samples] == [None] * len(runs)


def test_explicit_duration_band_uses_two_earlier_runs():
    runs = [
        sample(1, 112),
        sample(3, 99),
        sample(8, 100),
        sample(4, 155),
        sample(12, 159),
        sample(91, 150),
    ]
    groups = bands(runs, SPAN, 30)
    assert series(groups, SPAN, 30).band == (90, 120)
    chosen = series(groups, SPAN, 30, selected=150)
    assert chosen.band == (150, 180)
    assert chosen.baseline_count == 2 and chosen.baseline == 3.2
    assert series(groups, SPAN, 30, selected=180).band is None
