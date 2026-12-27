from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from metron.domain import zone_evidence as evidence
from metron.domain import zone_preview as preview

TODAY = date(2026, 1, 1)


def effort(pace, hr, days, *, easy=False, indoor=False, drift=0.01):
    day = TODAY - timedelta(days=days)
    return preview.Effort(
        uuid4(),
        1,
        day,
        indoor,
        easy,
        evidence.Window(
            datetime.combine(day, datetime.min.time(), UTC),
            1200,
            pace,
            hr,
            1200 if hr else 0,
            10,
            0.02,
            drift,
        ),
    )


def race(pace, days):
    return preview.RaceAnchor(
        uuid4(), 1, "Synthetic race", TODAY - timedelta(days=days), 42195, 10000, pace
    )


def test_preview_uses_old_evidence_only_through_cutoff_and_keeps_signal_support_separate():
    efforts = [
        effort(311, None, 2, easy=True),
        effort(311, 133, 170, easy=True),
        effort(292, 139, 20),
        effort(299, 146, 25),
        effort(296, 150, 240),
        effort(239, 170, 30),
        effort(244, 167, 15),
        effort(239, 210, 10, indoor=True),
        effort(244, 199, -1),
    ]
    pace, hr = preview.references(efforts, [race(233, 120), race(240, 5), race(200, -1)], TODAY)
    assert pace[0].range == (291, 301) and pace[0].stats.observations == 2
    assert pace[1].range == (233, 240) and pace[1].centre > 236.5
    assert hr[0].range == (139, 146) and hr[0].stats.observations == 3
    assert hr[1].range == (167, 170) and hr[1].stats.observations == 2
    assert "few workouts" in hr[1].note


@pytest.mark.parametrize(
    ("signal", "low", "high", "values"),
    [
        ("pace", (290, 300), (235, 245), (295, 240)),
        ("hr", (138, 148), (165, 172), (143, 169)),
    ],
)
def test_sensitivity_is_based_on_all_endpoint_combinations(signal, low, high, values):
    def bracket(value):
        return preview.Reference("fixture", value, sum(value) / 2, None, [], "")

    hist = {float(values[0]): 60.0, float(values[1]): 40.0}
    view = preview.distribution(hist, bracket(low), bracket(high), signal)
    assert view is not None and sum(view.seconds) == 100
    assert view.sensitivity == ((0, 0.6), (0, 1), (0, 0.4))
    assert preview.distribution({}, bracket(low), bracket(high), signal) is None
    assert preview.distribution(hist, bracket(low), bracket(low), signal) is None
