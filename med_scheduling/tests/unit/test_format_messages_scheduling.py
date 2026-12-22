"""The practice, the kinds and the reschedule say the format they take (#159). No database."""

import re

import pytest

from skeleton.service_api import InvalidInput

from ...forms import PracticeForm, RescheduleForm, TypeForm
from ...services import clean_practice


def test_the_phone_of_the_practice_has_one_type_and_is_checked():
    html = str(PracticeForm()["phone"])
    assert html.count("type=") == 1 and 'type="tel"' in html
    with pytest.raises(InvalidInput) as error:
        clean_practice({"name": "Consultório", "phone": "00 1234"}, partial=False)
    assert list(error.value.errors["phone"]) == ["Informe DDD e número, com 10 ou 11 dígitos."]
    assert clean_practice({"name": "Consultório", "phone": "(81) 3333-4444"}, partial=False)["phone"] == "8133334444"


def test_the_tax_id_of_the_practice_says_what_is_wrong():
    with pytest.raises(InvalidInput) as error:
        clean_practice({"name": "Consultório", "tax_id": "1234"}, partial=False)
    assert list(error.value.errors["tax_id"]) == ["Informe o CPF (11 dígitos) ou o CNPJ (14 dígitos)."]
    assert "1234" not in error.value.errors["tax_id"][0]
    assert 'data-mask="tax-id"' in str(PracticeForm()["tax_id"])


def test_a_kind_asks_no_code():
    """#463: the code comes from the name, and without a price list the form says nothing of prices."""
    form = TypeForm({"name": "Retorno", "duration_minutes": 30, "payment_kind": "private"})
    assert form.is_valid() and form.kind_values()["name"] == "Retorno" and form.amount is None
    assert not {"code", "billing_code", "price", "price_item"} & set(form.fields)


def test_the_reschedule_offers_no_past_day():
    assert re.search(r'min="\d{4}-\d{2}-\d{2}"', str(RescheduleForm()["day"]))
