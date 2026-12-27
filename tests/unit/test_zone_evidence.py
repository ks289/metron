from datetime import UTC, date, datetime, timedelta

import pytest

from metron.domain.intensity import Event, Sample
from metron.domain.zone_evidence import WINDOW_S, observations, plausible_match

DAY = date(2025, 1, 1)
START = datetime(2025, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("day", "metres", "elapsed", "timer", "expected"),
    [
        (DAY, 10200, 3602, 3600, True),
        (DAY, 10000, None, 3600, True),
        (DAY + timedelta(days=1), 10000, 3600, 3600, False),
        (DAY, 10600, 3600, 3600, False),
        (DAY, 10000, 4000, None, False),
    ],
    ids=["same-day", "timer-fallback", "wrong-date", "wrong-distance", "wrong-time"],
)
def test_race_candidate_requires_date_distance_and_time(day, metres, elapsed, timer, expected):
    assert plausible_match(DAY, 10000, 3600, day, metres, elapsed, timer) is expected


@pytest.mark.parametrize(
    ("mode", "has_window"),
    [
        ("complete", True),
        ("hr_dropout", True),
        ("pace_gap", False),
        ("pause", False),
        ("variable_speed", False),
    ],
)
def test_sustained_window_is_observed_only(mode, has_window):
    end = START + timedelta(seconds=WINDOW_S)
    events = [Event(START, "start"), Event(end, "stop")]
    if mode == "pause":
        events[1:1] = [
            Event(START + timedelta(seconds=600), "stop"),
            Event(START + timedelta(seconds=601), "start"),
        ]
    samples = [
        Sample(
            START + timedelta(seconds=i),
            4 if mode == "variable_speed" and i >= 600 else 3,
            None if mode == "hr_dropout" and i >= 900 else 150,
            20 + i / 100,
        )
        for i in range(WINDOW_S + 1)
        if not (mode == "pace_gap" and i == 600)
    ]
    window, reason = observations(samples, events, WINDOW_S)
    if has_window:
        assert reason is None and window is not None
        assert window.pace_s_km == pytest.approx(1000 / 3)
        assert window.altitude_span_m == 12
        assert window.hr_bpm == 150
        assert window.hr_covered_s == (899 if mode == "hr_dropout" else WINDOW_S)
    else:
        assert window is None and reason == "no_steady_covered_window"
