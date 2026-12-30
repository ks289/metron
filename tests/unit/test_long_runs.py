import pytest

from metron.domain import long_runs as long
from metron.ingestion.garmin.connect import route_environment


@pytest.mark.parametrize(
    ("distance", "timer", "medians", "purpose", "review", "expected"),
    [
        (20_000, 7199, (None, None), None, None, ()),
        (20_001, 7200, (None, None), None, None, ("distance_over_20km", "time_at_least_two_hours")),
        (15_000, 4500, (10_000, 3000), None, None, ("relative_to_prior_training",)),
        (15_000, 4499, (10_000, 3000), None, None, ()),
        (14_499, 4500, (10_000, 3000), None, None, ()),
        (15_000, 4500, (10_000, 4000), None, None, ()),
        (None, None, (None, None), "Easy long run", None, ("intended_long_run",)),
        (None, None, (None, None), None, "long_run_included", ("athlete_included",)),
        (25_000, 9000, (None, None), "Long run", "long_run_excluded", ()),
    ],
    ids=[
        "fixed-boundary",
        "fixed-both",
        "relative",
        "relative-minimum",
        "relative-distance",
        "relative-time",
        "purpose",
        "include",
        "exclude",
    ],
)
def test_long_run_qualification(distance, timer, medians, purpose, review, expected):
    assert long.eligibility(distance, timer, *medians, purpose, review) == expected


@pytest.mark.parametrize(
    ("hr", "climb", "paired", "split", "treadmill", "reason", "qualification"),
    [
        (143, 0, 960, False, False, None, None),
        (143, 0, 959, False, False, "insufficient_paired_coverage", None),
        (None, 0, 1200, False, False, "insufficient_paired_coverage", None),
        (143, 60, 1200, False, False, "grade_changed", None),
        (143, None, 1200, False, False, None, "grade_unavailable"),
        (143, 60, 1200, False, True, None, None),
        (143, 0, 1200, True, False, "no_comparable_steady_windows", None),
    ],
    ids=[
        "exact-coverage",
        "under-coverage",
        "missing-hr",
        "steeper",
        "unknown-elevation",
        "treadmill",
        "timer-break",
    ],
)
def test_segmented_steady_windows(hr, climb, paired, split, treadmill, reason, qualification):
    early = long.Piece(900, 2100, 4000, 140, 0, 0)
    # 306 s/km late, exactly 2% slower than the early window.
    late = long.Piece(2100, 2100 + paired, paired / 0.306, hr, climb, 0)
    rest = long.Piece(late.end, 3300, (3300 - late.end) / 0.306, None, 0, 0)
    chunks = [[early], [late, rest]] if split else [[early, late, rest]]
    result = long.choose_windows(chunks, [(900, 3300)], treadmill=treadmill)
    assert (result.reason, result.qualification) == (reason, qualification)
    if reason is None:
        assert result.early is not None and result.late is not None
        assert result.early.paired_s == 1200
        assert result.late.paired_s == paired
        assert result.percent == pytest.approx(100 * (1 - (300 * 140) / (306 * 143)))
        assert result.pace_fade_s_km == pytest.approx(6)
        assert result.pace_change_at_similar_hr == pytest.approx(6)
        assert result.hr_change_at_similar_pace == pytest.approx(3)


@pytest.mark.parametrize(
    ("listing", "expected"),
    [
        ({"activityType": {"typeKey": "trail_running"}}, "trail"),
        ({"activityType": {"typeKey": "treadmill_running"}}, "treadmill"),
        ({"startLatitude": 0, "startLongitude": 5}, "outdoor"),
        ({"startLatitude": 0, "startLongitude": 0}, None),
        ({"startLatitude": 95, "startLongitude": 5}, None),
        ({"startLatitude": 50, "startLongitude": True}, None),
        ({"activityType": {"typeKey": "running"}}, None),
    ],
    ids=["trail", "treadmill", "route", "placeholder", "invalid", "boolean", "generic"],
)
def test_route_environment_uses_only_attributable_listing_evidence(listing, expected):
    assert route_environment(listing) == expected
