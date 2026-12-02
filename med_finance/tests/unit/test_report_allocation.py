"""The split of a payment by the lines of its charge, in whole centavos (#216), without the database."""

import pytest

from ...service_api import _allocate


@pytest.mark.parametrize(
    ("amount", "weights", "expected"),
    (
        (40000, [25000, 12000, 3000], [25000, 12000, 3000]),
        (10000, [25000, 12000, 3000], [6250, 3000, 750]),
        (100, [1, 1, 1], [34, 33, 33]),
        (1, [5, 5], [1, 0]),
        (999, [7], [999]),
    ),
)
def test_the_shares_add_up_to_the_amount(amount, weights, expected):
    shares = _allocate(amount, weights)
    assert shares == expected and sum(shares) == amount
