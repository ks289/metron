from datetime import UTC, datetime, timedelta

import pytest

from metron.domain.intensity import Boundary, Event, Interval, Ledger, Sample, active_windows
from metron.domain.intensity import intervals as covered

START = datetime(2024, 1, 1, tzinfo=UTC)


def stamp(seconds):
    return None if seconds is None else START + timedelta(seconds=seconds)


def events(*values):
    return [Event(stamp(at), state) for at, state in values]


@pytest.mark.parametrize(
    ("pace", "lt1", "lt2", "values"),
    [
        (True, 360, 300, [361, 360, 301, 300, 299]),
        (False, 145, 165, [144, 145, 164, 165, 166]),
    ],
    ids=["reverse-pace-order", "ascending-hr-order"],
)
def test_domain_edges(pace, lt1, lt2, values):
    boundary = Boundary(lt1, lt2, None, None)
    assert [boundary.bucket(value, pace=pace) for value in values] == [0, 1, 1, 2, 2]


@pytest.mark.parametrize(
    ("timeline", "expected"),
    [
        ([0, 1, 2, 4, 5, 6, 7, 8], [(0, 1), (1, 2), (6, 7), (7, 8)]),
        ([0, 1, 1, 2, 3, 6, 7, 8], [(2, 3), (6, 7), (7, 8)]),
        ([0, 1, None, 2, 3, 5, 4, 4.5, 6, 7], [(0, 1), (2, 3), (6, 7)]),
    ],
    ids=["paused", "duplicate", "untimed-and-reversed"],
)
def test_intervals_do_not_bridge_bad_evidence(timeline, expected):
    samples = [Sample(stamp(at), 4, 145) for at in timeline]
    windows = [Interval(stamp(0), stamp(3)), Interval(stamp(6), stamp(8))]
    actual = [(a.at, b.at) for _, a, b in covered(samples, windows)]
    assert actual == [(stamp(a), stamp(b)) for a, b in expected]


@pytest.mark.parametrize(
    ("sequence", "summary", "reason"),
    [
        ([], None, "no_timer_events"),
        ([(0, "start"), (None, "stop")], None, "ambiguous_timer_events"),
        ([(1, "start"), (0, "stop")], None, "ambiguous_timer_events"),
        ([(0, "start")], None, "ambiguous_timer_events"),
        ([(0, "stop")], None, "ambiguous_timer_events"),
        ([(0, "start"), (1, "unknown"), (2, "stop")], None, "ambiguous_timer_events"),
        ([(0, "start"), (2, "stop")], 0.9, "timer_summary_mismatch"),
        ([(0, "start"), (2, "stop")], 1, None),
        ([(0, "start"), (2, "stop")], None, None),
    ],
    ids=[
        "missing",
        "untimed",
        "reversed",
        "unclosed",
        "unpaired",
        "unknown",
        "mismatch",
        "quantisation-boundary",
        "no-summary",
    ],
)
def test_timer_requires_credible_active_windows(sequence, summary, reason):
    windows, actual = active_windows(events(*sequence), summary)
    assert actual == reason
    assert [w.seconds for w in windows] == ([] if reason else [2])


def test_weighting_pause_and_axis_coverage():
    timeline = events((0, "start"), (4, "stop"), (6, "start"), (8, "stop"))
    rows = [
        Sample(stamp(t), speed, hr)
        for t, speed, hr in (
            (0, 2, 140),
            (1, 4, 150),
            (3, 0, 160),
            (4, 5, None),
            (6, 4, 170),
            (7, 5, 175),
            (8, 5, 180),
        )
    ]
    ledger = Ledger()
    pace = Boundary(400, 250, (380, 420), (240, 260))
    hr = Boundary(150, 170, (148, 152), (168, 172))
    ledger.add(rows, timeline, 6, 8, pace, hr, (245, 255), gap_s=3)
    assert (ledger.active_s, ledger.elapsed_s, ledger.eligible_s) == (6, 8, 6)
    assert ledger.pace.domains == [1, 0, 2]
    assert ledger.hr.domains == [1, 2, 2]
    assert ledger.pace.usable_s == 3 and ledger.pace.zero_s == 3
    assert ledger.hr.usable_s == 5
    assert ledger.pace.near_lt1.time == 0 and ledger.pace.near_lt1.eligible_s == 3
    assert ledger.marathon.time == 1 and ledger.marathon.eligible_s == 3
    ledger.add(rows, timeline, 6, None, None, None, None, gap_s=3)
    assert ledger.pace.usable_s == 6 and ledger.pace.domains == [1, 0, 2]
    assert ledger.marathon.eligible_s == 3
