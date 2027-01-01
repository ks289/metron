from datetime import date, timedelta
from uuid import uuid4

import pytest

from metron.domain.long_runs import Piece
from metron.performance import preparation as p
from metron.performance import reference
from metron.persistence.performance import Result

DAY = date(2026, 12, 6)
BAND = p.Band(low=240, high=260, pace=250, source="goal")


def race(day, length, time, *, effort="Maximal"):
    return Result(
        result_id=uuid4(),
        revision=1,
        saved_at="2026-12-07T00:00:00Z",
        event_day=day,
        event_name="Test race",
        kind="race",
        timing="chip",
        distance_mm=round(length * 1000),
        finish_ms=time * 1000,
        relevance="Representative",
        effort=effort,
    )


@pytest.mark.parametrize(
    ("pace", "side"),
    [(239.99, "faster"), (240, "in_range"), (260, "in_range"), (260.01, "slower")],
)
def test_pace_boundaries(pace, side):
    assert p.side(pace, BAND) == side


def test_marathon_reference_precedence_and_age():
    half = race(DAY - timedelta(days=141), 21097.5, 5070)
    full = race(DAY, p.MARATHON, 10807)
    hard = race(DAY - timedelta(days=15), 10000, 2350, effort="Hard")
    later = race(DAY + timedelta(days=1), 21097.5, 4900)
    review = p.race_review(full, [half, full, hard, later])
    assert review.anchor == half
    assert review.difference_s == pytest.approx(236.397185)
    assert review.reference_age_days == 141
    assert [r for r, _ in review.alternatives] == [hard]
    recent = race(DAY - timedelta(days=14), 10000, 2350)
    assert p.shorter([half, recent], DAY) == recent
    assert p.band_for(1500, DAY, [full, later], [], 0.03, None) is None
    goal = p.band_for(
        1500, DAY, [full], [], 0.03, reference.Mark(p.MARATHON, 10800), equivalents=True
    )
    assert goal and goal.source == "goal"


def test_pause_misses_and_distance_changes_preserve_work_totals():
    uid = uuid4()
    pieces = (
        Piece(0, 300, 1200, 170, None, None),
        Piece(302, 602, 1200, None, None, None),
        Piece(602, 900, None, 170, None, None),
        Piece(900, 1500, 2400, 171, None, None),
    )
    session = p.Session(
        uid,
        DAY,
        "Test session",
        "Long run",
        "outdoor",
        1498,
        4800,
        5,
        True,
        [p.Work(uid, 0, 1500, "Recorded work", "work", pieces)],
    )
    actual = p.session_view(session, BAND, None, 1200)
    assert actual.work.in_range == 1200
    assert actual.work.in_range_m == 4800
    assert actual.work.eligible_s == 1498
    assert actual.work.hr_s == 1198
    assert actual.longest_s == 600 and actual.substantial
    assert actual.late_s == 900
    uncovered = p.session_view(session, None, None, 1200)
    assert uncovered.work.observed_s == actual.work.observed_s
    assert uncovered.late_s is None and not uncovered.substantial
    faster = p.session_view(session, BAND.model_copy(update={"low": 260, "high": 280}), None, 1200)
    assert faster.work.faster == actual.work.in_range
    view = p.summarize(p.MARATHON, DAY, [session], {DAY: BAND}, [])
    assert sum(w.work.in_range for w in view.weeks) == actual.work.in_range
