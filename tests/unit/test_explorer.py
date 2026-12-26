from datetime import UTC, datetime, timedelta

import pytest

from metron.persistence.explorer import Point, sample, signal_points


@pytest.mark.parametrize("pace", [False, True])
def test_signal_discontinuities(pace):
    start = datetime(2026, 1, 1, tzinfo=UTC)

    def at(seconds):
        return start + timedelta(seconds=seconds)

    rows = [
        (0, at(-1), 2, False, None),
        (1, at(0), 2, False, None),
        (2, at(1), 4, False, None),
        (3, at(2), None, False, None),
        (4, at(3), 2, False, None),
        (5, at(4), 2, True, 1),
        (6, at(5), 2, False, 2),
        (7, at(6), 2, False, 4),
        (8, None, 2, False, None),
        (9, at(9), 0, False, 4),
        (10, at(10), 2, False, 4),
        (11, at(10), 2, False, 4),
        (12, at(9), 2, False, 4),
        (13, at(20), 2, False, 4),
    ]
    out = signal_points(rows, start, pace=pace)
    assert [p.seq for p in out] == (
        [1, 2, 4, 6, 7, 10, 11, 12, 13] if pace else [1, 2, 4, 6, 7, 9, 10, 11, 12, 13]
    )
    assert out[:2] == [Point(1, 0, 500 if pace else 2, 1), Point(2, 1, 250 if pace else 4, 1)]
    assert out[-4].segment < out[-3].segment < out[-2].segment < out[-1].segment
    assert out[3].segment != out[4].segment


def test_sampling_preserves_extrema_and_segment_ids():
    rows = [Point(i, i, v, 0 if i < 2 else 1) for i, v in enumerate([2, 99, 0, 7, 2])]
    assert sample(rows, 0, 4, 8) == rows
    assert sample(rows, 0, 4, 4) == [rows[i] for i in (0, 1, 2, 4)]


@pytest.mark.parametrize("pace", [False, True], ids=["hr-spike", "pace-spike"])
def test_window_medians_with_short_gaps_and_pauses(pace):
    from metron.persistence.explorer import SMOOTH_MAX_GAP_S, window_medians

    start = datetime(2026, 1, 1, tzinfo=UTC)
    values = [2, 3, 0.001, None, 3, 3, 3]
    rows = [(i, start + timedelta(seconds=i), v, False, 0) for i, v in enumerate(values)]
    rows += [(7, start + timedelta(seconds=7), 8, True, 1)]
    rows += [(8 + i, start + timedelta(seconds=9 + i), 4, False, 2) for i in range(3)]
    rows += [(11 + i, start + timedelta(seconds=22 + i), 5, False, 2) for i in range(3)]
    rows += [(14, start + timedelta(seconds=32), 100, False, 2)]
    observed = signal_points(rows, start, pace=pace, max_gap_s=SMOOTH_MAX_GAP_S)
    medians = window_medians(observed)
    assert [(p.elapsed_s, p.segment) for p in medians] == [(3, 0), (10, 1), (23, 2)]
    assert [p.value for p in medians] == pytest.approx([1000 / 3, 250, 200] if pace else [3, 4, 5])
    assert observed[2].value == pytest.approx(1_000_000 if pace else 0.001)
