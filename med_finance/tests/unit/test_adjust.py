"""The arithmetic of "Reajustar vários preços" (#463). No database."""

import pytest

from ...adjust import adjusted


@pytest.mark.parametrize(
    ("amount", "percent", "step", "expected"),
    [
        (25000, 800, 500, 27000),  # 8% of R$ 250,00 is R$ 270,00 exactly.
        (25000, 850, 500, 27000),  # R$ 271,25, to the nearest R$ 5,00.
        (25000, 900, 500, 27500),  # R$ 272,50: a half goes up.
        (12345, 0, 1, 12345),
        (12345, 850, 1, 13394),  # 13394,325 cents.
        (12000, -1000, 100, 10800),
        (100, -9000, 500, 500),  # Never free by the rounding.
        (0, 5000, 500, 0),
    ],
)
def test_a_price_is_raised_in_integer_cents(amount, percent, step, expected):
    assert adjusted(amount, percent, step) == expected


def test_a_step_is_at_least_one_cent():
    with pytest.raises(ValueError, match="step"):
        adjusted(100, 100, 0)
