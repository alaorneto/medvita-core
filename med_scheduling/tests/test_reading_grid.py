"""The agenda read on the grid it is edited on, and every collected datum shown somewhere (#162)."""

import re

import pytest

from ..service_api import SchedulingService
from .booking import book, prepare
from .test_views import assert_safe, client_for, url


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def _sections(html):
    return re.findall(r'<section class="form-section"><h2 class="form-section-title">(.*?)</h2>', html)


def test_who_only_reads_the_settings_sees_the_practice_on_the_grid_of_its_form(ready):
    # The finance group reads the practice; only the reception manages it (prepare).
    html = assert_safe(client_for(ready.a.finance).get(url(ready, "settings-practice")))
    assert _sections(html) == ["Identificação", "Contato", "Endereço"]
    assert '<div class="field field-span-6"><dt>Nome do consultório</dt><dd>Consultório Central</dd></div>' in html
    assert '<div class="field field-span-4"><dt>CPF ou CNPJ</dt><dd>—</dd></div>' in html
    writer = assert_safe(client_for(ready.a.reception).get(url(ready, "settings-practice")))
    assert "<legend>Identificação</legend>" in writer and 'class="form-section-title">Identificação' not in writer


def test_the_appointment_reads_in_the_sections_of_the_booking_with_the_priority(ready):
    appointment = book(ready, 9)
    html = assert_safe(client_for(ready.a.reception).get(url(ready, "appointment", appointment.sysid)))
    assert _sections(html) == ["Paciente", "Marcação", "Detalhes da consulta"]
    # A booked appointment says its priority too, not only a walk-in one.
    assert "<dt>Prioridade</dt><dd>Sem prioridade</dd>" in html
    assert '<div class="field field-span-9"><dt>Tipo de atendimento</dt><dd>Consulta</dd></div>' in html


def test_the_waitlist_shows_the_kind_asked_for(ready):
    with ready.as_user(ready.a.reception) as actor:
        SchedulingService().add_to_waitlist(
            actor=actor,
            patient_id=ready.patient.sysid,
            earliest_date=ready.monday,
            appointment_type_id=ready.kind.sysid,
            idempotency_key="wait",
        )
    html = assert_safe(client_for(ready.a.reception).get(url(ready, "waitlist")))
    assert re.search(r'<td data-label="Quer">[^<]*<span class="cell-secondary">Consulta</span>', html)
