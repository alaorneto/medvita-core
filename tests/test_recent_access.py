"""Recent accesses in the core's global search (#392): recording, resolution, clearing and isolation.

Opening any of the six concept detail screens on GET records ``(concept, ref)`` in the core's
recent-access table (never copying title, detail or URL). Reopening the palette or the search page
without a term resolves each concept in batch through the owner app's service API, reapplying its
authorization every time: losing access, anonymizing or deleting a patient, or disabling the suite
drops the item silently.
"""

from __future__ import annotations

import re

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import ChargeItemInput, FinanceService
from applications.med_patients.service_api import PatientService
from applications.med_records.service_api import RecordsService
from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api.search import SearchService

from .journey import monday_at, new_patient, set_up


class Ready:
    """The clinic fixture plus the identifiers prepared for the test, forwarding everything else."""

    def __init__(self, clinic, records):
        self._clinic = clinic
        self.records = records

    def __getattr__(self, name):
        return getattr(self._clinic, name)


@pytest.fixture
def ready(clinic):
    a = set_up(clinic, clinic.a, pages=True)
    set_up(clinic, clinic.b, pages=True)
    patient = new_patient(clinic, clinic.a, full_name="Joana Recente", cpf="52998224725")
    with clinic.as_user(clinic.a.reception) as actor:
        appointment = SchedulingService().book(
            actor=actor,
            schedule_id=a.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=a.kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="recent-book",
        )
        charge = (
            FinanceService()
            .create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(code="C1"),),
                idempotency_key="recent-charge",
            )
            .charge
        )
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
    with clinic.as_user(clinic.a.finance) as actor:
        supplier = FinanceService().add_supplier(
            actor=actor, name="Fornecedor Recente", idempotency_key="recent-supplier"
        )
    return Ready(
        clinic,
        {
            "patient": patient,
            "appointment": appointment,
            "charge": charge,
            "chart": chart,
            "supplier": supplier,
            "schedule": a.schedule,
        },
    )


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, org=None, **kwargs):
    return reverse(name, kwargs={"organization_id": (org or ready.org_a).pk, **kwargs})


def palette_recent_html(client, ready, org=None):
    response = client.post(url(ready, "web:search-palette-recent", org=org))
    assert response.status_code == 200
    return response.content.decode()


def page_recent_html(client, ready, org=None):
    response = client.get(url(ready, "web:search-recent", org=org))
    assert response.status_code == 200
    return response.content.decode()


def test_reception_sees_opened_patient_and_appointment_newest_first(ready):
    patient = ready.records["patient"]
    appointment = ready.records["appointment"]
    schedule = ready.records["schedule"]
    charge = ready.records["charge"]
    client = client_for(ready.a.reception)

    assert client.get(url(ready, "med_patients:detail", patient_id=patient.sysid)).status_code == 200
    assert client.get(url(ready, "med_scheduling:schedule", schedule_id=schedule.sysid)).status_code == 200
    assert client.get(url(ready, "med_finance:charge", charge_id=charge.sysid)).status_code == 200
    assert client.get(url(ready, "med_scheduling:appointment", appointment_id=appointment.sysid)).status_code == 200

    html = palette_recent_html(client, ready)
    appt_url = url(ready, "med_scheduling:appointment", appointment_id=appointment.sysid)
    charge_url = url(ready, "med_finance:charge", charge_id=charge.sysid)
    schedule_url = url(ready, "med_scheduling:schedule", schedule_id=schedule.sysid)
    patient_url = url(ready, "med_patients:detail", patient_id=patient.sysid)

    assert all(path in html for path in (appt_url, charge_url, schedule_url, patient_url))
    assert html.index(appt_url) < html.index(charge_url) < html.index(schedule_url) < html.index(patient_url)
    assert "Consultas" in html and appointment.code in html
    assert "Pacientes" in html and "Joana Recente" in html
    assert "Agendas" in html and "Agenda da Dra. Ana" in html
    assert "Contas" in html and charge.code in html

    # The search page's recent list works without JavaScript too.
    page_html = page_recent_html(client, ready)
    assert appt_url in page_html and patient_url in page_html


def test_doctor_sees_chart_in_recents_and_reception_never_does(ready):
    patient = ready.records["patient"]
    chart = ready.records["chart"]
    chart_url = url(ready, "med_records:patient_section", patient_id=patient.sysid)

    doctor_client = client_for(ready.a.doctor)
    assert doctor_client.get(chart_url).status_code == 200

    # Opening the chart wrote the access trail once; resolving recents must not write another entry.
    from applications.med_records.tests.helpers import grant_admin_reading

    grant_admin_reading(ready, ready.a)
    with ready.as_user(ready.a.admin) as admin:
        before_trail = len(RecordsService().access_log(actor=admin, chart_id=chart.sysid).items)

    doctor_html = palette_recent_html(doctor_client, ready)
    assert chart_url in doctor_html
    assert "Prontuários" in doctor_html and "Joana Recente" in doctor_html

    with ready.as_user(ready.a.admin) as admin:
        after_trail = len(RecordsService().access_log(actor=admin, chart_id=chart.sysid).items)
    assert after_trail == before_trail

    # Reception opens the patient, tries the chart (404), and never sees a chart item in recents.
    reception_client = client_for(ready.a.reception)
    assert reception_client.get(url(ready, "med_patients:detail", patient_id=patient.sysid)).status_code == 200
    assert reception_client.get(chart_url).status_code == 404
    reception_html = palette_recent_html(reception_client, ready)
    assert chart_url not in reception_html
    assert "Prontuários" not in reception_html


def test_finance_sees_opened_supplier_in_recents(ready):
    supplier = ready.records["supplier"]
    supplier_url = url(ready, "med_finance:supplier", supplier_id=supplier.sysid)
    finance_client = client_for(ready.a.finance)
    assert finance_client.get(supplier_url).status_code == 200
    html = palette_recent_html(finance_client, ready)
    assert supplier_url in html and "Fornecedores" in html and "Fornecedor Recente" in html


def test_remove_clear_undo_and_reopen_recents(ready):
    patient = ready.records["patient"]
    appointment = ready.records["appointment"]
    patient_url = url(ready, "med_patients:detail", patient_id=patient.sysid)
    appt_url = url(ready, "med_scheduling:appointment", appointment_id=appointment.sysid)
    client = client_for(ready.a.reception)

    assert client.get(patient_url).status_code == 200
    assert client.get(appt_url).status_code == 200

    # Remove only the patient; appointment stays.
    removed = client.post(
        url(ready, "web:search-recent-remove"),
        {"concept": "med_patients.patient", "ref": str(patient.sysid)},
        headers={"X-Requested-With": "fetch"},
    )
    assert removed.status_code == 200
    html = removed.content.decode()
    assert patient_url not in html and appt_url in html and "Desfazer" in html

    # Undo restores the removed item.
    undone = client.post(
        url(ready, "web:search-recent-undo"),
        {"scope": "item", "concept": "med_patients.patient", "ref": str(patient.sysid)},
        headers={"X-Requested-With": "fetch"},
    )
    assert undone.status_code == 200
    assert patient_url in undone.content.decode()

    # Clear all empties the list and offers Undo with a batch timestamp.
    cleared = client.post(url(ready, "web:search-recent-clear"), headers={"X-Requested-With": "fetch"})
    assert cleared.status_code == 200
    cleared_html = cleared.content.decode()
    assert patient_url not in cleared_html and appt_url not in cleared_html
    batch_match = re.search(r'name="batch"\s+value="([^"]+)"', cleared_html)
    assert batch_match is not None

    # Undo restores the whole batch.
    restored = client.post(
        url(ready, "web:search-recent-undo"),
        {"scope": "all", "batch": batch_match.group(1)},
        headers={"X-Requested-With": "fetch"},
    )
    assert restored.status_code == 200
    restored_html = restored.content.decode()
    assert patient_url in restored_html and appt_url in restored_html

    # Clearing again and reopening brings back only the reopened object.
    assert client.post(url(ready, "web:search-recent-clear"), headers={"X-Requested-With": "fetch"}).status_code == 200
    assert client.get(patient_url).status_code == 200
    after_reopen = palette_recent_html(client, ready)
    assert patient_url in after_reopen and appt_url not in after_reopen


def test_clearing_recents_never_alters_the_chart_access_trail(ready):
    patient = ready.records["patient"]
    chart = ready.records["chart"]
    doctor_client = client_for(ready.a.doctor)
    assert doctor_client.get(url(ready, "med_records:patient_section", patient_id=patient.sysid)).status_code == 200

    from applications.med_records.tests.helpers import grant_admin_reading

    grant_admin_reading(ready, ready.a)
    with ready.as_user(ready.a.admin) as admin:
        before = RecordsService().access_log(actor=admin, chart_id=chart.sysid).items

    assert doctor_client.post(url(ready, "web:search-recent-clear")).status_code == 302

    with ready.as_user(ready.a.admin) as admin:
        after = RecordsService().access_log(actor=admin, chart_id=chart.sysid).items
    assert len(after) == len(before) and len(after) >= 1


def test_losing_schedule_access_drops_its_appointments_silently(ready):
    appointment = ready.records["appointment"]
    schedule = ready.records["schedule"]
    appt_url = url(ready, "med_scheduling:appointment", appointment_id=appointment.sysid)
    finance_client = client_for(ready.a.finance)

    assert finance_client.get(appt_url).status_code == 200
    assert appt_url in palette_recent_html(finance_client, ready)

    with ready.as_user(ready.a.admin) as admin:
        current = SchedulingService().schedule(actor=admin, schedule_id=schedule.sysid)
        SchedulingService().set_schedule_access(
            actor=admin,
            schedule_id=schedule.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            reader_group_ids=(),
            expected_revision=current.revision,
        )

    assert appt_url not in palette_recent_html(finance_client, ready)


def test_anonymized_and_deleted_patients_drop_out_of_everyones_recents(ready):
    other = new_patient(ready, ready.a, full_name="Teodora Anonimizada")
    other_url = url(ready, "med_patients:detail", patient_id=other.sysid)
    client = client_for(ready.a.reception)
    assert client.get(other_url).status_code == 200
    assert other_url in palette_recent_html(client, ready)

    with ready.as_user(ready.a.admin) as admin:
        PatientService().anonymize(actor=admin, patient_id=other.sysid, expected_revision=other.revision)
    assert other_url not in palette_recent_html(client, ready)

    ephemeral = new_patient(ready, ready.a, full_name="Carlos Removido")
    ephemeral_url = url(ready, "med_patients:detail", patient_id=ephemeral.sysid)
    assert client.get(ephemeral_url).status_code == 200
    assert ephemeral_url in palette_recent_html(client, ready)

    with ready.as_user(ready.a.reception) as actor:
        PatientService().delete(actor=actor, patient_id=ephemeral.sysid, expected_revision=ephemeral.revision)
    assert ephemeral_url not in palette_recent_html(client, ready)


def test_recents_are_private_per_user_and_organization_and_hide_when_suite_disabled(ready):
    patient = ready.records["patient"]
    patient_url = url(ready, "med_patients:detail", patient_id=patient.sysid)

    reception_client = client_for(ready.a.reception)
    assert reception_client.get(patient_url).status_code == 200

    # Another member in the same clinic (even the organization admin) never sees reception's recents.
    for other_user in (ready.a.doctor, ready.a.finance, ready.a.admin):
        assert patient_url not in palette_recent_html(client_for(other_user), ready)

    # Organization B never sees Organization A's recents.
    for role in ("reception", "doctor", "finance", "admin"):
        assert patient_url not in palette_recent_html(client_for(getattr(ready.b, role)), ready, org=ready.org_b)

    # Disabling the suite drops its items without error.
    with ready.app_disabled("med_patients"):
        assert patient_url not in palette_recent_html(reception_client, ready)
    assert patient_url in palette_recent_html(reception_client, ready)


def test_listing_searching_head_and_api_never_record_recent_access(ready):
    patient = ready.records["patient"]
    patient_url = url(ready, "med_patients:detail", patient_id=patient.sysid)
    client = client_for(ready.a.reception)

    # Listing patients, searching in the global search, HEAD on detail, and REST API read do not record.
    assert client.get(url(ready, "med_patients:list")).status_code == 200
    assert client.post(url(ready, "web:search"), {"q": "Joana"}).status_code == 200
    assert client.head(patient_url).status_code == 200
    api_url = reverse(
        "med_patients_api:patient", kwargs={"organization_id": ready.org_a.pk, "patient_id": patient.sysid}
    )
    assert client.get(api_url).status_code == 200

    assert patient_url not in palette_recent_html(client, ready)

    with ready.as_user(ready.a.reception) as actor:
        results = SearchService().search(actor=actor, query="Joana")
    assert any(group.key == "med_patients.patients" for group in results.groups)
    assert patient_url not in palette_recent_html(client, ready)


def test_med_example_addon_records_and_resolves_its_own_concept(ready):
    from applications.med_example.service_api import ExampleService
    from skeleton.testing.applications import activate_app, open_app

    open_app("med_example")
    activate_app("med_example", ready.org_a.pk)
    with ready.as_user(ready.a.admin) as admin:
        board_id = ExampleService().setup(
            actor=admin, writer_group_ids=(ready.a.groups["reception"],), idempotency_key="recent-example"
        )
    board_url = url(ready, "med_example:board", board_id=board_id)
    client = client_for(ready.a.reception)
    assert client.get(board_url).status_code == 200
    html = palette_recent_html(client, ready)
    assert board_url in html and "Quadros de exemplo" in html
    with ready.app_disabled("med_example"):
        assert board_url not in palette_recent_html(client, ready)
