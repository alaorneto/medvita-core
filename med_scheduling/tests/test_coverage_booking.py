"""The appointment booked by the patient's health plan (#207): the valid coverages, read from the patients app.

B4 (second round): a patient with a valid Unimed card was booked as "Particular", with no way to
choose the plan.
"""

import re
from datetime import date, timedelta

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_patients.service_api import CoverageInput, PatientService
from skeleton.service_api import InvalidInput

from ..service_api import SchedulingService
from ..services import valid_coverages
from .booking import at, book, prepare
from .helpers import new_patient


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args):
    return reverse(f"med_scheduling:{name}", args=(ready.org_a.pk, *args))


def coverage(ready, patient, key, **values):
    values.setdefault("card_number", "0001234567")
    with ready.as_user(ready.a.reception) as actor:
        return PatientService().add_coverage(
            actor=actor, patient_id=patient.sysid, data=CoverageInput(**values), idempotency_key=key
        )


def appointments(ready, patient=None):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().appointments(actor=actor, patient_id=(patient or ready.patient).sysid).items


# ------------------------------------------------------------------ the validity, pure


def test_a_coverage_counts_until_the_last_day_it_is_valid():
    from types import SimpleNamespace

    day = date(2026, 12, 7)
    open_ended = SimpleNamespace(valid_until=None)
    last_day = SimpleNamespace(valid_until=day)
    expired = SimpleNamespace(valid_until=day - timedelta(days=1))
    assert valid_coverages((open_ended, last_day, expired), day) == (open_ended, last_day)


# ------------------------------------------------------------------ the service


def test_the_coverages_offered_are_the_patient_s_valid_on_the_day(ready, subtests):
    unimed = coverage(ready, ready.patient, "unimed", insurer_name="Unimed Rio", plan_name="Pleno", is_primary=True)
    expired = coverage(ready, ready.patient, "old", insurer_name="Amil", valid_until=ready.monday - timedelta(days=1))
    with ready.as_user(ready.a.reception) as actor:
        offered = SchedulingService().booking_coverages(actor=actor, patient_id=ready.patient.sysid, day=ready.monday)
    with subtests.test("valid on the day, the primary first, without the card number"):
        assert [item.sysid for item in offered] == [unimed.sysid]
        assert (offered[0].insurer_name, offered[0].plan_name, offered[0].is_primary) == ("Unimed Rio", "Pleno", True)
        assert not hasattr(offered[0], "card_number")
    with subtests.test("negative: the expired one is refused on the day"):
        with pytest.raises(InvalidInput) as error:
            book(ready, 9, key="expired", coverage_id=expired.sysid)
        assert "coverage_id" in error.value.errors and appointments(ready) == ()
    with subtests.test("negative: the coverage of another patient is refused"):
        other = new_patient(ready, full_name="Outra Paciente")
        theirs = coverage(ready, other, "theirs", insurer_name="Bradesco Saúde")
        with pytest.raises(InvalidInput):
            book(ready, 9, key="theirs", coverage_id=theirs.sysid)
        assert appointments(ready) == ()
    with subtests.test("booked by the coverage: paid by the plan, the sysid kept"):
        row = book(ready, 9, key="plan", coverage_id=unimed.sysid)
        assert (row.payment_kind, row.coverage_id) == ("insurance", unimed.sysid)
    with subtests.test("booked without one: as the kind says, no coverage"):
        row = book(ready, 10, key="private")
        assert (row.payment_kind, row.coverage_id) == ("private", None)


# ------------------------------------------------------------------ the pages


def test_the_booking_page_offers_the_plan_and_the_appointment_shows_it(ready, subtests):
    unimed = coverage(ready, ready.patient, "unimed", insurer_name="Unimed Rio", plan_name="Pleno", is_primary=True)
    coverage(ready, ready.patient, "old", insurer_name="Amil", valid_until=ready.monday - timedelta(days=1))
    client = client_for(ready.a.reception)
    query = {
        "patient": ready.patient.sysid,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
    }
    html = client.get(url(ready, "book"), query).content.decode()
    with subtests.test("Particular and the valid plan, the primary chosen; the expired one is not offered"):
        select = re.search(r'<select name="coverage".*?</select>', html, re.S).group(0)
        assert re.search(r'<option value="">Particular</option>', select)
        assert re.search(rf'<option value="{unimed.sysid}" selected>Convênio · Unimed Rio · Pleno</option>', select)
        assert "Amil" not in select and "0001234567" not in html
    with subtests.test("negative: the sysid of another patient's coverage is refused"):
        other = new_patient(ready, full_name="Outra Paciente")
        theirs = coverage(ready, other, "theirs", insurer_name="Bradesco Saúde")
        sent = {**query, "slot": at(ready, 9).isoformat(), "coverage": theirs.sysid, "idempotency_key": "theirs"}
        response = client.post(url(ready, "book"), sent)
        assert response.status_code == 400 and appointments(ready) == ()
    with subtests.test("booked by the plan, the appointment shows the insurer and the plan"):
        sent = {**query, "slot": at(ready, 9).isoformat(), "coverage": unimed.sysid, "idempotency_key": "plan"}
        response = client.post(url(ready, "book"), sent)
        assert response.status_code == 302
        (row,) = appointments(ready)
        assert (row.payment_kind, row.coverage_id) == ("insurance", unimed.sysid)
        page = client.get(url(ready, "appointment", row.sysid)).content.decode()
        assert "Convênio · Unimed Rio · Pleno" in page and "0001234567" not in page
    with subtests.test("Particular stays possible"):
        sent = {**query, "slot": at(ready, 10).isoformat(), "coverage": "", "idempotency_key": "private"}
        assert client.post(url(ready, "book"), sent).status_code == 302
        assert sorted(item.payment_kind for item in appointments(ready)) == ["insurance", "private"]


def test_a_patient_without_a_plan_books_as_the_kind_says(ready):
    client = client_for(ready.a.reception)
    query = {
        "patient": ready.patient.sysid,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
    }
    html = client.get(url(ready, "book"), query).content.decode()
    assert 'name="coverage"' not in html and "Particular" in html


def test_organization_b_neither_reads_nor_uses_the_coverages_of_a(ready):
    from skeleton.service_api import NotFound

    unimed = coverage(ready, ready.patient, "unimed", insurer_name="Unimed Rio", is_primary=True)
    with ready.as_user(ready.b.reception, ready.org_b) as actor, pytest.raises(NotFound):
        SchedulingService().booking_coverages(actor=actor, patient_id=ready.patient.sysid, day=ready.monday)
    outsider = new_patient(ready, ready.b, full_name="Paciente de B")
    with ready.as_user(ready.b.reception, ready.org_b) as actor:
        assert SchedulingService().booking_coverages(actor=actor, patient_id=outsider.sysid, day=ready.monday) == ()
    with pytest.raises(InvalidInput):
        book(ready, 9, key="b-card", coverage_id=unimed.sysid, patient_id=new_patient(ready).sysid)


def test_the_notice_says_the_card_the_appointment_was_booked_by(ready):
    """#450: the consumer that bills the plan learns the card's id, and nothing else of it."""
    card = coverage(ready, ready.patient, "unimed", insurer_name="Unimed Rio", card_number="0009998887")
    by_plan = book(ready, 9, coverage_id=card.sysid)
    private = book(ready, 10)
    with ready.as_system() as actor:
        notice = SchedulingService().appointment_notice(actor=actor, appointment_id=by_plan.sysid)
        assert (notice.payment_kind, notice.coverage_id) == ("insurance", card.sysid)
        assert "0009998887" not in repr(notice)
        assert SchedulingService().appointment_notice(actor=actor, appointment_id=private.sysid).coverage_id is None
