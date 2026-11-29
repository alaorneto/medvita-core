"""MoneyField reads reais the Brazilian way and bounds them as the service does (#154). No database."""

import pytest
from django.core.exceptions import ValidationError

from ...forms import MoneyField, MovementForm

NBSP = " "


@pytest.mark.parametrize(
    ("typed", "centavos"),
    [
        ("1.500", 150000),  # the regression: it was R$ 1,50
        ("1.500,00", 150000),
        ("1500", 150000),
        ("R$ 1.500,00", 150000),
        (f"R${NBSP}1.500,00", 150000),
        ("12.345.678", 1234567800),
        ("1.50", 150),
        ("250,5", 25050),
        ("0,99", 99),
    ],
)
def test_reais_are_read_as_typed(typed, centavos):
    assert MoneyField().clean(typed) == centavos


@pytest.mark.parametrize(("typed"), ["1,505", "1.5.0", "abc", "1.500,001"])
def test_a_format_that_is_not_reais_says_the_format(typed):
    with pytest.raises(ValidationError) as error:
        MoneyField().clean(typed)
    assert error.value.messages == ["Informe um valor em reais, com vírgula nos centavos, como 1.250,00."]


def test_zero_where_the_service_wants_a_positive_amount():
    with pytest.raises(ValidationError) as error:
        MoneyField(min_amount=1).clean("0,00")
    assert error.value.messages == ["Informe um valor maior que zero."]
    assert MoneyField().clean("0,00") == 0


def test_above_the_ceiling():
    with pytest.raises(ValidationError) as error:
        MoneyField().clean("1.000.000.000,01")
    assert error.value.messages == ["Informe até R$ 1.000.000.000,00."]
    assert MoneyField().clean("1.000.000.000,00") == 10**11


def test_no_message_speaks_of_centavos():
    form = MovementForm({"kind": "supply", "amount": "0", "reason": "Troco"})
    assert not form.is_valid()
    assert "centavos" not in " ".join(form.errors["amount"])
