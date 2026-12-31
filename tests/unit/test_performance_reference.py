from decimal import Decimal, localcontext

import pytest

from metron.performance.reference import LADDER, Mark, compare, equivalent


@pytest.mark.parametrize("anchor,seconds", [(Decimal("42195"), 10800), (Decimal("5000"), 1170)])
def test_reference_against_independent_decimal_calculation(anchor, seconds):
    with localcontext() as context:
        context.prec = 40
        expected = [
            float(
                Decimal(seconds) * ((Decimal(str(distance)) / anchor).ln() * Decimal("1.06")).exp()
            )
            for distance in LADDER
        ]
    assert [
        equivalent(Mark(float(anchor), seconds), distance).time_s for distance in LADDER
    ] == pytest.approx(expected, rel=1e-13)


def test_target_deficits_and_adjacent_gaps_preserve_sign_and_missingness():
    rows = compare(
        None,
        Mark(42195, 10800),
        {3000: Mark(3000, 720), 5000: Mark(5000, 1100), 21097.5: Mark(21097.5, 5100)},
    )
    short, first, second, missing, half, _ = rows
    assert short.distance_m == 1500 and short.actual_s is None
    assert first.deficit > 0
    assert second.deficit == pytest.approx(-5.208773320236, abs=1e-8)
    assert second.actual_gap == -20
    assert second.gap_difference == pytest.approx(-20 - second.target_gap)
    assert missing.actual_gap is None and missing.deficit is None and missing.actual_s is None
    assert half.actual_gap is None and half.deficit < 0
    assert all(row.reference_s is None for row in rows)
    target_only = compare(None, Mark(5000, 1100), {})
    assert target_only[2].target_s == 1100 and target_only[3].target_s is None
    assert target_only[3].target_gap is None
