"""The lab result rules (#188): age in months, the mark against a range and an unknown age (no database)."""

from datetime import date
from decimal import Decimal

import pytest

from ...labs import MAX_AGE_MONTHS, RangeCandidate, age_in_months, choose_range, result_flag


@pytest.mark.parametrize(
    ("born", "on", "months"),
    [
        (date(1996, 6, 15), date(2026, 6, 15), 360),  # the birthday completes the month
        (date(1996, 6, 15), date(2026, 6, 14), 359),
        (date(2026, 1, 31), date(2026, 2, 28), 0),  # a short month does not complete it
        (date(2026, 1, 31), date(2026, 3, 1), 1),
        (date(2026, 5, 1), date(2026, 5, 1), 0),
        (date(1800, 1, 1), date(2026, 1, 1), MAX_AGE_MONTHS),  # capped
    ],
)
def test_age_in_months(born, on, months):
    assert age_in_months(born, on) == months


def test_a_collection_before_birth_is_refused():
    with pytest.raises(ValueError):
        age_in_months(date(2026, 5, 2), date(2026, 5, 1))


@pytest.mark.parametrize(
    ("value", "low", "high", "flag"),
    [
        ("10", "15", "150", "low"),
        ("15", "15", "150", "normal"),  # limits are inclusive
        ("150", "15", "150", "normal"),
        ("150.0001", "15", "150", "high"),
        ("92", None, "91", "high"),  # only an upper limit
        ("1", None, "91", "normal"),
        ("0.5", "0.4", None, "normal"),  # only a lower limit
        ("0.3", "0.4", None, "low"),
        (None, "15", "150", "unknown"),  # a qualitative result
        ("10", None, None, "unknown"),  # no range
    ],
)
def test_the_flag_compares_with_the_range(value, low, high, flag):
    def number(text):
        return None if text is None else Decimal(text)

    assert result_flag(number(value), number(low), number(high)) == flag


def test_an_unknown_age_gets_only_ranges_without_age():
    adult = RangeCandidate("adult", "female", 216, None, "any")
    anyone = RangeCandidate("anyone", "any", None, None, "any")
    pregnant = RangeCandidate("pregnant", "female", None, None, "t2")
    assert choose_range((adult,), sex="female", age_months=None, pregnancy="none") is None
    assert choose_range((adult, anyone), sex="female", age_months=None, pregnancy="none").key == "anyone"
    assert choose_range((adult, anyone, pregnant), sex="female", age_months=None, pregnancy="t2").key == "pregnant"
