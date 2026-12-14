"""The four apps show their hours on the clinic's clock, the practice's (#217), with the instance in UTC.

An appointment at 09:00 in São Paulo is 12:00 UTC: the patient's timeline and the "Resumo" tab
(pages of the patients app, with the items and the panel of the scheduling app) say 09:00. B's
practice is in Manaus (UTC−4), and its pages never take A's zone.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_patients.tests.deferred import loaded
from applications.med_scheduling.service_api import SchedulingService

from .journey import monday_at, new_patient, set_up


@pytest.fixture
def ready(clinic):
    for side in (clinic.a, clinic.b):
        set_up(clinic, side)
    with clinic.as_user(clinic.b.admin, clinic.org_b) as admin:
        practice = SchedulingService().practice(actor=admin)
        SchedulingService().update_practice(
            actor=admin, changes=(("timezone", "America/Manaus"),), expected_revision=practice.revision
        )
    return clinic


def booked(clinic, side):
    (schedule,) = [row for row in _schedules(clinic, side) if row.name == "Agenda da Dra. Ana"]
    with clinic.as_user(side.admin, side.organization) as admin:
        (kind,) = SchedulingService().appointment_types(actor=admin)
    patient = new_patient(clinic, side, full_name="Paciente do Relógio")
    with clinic.as_user(side.reception, side.organization) as actor:
        appointment = SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="clock",
        )
    return patient, appointment


def _schedules(clinic, side):
    with clinic.as_user(side.admin, side.organization) as admin:
        return SchedulingService().schedules(actor=admin)


def page(side, name, *args):
    client = Client()
    client.force_login(side.reception)
    response = client.get(reverse(name, args=(side.organization.pk, *args)))
    assert response.status_code == 200, response.status_code
    return loaded(client, response.content.decode())  # With its deferred regions (#311).


def shown_at(html, moment):
    return re.findall(rf'<time datetime="{re.escape(moment.isoformat())}">([^<]*)</time>', html)


def visible(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_the_patient_pages_show_the_practice_s_hour(ready, subtests):
    patient, appointment = booked(ready, ready.a)
    assert appointment.starts_at.utcoffset().total_seconds() == 0 and appointment.starts_at.hour == 12
    for name in ("med_patients:timeline", "med_patients:detail"):
        with subtests.test(name):
            html = page(ready.a, name, patient.sysid)
            texts = shown_at(html, appointment.starts_at)
            assert texts and all(text.endswith("09:00") for text in texts), texts
            assert "12:00" not in visible(html)


def test_organization_b_shows_the_hour_of_its_own_practice(ready):
    patient, appointment = booked(ready, ready.b)
    html = page(ready.b, "med_patients:timeline", patient.sysid)
    # 12:00 UTC is 08:00 in Manaus, where B's practice is; A's clock would say 09:00.
    assert appointment.starts_at.hour == 12
    texts = shown_at(html, appointment.starts_at)
    assert texts and all(text.endswith("08:00") for text in texts), texts
    assert "09:00" not in visible(html) and "12:00" not in visible(html)
