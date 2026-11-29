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


def test_a_wrong_code_of_a_kind_says_how_to_write_it():
    form = TypeForm({"code": "Retorno 30", "name": "Retorno", "duration_minutes": 30, "color": "blue"})
    assert not form.is_valid()
    assert form.errors["code"] == ["Use só letras minúsculas, números, hífen (-) ou sublinhado (_), sem espaços."]
    assert "slug" not in str(form.errors).lower() and 'placeholder="retorno-30"' in str(form["code"])


def test_the_reschedule_offers_no_past_day():
    assert re.search(r'min="\d{4}-\d{2}-\d{2}"', str(RescheduleForm()["day"]))
