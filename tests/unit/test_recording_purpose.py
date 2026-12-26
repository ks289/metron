from datetime import UTC, date, datetime

import pytest

from metron.domain.recording_purpose import name, propose


@pytest.mark.parametrize(
    ("title", "work", "recovery", "override", "suggestion", "reason"),
    [
        ("Easy loop", 0, 0, None, "Easy", "garmin_title"),
        ("Tempo intervals", 3, 3, None, None, "ambiguous_title"),
        ("Lunch Run", 2, 2, None, "Intervals", "fit_work_and_recovery"),
        ("6 × 800 m", 0, 0, None, "Intervals", "title_repeat_notation"),
        ("Tempo 3x10min", 0, 0, None, "Tempo", "garmin_title"),
        ("2x Treadmill", 0, 0, None, None, "insufficient_evidence"),
        ("Long Run", 2, 2, "Recovery", "Long run", "garmin_title"),
        ("London Run", 2, 1, None, None, "insufficient_evidence"),
        (None, 0, 0, None, None, "insufficient_evidence"),
    ],
)
def test_suggestion(title, work, recovery, override, suggestion, reason):
    purpose = propose(title, work, recovery, override)
    assert (purpose.suggested, purpose.override, purpose.reason) == (suggestion, override, reason)


@pytest.mark.parametrize(
    ("metres", "local_day", "override", "expected"),
    [
        (11000, date(2026, 12, 1), "Tempo", "11km - Tempo - 01/12/2026"),
        (5250, date(2026, 12, 2), None, "5.25km - Easy - 02/12/2026"),
        (None, None, None, "Distance unavailable - Easy - 01/12/2026 UTC"),
    ],
)
def test_name(metres, local_day, override, expected):
    assert (
        name(
            metres,
            propose("Easy run", 0, 0, override),
            local_day,
            datetime(2026, 12, 1, tzinfo=UTC),
        )
        == expected
    )


def test_name_without_purpose():
    assert (
        name(11000, propose(None, 0, 0, None), date(2026, 12, 1), datetime(2026, 12, 1, tzinfo=UTC))
        == "11km - Unspecified - 01/12/2026"
    )
