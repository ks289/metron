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
