from datetime import date, timedelta

import pytest

from metron.domain.zone_recency import summarise

TODAY = date(2025, 7, 1)


@pytest.mark.parametrize(
    ("half_life", "old_share", "count", "quartiles"),
    [
        (None, 0.5, 2.0, (100, 100, 160)),
        (60, 0.2, 25 / 17, (160, 160, 160)),
    ],
    ids=["unweighted", "120-day-old-observation-quarter-weight"],
)
def test_weighting_and_historical_cutoff(half_life, old_share, count, quartiles):
    evidence = [
        (TODAY - timedelta(days=120), 100),
        (TODAY, 160),
        (TODAY + timedelta(days=1), 200),
        (TODAY, float("nan")),
    ]
    result = summarise(evidence, TODAY, half_life_days=half_life, older_than_days=119)
    assert result is not None and result.observations == 2
    assert result.latest == TODAY and result.quartiles == quartiles
    assert result.older_share == pytest.approx(old_share)
    assert result.effective_count == pytest.approx(count)
    assert result.mean == pytest.approx(old_share * 100 + (1 - old_share) * 160)


def test_empty_future_and_stale_evidence():
    day = TODAY - timedelta(days=2000)
    assert summarise([(TODAY + timedelta(days=1), 100)], TODAY, half_life_days=1) is None
    stale = summarise([(day, 135)], TODAY, half_life_days=1)
    assert stale is not None and stale.latest == day and stale.older_share == 1
    assert stale.quartiles == (135, 135, 135)
    with pytest.raises(ValueError, match="Half-life"):
        summarise([], TODAY, half_life_days=0)
