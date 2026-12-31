from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from metron.performance.ladder import build
from metron.persistence.performance import Result


def mark(day="2026-01-01", finish=1200000, **updates):
    return Result.model_validate(
        dict(
            event_name="Run",
            event_day=day,
            finish_ms=finish,
            kind="race",
            timing="chip",
            distance_mm=5000000,
            result_id=uuid4(),
            revision=1,
            saved_at=datetime(2026, 1, 1, tzinfo=UTC),
            relevance="Representative",
        )
        | updates
    )


def test_history_is_distinct_from_current_and_never_bridges_gaps():
    old = mark("2024-02-28")
    tie = mark("2024-02-29")
    recent = mark("2025-02-28", 1300000)
    fast = mark("2026-01-01", 1100000, relevance="Context only")
    rows = build(
        [old, tie, recent, fast, mark(relevance=None), mark(distance_mm=21097500)],
        date(2026, 2, 28),
        12,
        False,
    ).rows
    rung = rows[2]
    assert [p.personal_best for p in rung.history] == [True, False, False, True, False]
    assert rung.best == fast and rung.selected == recent
    assert rows[4].best_gap is None and rows[4].selected_gap is None
    assert rows[0].best is None and rows[0].equivalents


@pytest.mark.parametrize(
    ("kind", "timing", "category"),
    [
        ("trial", "chip", True),
        ("race", "self_timed", True),
        ("race", "gun", False),
        ("race", "unknown", None),
    ],
)
def test_separate_timing_categories(kind, timing, category):
    result = mark(kind=kind, timing=timing)
    for trials in (True, False):
        row = build([result], date(2026, 1, 1), 12, trials).rows[2]
        assert row.best == (result if trials is category else None)


def test_matrix_compares_each_anchor_to_the_destination_best():
    ten = mark(distance_mm=10000000, finish=2350000)
    half = mark(distance_mm=21097500, finish=5070000)
    report = build([ten, half], date(2026, 12, 31), 12, False)
    assert [r.distance_m for r in report.rows] == [1500, 3000, 5000, 10000, 21097.5, 42195]
    assert report.rows[0].difference_pct == [None, None]
    for index, anchor in enumerate(report.anchors):
        row = report.rows[3 + index]
        assert row.equivalents[index] == anchor.finish_ms / 1000
        assert row.difference_pct[index] == 0
    assert report.rows[3].difference_pct[1] == pytest.approx(-2.2, abs=0.05)
    slower = report.rows[4].difference_pct[0]
    assert slower is not None and slower > 0
