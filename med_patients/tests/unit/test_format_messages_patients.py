"""Fields with a format show an example and say what to fix, never repeating what was typed (#159). No database."""

import re

import pytest

from skeleton.service_api import InvalidInput

from ...forms import CoverageForm, ImportUploadForm, PatientForm, StatusForm
from ...services import clean_patient_values

VALID_CPF = "52998224725"


def refused(**values):
    with pytest.raises(InvalidInput) as error:
        clean_patient_values({"full_name": "Ana Formato", **values}, partial=False)
    return {name: texts[0] for name, texts in error.value.errors.items()}


def test_a_short_cpf_says_how_many_digits_are_missing():
    assert refused(cpf="52998224")["cpf"] == "O CPF tem 11 dígitos; faltam 3."
    assert refused(cpf="5299822472")["cpf"] == "O CPF tem 11 dígitos; falta 1."
    assert refused(cpf="529982247250")["cpf"] == "O CPF tem 11 dígitos; sobra 1."
    assert refused(cpf="52998224726")["cpf"] == "Os dígitos verificadores não batem. Confira o número."


def test_the_other_formats_say_what_to_type():
    assert refused(national_health_card="123456789012345")["national_health_card"].startswith("O CNS tem 15 dígitos")
    assert refused(phone="00 1234")["phone"] == "Informe DDD e número, com 10 ou 11 dígitos."
    assert refused(postal_code="5000")["postal_code"] == "O CEP tem 8 dígitos."
    assert refused(email="ana@")["email"] == "Informe um e-mail como nome@exemplo.com.br."
    assert refused(state="XX")["state"] == "Escolha a UF na lista."
    assert refused(mother_name="x" * 201)["mother_name"] == "Use até 200 caracteres."


def test_no_message_repeats_what_was_typed():
    typed = {"cpf": "52998224", "national_health_card": "123456789012345", "phone": "001234"}
    for name, message in refused(**typed).items():
        assert typed.get(name, "@@") not in message and not re.search(r"\d{4,}", message), (name, message)


def test_each_field_with_a_format_shows_an_example_and_help():
    form = PatientForm()
    for name, example in (
        ("cpf", "000.000.000-00"),
        ("national_health_card", "000 0000 0000 0000"),
        ("phone", "(00) 00000-0000"),
        ("postal_code", "00000-000"),
        ("email", "nome@exemplo.com.br"),
    ):
        assert f'placeholder="{example}"' in str(form[name]), name
        assert name == "email" or form[name].help_text, name
    assert form["email"].label == "E-mail"
    assert 'data-mask="cns"' in str(form["national_health_card"])
    assert re.search(r'max="\d{4}-\d{2}-\d{2}"', str(form["birth_date"]))
    assert re.search(r'max="\d{4}-\d{2}-\d{2}"', str(StatusForm()["deceased_on"]))


def test_the_ans_code_takes_its_punctuation_and_the_csv_says_its_limits():
    form = CoverageForm({"insurer_name": "Operadora", "insurer_code": "123.456", "card_number": "1"})
    assert form.is_valid(), form.errors
    assert 'placeholder="000000"' in str(form["insurer_code"]) and 'inputmode="numeric"' in str(form["insurer_code"])
    upload = ImportUploadForm()
    assert upload["file"].label == "Arquivo CSV" and "10 MB" in upload["file"].help_text
    assert 'accept=".csv,text/csv"' in str(upload["file"])
