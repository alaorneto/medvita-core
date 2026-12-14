"""The appointments the encounters of the chart came from, read in one call (#310)."""

from datetime import date, timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from applications.med_scheduling.service_api import AvailabilityRuleInput, SchedulingService

from .helpers import monday_at, new_patient, open_chart, prepare, register_doctor, start


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def book_many(ready, patient, professional, count):
    """``count`` appointments of the patient on a Monday from 08:00, every 30 minutes."""
    scheduling = SchedulingService()
    with ready.as_user(ready.a.admin) as admin:
        kind = scheduling.add_appointment_type(
            actor=admin, code="consulta", name="Consulta", duration_minutes=30, idempotency_key="kind"
        )
        schedule = scheduling.create_schedule(
            actor=admin,
            name="Agenda",
            professional_id=professional.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            writer_user_ids=(ready.a.doctor.pk,),
            idempotency_key="schedule",
        )
    with ready.as_user(ready.a.reception) as actor:
        scheduling.set_availability(
            actor=actor,
            schedule_id=schedule.sysid,
            rules=(AvailabilityRuleInput(0, 8 * 60, 20 * 60, date(2026, 1, 1)),),
            expected_revision=schedule.revision,
        )
        return [
            scheduling.book(
                actor=actor,
                schedule_id=schedule.sysid,
                patient_id=patient.sysid,
                appointment_type_id=kind.sysid,
                starts_at=monday_at(8) + timedelta(minutes=30 * number),
                idempotency_key=f"book-{number}",
            )
            for number in range(count)
        ]


def attend(ready, chart, appointments):
    for appointment in appointments:
        start(ready, chart, key=f"from-{appointment.sysid}", appointment_id=appointment.sysid)


def statements(ready, patient):
    """The SQL statements of a warm opening of the chart's tab (the first opening warms the caches and the trail).

    The fewer of two measured openings: a per-process cache of the core with a 60 s life (instance
    identity, file location) may expire inside one of them on a slow runner, never inside both.
    """
    client = Client()
    client.force_login(ready.a.doctor)
    path = reverse("med_records:patient_section", args=(ready.org_a.pk, patient.sysid))
    assert client.get(path).status_code == 200
    counts = []
    for _ in range(2):
        with CaptureQueriesContext(connection) as captured:
            response = client.get(path)
        assert response.status_code == 200
        counts.append(len(captured.captured_queries))
    return min(counts), response.content.decode()


def test_the_chart_reads_the_appointments_of_its_encounters_at_once(ready):
    patient = new_patient(ready)
    chart = open_chart(ready, patient)
    booked = book_many(ready, patient, register_doctor(ready), 20)
    attend(ready, chart, booked[:2])
    two, html = statements(ready, patient)
    assert html.count("encounter-origin") == 2
    attend(ready, chart, booked[2:])
    twenty, html = statements(ready, patient)
    assert html.count("encounter-origin") == 20
    assert all(item.code in html for item in booked)
    print(f"chart tab: {two} statements with 2 encounters from appointments, {twenty} with 20")
    assert twenty == two
