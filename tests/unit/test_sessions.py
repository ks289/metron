from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from metron.domain import intensity, sessions
from metron.domain.summary import Summary

START = datetime(2026, 4, 4, 10, tzinfo=UTC)


def recording(number, offset, *, treadmill=False, **changes):
    facts = dict.fromkeys(Summary.model_fields)
    facts.update(
        sport="running",
        field_notes=(),
        start_at_utc=START + timedelta(seconds=offset),
        distance_m=8000 if treadmill else 3000,
        timer_duration_s=1800 if treadmill else 900,
        elapsed_duration_s=1800 if treadmill else 900,
        indoor=True if treadmill else None,
        subtype="treadmill" if treadmill else "generic",
    )
    facts.update(changes)
    return sessions.Recording(UUID(int=number), START.date(), Summary.model_validate(facts), None)


@pytest.mark.parametrize(
    "variant, grouped",
    [
        ("bracketed", True),
        ("gap_limit", True),
        ("gap_exceeded", False),
        ("overlap", False),
        ("unverified_end", False),
        ("different_day", False),
        ("race_leg", False),
        ("no_return", False),
        ("confirmed_membership", False),
        ("ungrouped_anchor", False),
        ("ambiguous_shared_leg", False),
    ],
)
def test_treadmill_detector_checks_both_legs(variant, grouped):
    before = recording(1, 0, elapsed_duration_s=None if variant == "unverified_end" else 900)
    main = recording(
        2,
        {
            "gap_limit": 1500,
            "gap_exceeded": 1501,
            "overlap": 899,
        }.get(variant, 1200),
        treadmill=True,
    )
    after = recording(3, 3450)
    if variant == "different_day":
        after = replace(after, day=START.date() + timedelta(days=1))
    if variant == "race_leg":
        before = replace(before, purpose="Race")
    candidates = [after, before, main] if variant != "no_return" else [before, main]
    if variant == "ambiguous_shared_leg":
        candidates += [recording(4, 4700, treadmill=True), recording(5, 6800)]
    found = sessions.detect(
        candidates,
        {before.id} if variant == "confirmed_membership" else set(),
        {main.id} if variant == "ungrouped_anchor" else set(),
    )
    assert bool(found) is grouped
    if found:
        assert [m.role for m in found[0].members] == ["warmup", "main", "cooldown"]


@pytest.mark.parametrize(
    "local, fit, connect, expected",
    [
        (None, 10, 10, 1),
        (None, 100, None, 10),
        (None, 0, 0, None),
        (None, None, 80, None),
        (None, 255, None, None),
        (9, 70, 70, 9),
        (None, 65, 80, 6.5),
        (None, 70, True, 7),
    ],
)
def test_effort_mapping_preserves_source_scale(local, fit, connect, expected):
    result = sessions.effort(local, fit, connect)
    assert result.effective == expected
    assert result.fit_raw == fit
    assert result.source == (
        "local" if local is not None else "fit" if expected is not None else None
    )
    assert result.connect_raw == (None if isinstance(connect, bool) else connect)


def test_unpaired_distance_and_bad_intervals_are_not_included_in_pace():
    r = recording(1, 0, elapsed_duration_s=5, timer_duration_s=5)
    samples = [
        intensity.Sample(START + timedelta(seconds=i), 3.5, hr, distance_m=d)
        for i, (hr, d) in enumerate(
            ((150, 0), (151, 3), (None, 1000), (152, 1), (153, 4), (153, 7))
        )
    ]
    events = [
        intensity.Event(START, "start"),
        intensity.Event(START + timedelta(seconds=5), "stop"),
    ]
    segment = sessions.Segment(
        start_s=0, end_s=5, role="main", selection=1, processing_id=UUID(int=7)
    )
    slice_ = sessions.Measurements(r, samples, events).measure(segment)
    total = sessions.combine([slice_])
    assert total.timer_s == 5 and total.timer_complete and total.distance_m == 9
    assert total.paired_s == total.hr_s == 3 and total.hr_bpm == pytest.approx(455 / 3)
    assert total.pace_s_km == pytest.approx(1000 / 3) and not total.pace_complete
    assert not total.distance_complete
    missing = sessions.combine([slice_], chronology=False)
    assert missing.pace_s_km is None and missing.hr_bpm is None and missing.distance_m is None


@pytest.mark.parametrize(
    "end, elapsed, next_start, expected",
    [
        (20, 20, 20, (20, "recorded_end")),
        (0, 20, 20, (20, "lap_elapsed")),
        (0, 19.7, 20, (20, "lap_elapsed")),
        (0, 20, 35, None),
        (40, 20, 20, (20, "lap_elapsed")),
        (0, 20, None, None),
        (5, None, None, (5, "recorded_end")),
    ],
)
def test_lap_bounds_need_source_support(end, elapsed, next_start, expected):
    assert sessions.lap_bound(0, end, elapsed, next_start) == expected
