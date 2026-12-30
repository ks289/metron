from datetime import UTC, date, datetime, timedelta
from math import exp

import pytest

from metron.domain import intensity, load

START = datetime(2026, 2, 2, tzinfo=UTC)
PROFILE = load.Profile(
    revision=1,
    saved_at=START,
    effective_day=START.date(),
    resting_bpm=50,
    maximum_bpm=190,
    coefficients="banister_men",
    resting_source="fixture",
    maximum_source="fixture",
)


def recording(timer, seen, hr):
    samples = [intensity.Sample(START + timedelta(seconds=s), None, hr) for s in range(seen + 1)]
    events = [
        intensity.Event(START, "start"),
        intensity.Event(START + timedelta(seconds=timer), "stop"),
    ]
    return samples, events


@pytest.mark.parametrize(
    ("covered", "hr", "expected"),
    [
        (10, 150, None),
        (9, 150, "covered_time_only"),
        (8, 150, "insufficient_hr_coverage"),
        (10, 200, "insufficient_hr_coverage"),
        (10, 50, None),
    ],
)
def test_banister_uses_admissible_observed_time(covered, hr, expected):
    samples, events = recording(10, covered, hr)
    score = load.measure_trimp(samples, events, 10, PROFILE)
    assert score.reason == expected and score.profile_revision == 1
    if expected != "insufficient_hr_coverage":
        fraction = (hr - 50) / 140
        assert score.value == pytest.approx(covered / 60 * 0.64 * fraction * exp(1.92 * fraction))
        assert score.mean_bpm == hr
    elif hr > PROFILE.maximum_bpm:
        assert score.out_of_range_s == 10 and score.observed_s == 0
    else:
        assert score.observed_s == covered and score.value is None


def test_missing_profile_still_reports_observed_hr_and_peak_windows_do_not_bridge():
    samples, events = recording(60, 60, 150)
    samples = [sample for i, sample in enumerate(samples) if i != 30]
    score = load.measure_trimp(samples, events, 60, None)
    assert score.mean_bpm == 150 and score.observed_s == 58
    assert score.reason == "missing_hr_profile" and score.value is None
    peaks = load.sustained_peaks(samples, events, 60)
    assert set(peaks) == {15} and peaks[15].mean_bpm == 150
    assert load.effective([PROFILE], date(2026, 2, 1)) is None
    latest = load.effective([PROFILE, PROFILE.model_copy(update={"revision": 2})], START.date())
    assert latest is not None and latest.revision == 2


@pytest.mark.parametrize(
    ("seconds", "effort", "verified", "amount", "reason"),
    [
        (3600, 6, True, 360, None),
        (0, 6, True, 0, None),
        (60, None, True, None, "missing_rpe"),
        (None, 6, True, None, "missing_timer"),
        (3600, 6, False, None, "unverified_group_chronology"),
    ],
)
def test_grouped_rpe_preserves_missing_and_uses_timer_minutes(
    seconds, effort, verified, amount, reason
):
    result = load.measure_rpe(
        seconds, effort, "fit" if effort else None, group=True, chronology=verified
    )
    assert result.value == amount and result.reason == reason
    assert result.basis == "treadmill_group"


def test_fixed_reference_and_dated_manual_precedence():
    old = PROFILE.model_copy(update={"garmin_reference": True})
    current = old.model_copy(update={"revision": 2, "maximum_bpm": 195})
    manual = PROFILE.model_copy(update={"revision": 3})
    versions = [old, current, manual]
    assert load.effective(versions, None) is None
    assert load.effective(versions, START.date() - timedelta(days=1)) == current
    assert load.effective(versions, START.date()) == manual


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"[]", "missing_hr_settings"),
        (b'[{"sport":"RUNNING","restingHeartRateUsed":true}]', "invalid_hr_settings"),
        (
            b'[{"sport":"DEFAULT"},{"sport":"DEFAULT","maxHeartRateUsed":200}]',
            "conflicting_hr_settings",
        ),
        (b"[null]", "invalid_hr_settings"),
    ],
    ids=["absent", "boolean", "conflicting", "invalid-entry"],
)
def test_unusable_garmin_settings(data, reason):
    from metron.ingestion.garmin.hr_profile import configured_pair
    from metron.ingestion.garmin.personal import PilotError

    with pytest.raises(PilotError, match=reason):
        configured_pair(data)
