"""The registration read on its edit grid, and every collected datum shown somewhere (#162)."""

import re

import pytest

from ..extension import isolated_registries
from ..service_api import CoverageInput, GuardianInput, PatientService
from .helpers import new_patient, setup_registry
from .test_views import assert_safe, client_for, url


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    with isolated_registries():
        yield clinic


def _sections(html):
    return re.findall(r'<section class="form-section"><h2 class="form-section-title">(.*?)</h2>', html)


def test_the_registration_reads_in_the_sections_and_widths_of_its_form(ready):
    patient = new_patient(ready, cpf="52998224725", phone="81988887777", city="Recife", state="PE")
    html = assert_safe(client_for(ready.a.finance).get(url(ready, "registration", patient.sysid)))
    assert _sections(html) == ["Identificação", "Contato", "Endereço", "Observações"]
    # The label on top of the value, with the width of the edit; empty reads "—".
    assert '<div class="field field-span-4"><dt>CPF</dt><dd>529.982.247-25</dd></div>' in html
    assert '<div class="field field-span-3"><dt>CEP</dt><dd>—</dd></div>' in html
    assert '<div class="field field-span-7"><dt>Cidade</dt><dd>Recife</dd></div>' in html
    assert '<dt>Telefone</dt><dd><a href="tel:81988887777">(81) 98888-7777</a></dd>' in html
    assert "<dt>Outro telefone</dt><dd>—</dd>" in html
    assert "meta-list" not in html.split('class="patient-registration mb-6"', 1)[1].split("</div>", 1)[0]
    # Every screen uses the full width of the grid (DESIGN.md, Layout): the reading card is not capped.
    assert 'class="card max-w-' not in html


def test_the_administrative_note_reads_formatted_and_escaped(ready):
    """#375: the note is Markdown from the core's editor, rendered on the server with its features only."""
    note = "**Prefere** manhã\nconfirmar por telefone\n\n- carteirinha\n\n<b>x</b> [site](https://example.com)"
    patient = new_patient(ready, notes=note)
    html = assert_safe(client_for(ready.a.finance).get(url(ready, "registration", patient.sysid)))
    assert '<div class="markdown"><p><strong>Prefere</strong> manhã<br>' in html
    assert "<li>carteirinha</li>" in html
    assert "<b>x</b>" not in html and "&lt;b&gt;x&lt;/b&gt;" in html
    assert 'href="https://example.com"' not in html  # links are not a feature of the note


def test_the_guardians_coverages_and_consents_show_what_was_collected(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        PatientService().add_guardian(
            actor=actor,
            patient_id=patient.sysid,
            data=GuardianInput(name="José Souza", relationship="father", cpf="52998224725", notes="Liga à tarde."),
        )
        PatientService().add_coverage(
            actor=actor,
            patient_id=patient.sysid,
            data=CoverageInput(
                insurer_name="Saúde Mais", insurer_code="123456", card_number="998877", holder_name="José Souza"
            ),
        )
    reader = client_for(ready.a.finance)
    guardians = assert_safe(reader.get(url(ready, "guardians", patient.sysid)))
    assert '<span translate="no">529.982.247-25</span>' in guardians
    assert "Liga à tarde." in guardians
    coverages = assert_safe(reader.get(url(ready, "coverages", patient.sysid)))
    assert 'Registro ANS <span translate="no">123456</span>' in coverages
    assert "Titular: José Souza" in coverages
