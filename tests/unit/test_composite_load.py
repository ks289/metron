from dataclasses import replace
from datetime import date, timedelta

import pytest
from experiments.composite_load import Week, compare


def test_reference_is_paired_closed_history_only():
    weeks = [Week(date(2026, 1, 4) + timedelta(weeks=i), 100, 200, 1000, (1,)) for i in range(8)]
    target = replace(weeks[-1], end=date(2026, 3, 1), rpe=120, trimp=160)
    later = replace(target, end=date(2026, 3, 8), rpe=9999)
    result = compare([*weeks, target, later])[target.end]
    assert result.reference_dates == tuple(w.end for w in weeks)
    assert (result.rpe, result.trimp, result.score(), result.score(0.25)) == (120, 80, 100, 90)
    rest = replace(target, rpe=0, trimp=0, profiles=())
    assert compare([*weeks, rest])[rest.end].score() == 0


@pytest.mark.parametrize(
    "change",
    [{"rpe": None}, {"trimp": None}, {"profiles": (2,)}, {"trimp": 0}],
    ids=["missing-rating", "partial-hr", "changed-profile", "zero-median"],
)
def test_insufficient_comparable_reference(change):
    weeks = [Week(date(2026, 1, 4) + timedelta(weeks=i), 100, 200, 1000, (1,)) for i in range(9)]
    altered = [replace(w, **change) for w in weeks[:-1]]
    assert weeks[-1].end not in compare([*altered, weeks[-1]])
