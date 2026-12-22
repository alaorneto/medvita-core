"""An add-on records the reads of its own clinical content in the chart's read trail (#183).

The calls come from this package, so the records app sees ``med_example`` as the calling app,
the same way it would see an add-on such as a nutrition app calling from its service.
"""

import uuid

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_records.service_api import RecordsService
from applications.med_records.tests.helpers import grant_admin_reading
from skeleton.service_api import Forbidden, InvalidInput, NotFound, Unavailable
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.service_api import (
    acting_as,
    assert_denied_as_not_found,
    assert_rejects_other_actor,
    assert_tenant_isolated,
    assert_unavailable_when_disabled,
)
from tests.journey import new_patient, set_up

from ..service_api import NOTE_TABLE, ExampleService

VIA = "slot:med_patients.summary_panels"


@pytest.fixture
def ready(clinic):
    set_up(clinic, clinic.a)
    set_up(clinic, clinic.b)
    open_app("med_example")
    for side in (clinic.a, clinic.b):
        activate_app("med_example", side.pk)
        with clinic.as_user(side.admin, side.organization) as admin:
            ExampleService().setup(
                actor=admin,
                writer_group_ids=(side.groups["reception"], side.groups["professionals"]),
                idempotency_key="board",
            )
    patient = new_patient(clinic, clinic.a, full_name="Paciente da Trilha")
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
    with clinic.as_user(clinic.a.reception) as actor:
        note = ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Plano alimentar")
    grant_admin_reading(clinic)  # #218: the administrator reads the archive, and its trail, only once granted.
    return clinic, chart, note


def trail(clinic, chart):
    with clinic.as_user(clinic.a.admin) as admin:
        return list(RecordsService().access_log(actor=admin, chart_id=chart.sysid).items)


def external(clinic, chart):
    return [entry for entry in trail(clinic, chart) if entry.target_app]


def record(actor, chart, note, **values):
    arguments = {"target_app": "med_example", "target_table": NOTE_TABLE, "target_id": note.sysid, **values}
    return RecordsService().record_read(actor=actor, chart_id=chart.sysid, **arguments)


def test_a_read_of_the_addon_lands_in_the_chart_trail_once_per_window(ready):
    clinic, chart, note = ready
    for _ in range(2):
        with clinic.as_user(clinic.a.doctor) as doctor:
            read = ExampleService().read_note(actor=doctor, note_id=note.sysid, chart_id=chart.sysid, via=VIA)
    assert read.text == "Plano alimentar"
    (entry,) = external(clinic, chart)
    assert (entry.actor_id, entry.action, entry.target_app, entry.target_table, entry.target_id, entry.via) == (
        clinic.a.doctor.pk,
        "read",
        "med_example",
        NOTE_TABLE,
        note.sysid,
        VIA,
    )
    assert entry.origin == "other" and entry.at.tzinfo is not None
    assert (entry.target_app_name, entry.target_table_label) == ("Exemplo de extensão", "example note")
    # Another origin (a web session) or another action of the same person is a line of its own.
    with acting_as(clinic.a.doctor, clinic.org_a, source="http") as doctor:
        ExampleService().read_note(actor=doctor, note_id=note.sysid, chart_id=chart.sysid)
        record(doctor, chart, note)
    with clinic.as_user(clinic.a.doctor) as doctor:
        record(doctor, chart, note, action="print")
        record(doctor, chart, note, action="export")
    lines = sorted((entry.origin, entry.action) for entry in external(clinic, chart))
    assert lines == [("other", "export"), ("other", "print"), ("other", "read"), ("web", "read")]


def test_the_trail_page_names_the_app_and_the_table(ready):
    clinic, chart, note = ready
    with clinic.as_user(clinic.a.doctor) as doctor:
        ExampleService().read_note(actor=doctor, note_id=note.sysid, chart_id=chart.sysid)
    client = Client()
    client.force_login(clinic.a.admin)
    html = client.get(reverse("med_records:access_log", args=(clinic.org_a.pk, chart.sysid))).content.decode()
    assert "example note · Exemplo de extensão" in html
    assert "Plano alimentar" not in html and str(note.sysid) not in html


def test_who_does_not_read_the_chart_gets_not_found_and_nothing_is_recorded(ready):
    clinic, chart, note = ready
    # The reception reads the board of notes but not the clinical archive.
    with clinic.as_user(clinic.a.reception) as actor:
        with pytest.raises(NotFound):
            ExampleService().read_note(actor=actor, note_id=note.sysid, chart_id=chart.sysid)
    assert_denied_as_not_found(
        clinic.caller(lambda actor: record(actor, chart, note), clinic.a.reception),
        missing=clinic.caller(
            lambda actor: RecordsService().record_read(
                actor=actor,
                chart_id=uuid.uuid4(),
                target_app="med_example",
                target_table=NOTE_TABLE,
                target_id=note.sysid,
            ),
            clinic.a.reception,
        ),
    )
    assert external(clinic, chart) == []


def test_the_chart_of_another_organization_is_not_found(ready):
    clinic, chart, note = ready
    assert_tenant_isolated(
        clinic.caller(lambda actor: record(actor, chart, note), clinic.b.doctor, clinic.org_b), foreign=(chart.sysid,)
    )
    with pytest.raises(NotFound), clinic.as_user(clinic.b.doctor, clinic.org_b) as doctor:
        record(doctor, chart, note)
    assert external(clinic, chart) == []


@pytest.mark.parametrize(
    ("values", "error", "field"),
    [
        ({"target_app": "med_patients", "target_table": "med_patients.patient"}, Forbidden, None),
        ({"target_app": "med_records", "target_table": "med_records.encounter"}, Forbidden, None),
        ({"target_app": "", "target_table": NOTE_TABLE}, Forbidden, None),
        ({"target_table": "med_records.encounter"}, InvalidInput, "target_table"),
        ({"target_table": "med_example.nothing"}, InvalidInput, "target_table"),
        ({"target_table": "med_example"}, InvalidInput, "target_table"),
        ({"action": "delete"}, InvalidInput, "action"),
        ({"action": "view_chart"}, InvalidInput, "action"),
        ({"target_id": "not-a-uuid"}, InvalidInput, "target_id"),
        ({"via": "Maria da Silva"}, InvalidInput, "via"),
        ({"via": "slot:12345678900"}, InvalidInput, "via"),
        ({"via": "maria@example.test"}, InvalidInput, "via"),
        ({"via": "slot:" + "a" * 80}, InvalidInput, "via"),
    ],
)
def test_refused_arguments_record_nothing(ready, values, error, field):
    clinic, chart, note = ready
    with clinic.as_user(clinic.a.doctor) as doctor, pytest.raises(error) as raised:
        record(doctor, chart, note, **values)
    if error is Forbidden:
        assert raised.value.code == "foreign_app"
    else:
        assert field in raised.value.errors
    assert external(clinic, chart) == []


def test_disabled_apps_and_another_actor(ready):
    clinic, chart, note = ready
    assert_unavailable_when_disabled(
        clinic.caller(lambda actor: record(actor, chart, note), clinic.a.doctor),
        disabled=lambda: clinic.app_disabled("med_records"),
    )
    with clinic.app_disabled("med_example"), clinic.as_user(clinic.a.doctor) as doctor:
        with pytest.raises(Unavailable):
            record(doctor, chart, note)
    assert_rejects_other_actor(clinic.caller(lambda _actor: record(clinic.a.admin, chart, note), clinic.a.doctor))
