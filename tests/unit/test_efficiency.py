from dataclasses import replace
from datetime import date, timedelta
from uuid import UUID

import pytest

from metron.analytics.efficiency import LongPoint, comparable, preceding_distance
from metron.domain import efficiency as rules
from metron.domain.long_runs import Drift, Piece, Window

DAY = date(2026, 12, 31)


def piece(first, end, speed=4, hr=140):
    return Piece(first, end, (end - first) * speed, hr, 0, 0)


def point(number, hr, pace):
    key = UUID(int=number)
    return rules.Point(
        id=key,
        session_id=key,
        day=DAY,
        title="Fixture",
        environment="outdoor",
        terrain="lower_climbing",
        selection=1,
        window=Window(900, 2100, 1200, pace, hr, 0, 0, pace),
    )


@pytest.mark.parametrize(
    ("chunks", "result"),
    [
        ([[piece(900, 1500), piece(1500, 2100)]], ""),
        ([[piece(900, 1499)], [piece(1500, 2100)]], "short_steady_span"),
        ([[piece(900, 1500, hr=None), piece(1500, 2100)]], "insufficient_paired_coverage"),
        ([[piece(900, 1500, speed=3), piece(1500, 2100, speed=4)]], "changing_pace_or_grade"),
    ],
    ids=["stable", "paused", "missing_hr", "pace_change"],
)
def test_fixed_windows_preserve_pause_and_coverage(chunks, result):
    window, reason = rules.first_steady(chunks, [(900, 2100)], 1200)
    assert reason == result
    if reason:
        assert window is None
    else:
        assert window and window.paired_s == 1200 and window.pace_s_km == 250


def test_treadmill_override_only_changes_matching_moving_interval():
    rows = [piece(0, 1), piece(1, 2), piece(2, 3, speed=0), piece(3, 4)]
    updated = rules.corrected(rows, [(1, 3, 200)])
    assert [r.metres for r in updated] == [4, 5, 0, 4]
    assert all(a.hr == b.hr for a, b in zip(rows, updated, strict=True))


@pytest.mark.parametrize(
    ("axis", "new_hr", "new_pace", "count", "change", "reason"),
    [
        ("hr", 142, 285, 3, -15, None),
        ("hr", 148, 285, 4, None, "different_typical_effort"),
        ("hr", 142, 285, 2, None, "too_few_runs"),
        ("pace", 145, 303, 3, 4, None),
    ],
    ids=["same_hr", "different_hr", "small_group", "same_pace"],
)
def test_bands_compare_run_medians_with_common_effort(
    axis, new_hr, new_pace, count, change, reason
):
    old = [point(n, 141, 300) for n in range(1, 5)]
    recent = [point(n, new_hr, new_pace) for n in range(5, 5 + count)]
    rows = rules.summaries(old, recent, axis, 10 if axis == "hr" else 15)
    [band] = rows
    assert band.change == change and band.reason == reason
    assert band.recent_count == count


def test_curve_requires_observed_support_and_held_out_runs():
    # Linear relationship, with enough runs per band that interpolation beats bin medians.
    previous = [point(i, 130 + i, 400 - 2 * i) for i in range(1, 29)]
    recent = [point(i + 30, 130 + i, 390 - 2 * i) for i in range(1, 29)]
    curves = rules.shared_curves(previous, recent, "hr", 10)
    assert len(curves) == 2 and curves[0][0][0] >= 130 and curves[0][-1][0] <= 158
    assert rules.interpolate(curves[0], 159) is None
    assert rules.shared_curves(previous[:3], recent, "hr", 10) == []


@pytest.mark.parametrize(
    ("setting", "hr", "pace", "ascent", "start", "main_s", "match"),
    [
        ("outdoor", 145, 310, 0.015, 5100, 7200, True),
        ("treadmill", 145, 310, None, 5100, 7200, False),
        ("outdoor", 146, 310, 0.015, 5100, 7200, False),
        ("outdoor", 145, 316, 0.015, 5100, 7200, False),
        ("outdoor", 145, 310, 0.016, 5100, 7200, False),
        ("outdoor", 145, 310, 0.015, 5101, 7200, False),
        ("outdoor", 145, 310, 0.015, 5100, 7201, False),
    ],
    ids=["at_limits", "environment", "hr", "pace", "grade", "late_position", "main_duration"],
)
def test_durability_matches_comparable_prior_runs(setting, hr, pace, ascent, start, main_s, match):
    early = point(1, 140, 300).window
    late = replace(early, first=4200, end=5400)
    reference = LongPoint(
        id=UUID(int=1),
        recording_id=UUID(int=1),
        day=DAY,
        title="Reference run",
        main_s=6000,
        late_elapsed_s=5400,
        environment="outdoor",
        tags=[],
        drift=Drift(early, late, 1.4),
        terrain="lower_climbing",
    )
    other = reference.model_copy(
        update={
            "id": UUID(int=2),
            "main_s": main_s,
            "environment": setting,
            "drift": Drift(
                replace(early, hr=hr, pace_s_km=pace, ascent_per_m=ascent),
                replace(late, first=start, end=start + 1200),
                1.0,
            ),
        }
    )
    assert comparable(reference, other) is match


@pytest.mark.parametrize(
    ("distance", "earliest_offset", "expected"),
    [(12000, 8, 20000), (None, 8, None), (12000, 6, None)],
    ids=["previous_week_only", "missing_recording_distance", "archive_starts_late"],
)
def test_durability_shows_previous_week_distance_only_when_supported(
    distance, earliest_offset, expected
):
    daily = {
        DAY: [42_195],
        DAY - timedelta(days=1): [4000, 4000],
        DAY - timedelta(days=7): [distance],
        DAY - timedelta(days=8): [10_000],
    }
    assert preceding_distance(DAY, daily, DAY - timedelta(days=earliest_offset)) == expected
