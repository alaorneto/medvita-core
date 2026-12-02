"""A refused form comes back with what was typed and the error on its field (#158)."""

import re
from types import SimpleNamespace

import pytest

from skeleton.service_api import InvalidInput

from ..extension import isolated_registries
from ..forms import ImportMappingForm, SetupForm, apply_service_errors
from ..service_api import PatientService
from .helpers import new_patient, setup_registry
from .test_views import client_for, url

CPF = "52998224725"
FORM = {"full_name": "Ana Recusa", "sex": "female", "contact_preference": "phone"}
LINK = re.compile(r'<a href="#([^"]*)">')


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    with isolated_registries():
        yield clinic


def links_lead_somewhere(html):
    """Every link of the error summary names an id of the page."""
    for target in LINK.findall(html.split("data-error-summary", 1)[1].split("</div>", 1)[0]):
        assert target and f'id="{target}"' in html, target


def test_a_cpf_already_used_is_told_on_the_cpf(ready):
    first = new_patient(ready, full_name="Ana Primeira", cpf=CPF)
    response = client_for(ready.a.reception).post(url(ready, "create"), {**FORM, "cpf": CPF, "confirm_duplicates": "1"})
    assert response.status_code == 400
    html = response.content.decode()
    told = f"Mesmo CPF de {first.code}. Abra esse cadastro ou corrija o CPF."  # #220: whose CPF it is, before saving.
    assert re.search(r'id="id_cpf_error"[^>]*>\s*<li>' + re.escape(told), html)
    assert 'value="Ana Recusa"' in html
    assert html.count(told) == 2  # the summary and the field, nothing else
    assert "novalidate" not in html
    links_lead_somewhere(html)


def test_a_term_without_a_file_is_told_on_the_row(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        consent = PatientService().grant_consent(
            actor=actor,
            patient_id=patient.sysid,
            purpose="med_patients.contact",
            collected_via="paper",
            term_version="v1",
            idempotency_key="c1",
        )
    response = client_for(ready.a.reception).post(url(ready, "consent-term", patient.sysid, consent.sysid), {})
    assert response.status_code == 400
    html = response.content.decode()
    assert "Escolha o arquivo do termo." in html
    assert f'href="#term-{consent.sysid}-term"' in html
    links_lead_somewhere(html)


def test_the_keys_of_the_service_go_to_the_fields_of_the_form():
    form = SetupForm({"name": "Pacientes"})
    assert form.is_valid()
    apply_service_errors(form, InvalidInput({"writer_group_ids": ["Grupo inexistente."]}))
    assert form.errors == {"writer_groups": ["Grupo inexistente."]}


def test_the_mapping_tells_each_mistake_on_its_column():
    form = ImportMappingForm(
        {"column_0": "cpf", "column_1": "cpf"},
        columns=["Documento", "CPF"],
        fields=[("full_name", "Nome completo"), ("cpf", "CPF")],
    )
    assert not form.is_valid()
    assert form.errors["column_0"] == ["Escolha a coluna do nome completo."]
    assert form.errors["column_1"] == ["Este campo já recebe outra coluna. Escolha um campo só para cada coluna."]
    assert SimpleNamespace(
        ok=ImportMappingForm({"column_0": "full_name"}, columns=["Nome"], fields=[("full_name", "N")]).is_valid()
    ).ok
