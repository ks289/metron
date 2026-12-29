from datetime import date

import pytest

from metron.domain import trends
from metron.domain.training_summary import DAY

END = date(2024, 3, 2)


@pytest.mark.parametrize("width", [7, 28, 90])
def test_trailing_windows_include_leap_day_and_both_endpoints(width):
    span = trends.trailing(END, width)
    ledger = {END - i * DAY: trends.Daily(i + 1, True) for i in range(91)}
    point = trends.aggregate(ledger, span, END)
    assert point.value == width * (width + 1) / 2
    assert point.days == point.complete_days == width
    assert point.first <= date(2024, 2, 29) <= point.through


@pytest.mark.parametrize(
    ("change", "expected"),
    [("none", 1 / 6**0.5), ("unknown", None), ("mixed", None), ("flat", None)],
)
def test_variability_uses_confirmed_zero_only_and_rejects_mixed_profiles(change, expected):
    ledger = {END - i * DAY: trends.Daily(0, True) for i in range(7)}
    ledger[END] = trends.Daily(70, True, profiles=(1,))
    if change == "unknown":
        ledger[END - DAY] = trends.Daily(None, False)
    if change == "mixed":
        ledger[END - DAY] = trends.Daily(10, True, profiles=(2,))
    if change == "flat":
        ledger[END] = trends.Daily(0, True)
    point = trends.aggregate(ledger, trends.trailing(END, 7), END)
    week = trends.variability(ledger, point)
    assert (
        week.monotony == pytest.approx(expected) if expected is not None else week.monotony is None
    )
    assert (
        week.strain == pytest.approx(70 * expected) if expected is not None else week.strain is None
    )


def test_confirmed_rest_does_not_make_unknown_recording_load_zero():
    span = trends.trailing(END, 2)
    ledger = {END - DAY: trends.Daily(0, True, rest=True), END: trends.Daily(None, False)}
    assert trends.aggregate(ledger, span, END).value is None
    ledger[END] = trends.Daily(0, True, rest=True)
    assert trends.aggregate(ledger, span, END).value == 0
