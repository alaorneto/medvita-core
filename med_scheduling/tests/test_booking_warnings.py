"""The warnings of the booking and of the arrival (#205): a likely mistake asks before it is saved.

A fit-in over a live appointment and a time already past (B5), a patient already arrived for another
appointment of the day (B10) and the arrival on another day; who confirmed (B9); the headers of the
reception and the patient's panel.
"""

import re
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, InvalidInput
from skeleton.service_api.identity import IdentityService

from ..service_api import AvailabilityRuleInput, SchedulingService
from .booking import SP, at, book, prepare


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args):
    return reverse(f"med_scheduling:{name}", args=(ready.org_a.pk, *args))


def on_monday(monkeypatch, ready, hour, minute=0):
    """The practice's clock fixed on the Monday of the grid: the service and the pages read the same now."""
    moment = at(ready, hour, minute)
    monkeypatch.setattr("django.utils.timezone.now", lambda: moment)
    return moment


def booked(ready, patient=None):
    with ready.as_user(ready.a.reception) as actor:
        found = SchedulingService().appointments(actor=actor, patient_id=(patient or ready.patient).sysid).items
    return sorted(found, key=lambda row: row.starts_at)


def current(ready, appointment):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().appointment(actor=actor, appointment_id=appointment.sysid)


# ------------------------------------------------------------------ the service: what is a warning


def test_a_fit_in_over_a_live_appointment_is_a_warning_until_acknowledged(ready, subtests):
    book(ready, 9)
    with subtests.test("asked: the hours it crosses"):
        with pytest.raises(Conflict) as error:
            book(ready, 9, 15, key="over", fit_in=True, acknowledged=())
        assert error.value.code == "fit_in_overlap"
        assert str(error.value.detail) == "O encaixe fica por cima da consulta das 09:00."
        assert len(booked(ready)) == 1
    with subtests.test("acknowledged: booked"):
        row = book(ready, 9, 15, key="over", fit_in=True, acknowledged=("fit_in_overlap",))
        assert row.is_fit_in and row.starts_at == at(ready, 9, 15)
    with subtests.test("two crossed appointments are both said"):
        with pytest.raises(Conflict) as error:
            book(ready, 9, 20, key="twice", fit_in=True, acknowledged=())
        assert str(error.value.detail) == "O encaixe fica por cima das consultas das 09:00 e 09:15."
    with subtests.test("a fit-in over nothing, and a cancelled appointment, warn of nothing"):
        assert book(ready, 11, key="alone", fit_in=True, acknowledged=()).starts_at == at(ready, 11)
    with subtests.test("not asked (the API, the other apps): booked as before"):
        assert book(ready, 9, 5, key="api", fit_in=True).is_fit_in
    with subtests.test("an unknown warning is refused"):
        with pytest.raises(InvalidInput):
            book(ready, 10, key="unknown", acknowledged=("whatever",))


def test_a_time_already_past_is_a_warning_until_acknowledged(ready, monkeypatch):
    on_monday(monkeypatch, ready, 10)
    with pytest.raises(Conflict) as error:
        book(ready, 9, acknowledged=())
    assert error.value.code == "past_time" and str(error.value.detail).startswith("O horário 09:00 já passou.")
    assert booked(ready) == []
    # The first warning acknowledged, the next one is asked: the past fit-in over the 09:00.
    assert book(ready, 9, acknowledged=("past_time",)).starts_at == at(ready, 9)
    with pytest.raises(Conflict) as error:
        book(ready, 9, 10, key="late-fit", fit_in=True, acknowledged=("past_time",))
    assert error.value.code == "fit_in_overlap"
    assert book(ready, 10, 30, key="ahead", acknowledged=()).starts_at == at(ready, 10, 30)


# ------------------------------------------------------------------ the booking page


def test_the_booking_page_asks_before_a_fit_in_over_others_and_books_at_the_fit_in_time(ready, subtests):
    book(ready, 9)
    client = client_for(ready.a.reception)
    sent = {
        "patient": ready.patient.sysid,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
        # A free time of the grid is picked too: the fit-in time is the one booked (B5).
        "slot": at(ready, 10).isoformat(),
        "fit_in": "on",
        "fit_in_time": "09:15",
        "idempotency_key": "page-fit-in",
    }
    with subtests.test("negative: without the confirmation nothing is booked, and the page says why"):
        response = client.post(url(ready, "book"), sent)
        html = response.content.decode()
        assert response.status_code == 400 and len(booked(ready)) == 1
        assert "O encaixe fica por cima da consulta das 09:00." in html
        assert re.search(
            r'<button type="submit" class="btn btn-primary" name="acknowledged" value="fit_in_overlap">', html
        )
        assert "Encaixar mesmo assim" in html
    with subtests.test("the button says the time the fit-in is booked at"):
        assert re.search(
            r"data-slot-submit[^>]*><svg.*?</svg><span data-slot-text>Marcar encaixe às 09:15</span></button>", html
        )
        assert 'data-fit-in-label="Marcar encaixe às {time}"' in html
        assert 'data-slot-label="Marcar consulta às 10:00"' in html
    with subtests.test("confirmed: booked at the fit-in time"):
        response = client.post(url(ready, "book"), {**sent, "acknowledged": "fit_in_overlap"})
        assert response.status_code == 302
        fit_in = booked(ready)[1]
        assert fit_in.is_fit_in and (fit_in.starts_at, fit_in.ends_at) == (at(ready, 9, 15), at(ready, 9, 45))


def test_the_booking_page_asks_before_a_past_time(ready, monkeypatch):
    on_monday(monkeypatch, ready, 10)
    client = client_for(ready.a.reception)
    sent = {
        "patient": ready.patient.sysid,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
        "fit_in": "on",
        "fit_in_time": "07:00",
        "idempotency_key": "page-past",
    }
    response = client.post(url(ready, "book"), sent)
    html = response.content.decode()
    assert response.status_code == 400 and booked(ready) == []
    assert "O horário 07:00 já passou." in html and 'value="past_time"' in html and "Marcar mesmo assim" in html
    response = client.post(url(ready, "book"), {**sent, "acknowledged": "past_time"})
    assert response.status_code == 302
    (row,) = booked(ready)
    assert row.starts_at == at(ready, 7)


# ------------------------------------------------------------------ the arrival


def second_schedule(ready):
    """The nutritionist's schedule, named as she is, the reception writes; Mondays 08:00-12:00."""
    service = SchedulingService()
    with ready.as_user(ready.a.admin) as admin:
        nutritionist = service.register_professional(actor=admin, display_name="Daniela Rocha", idempotency_key="dr")
        other = service.create_schedule(
            actor=admin,
            name="Daniela Rocha",
            professional_id=nutritionist.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            idempotency_key="daniela",
        )
    with ready.as_user(ready.a.reception) as actor:
        service.set_availability(
            actor=actor,
            schedule_id=other.sysid,
            rules=(AvailabilityRuleInput(0, 8 * 60, 12 * 60, ready.monday - timedelta(days=7)),),
            expected_revision=other.revision,
        )
    return other


def test_the_arrival_is_of_the_day_and_warns_of_a_patient_already_arrived(ready, subtests, monkeypatch):
    nutri = second_schedule(ready)
    first = book(ready, 9)
    second = book(ready, 10, key="nutri", schedule_id=nutri.sysid)
    client = client_for(ready.a.reception)

    with subtests.test("negative: on another day the arrival is not offered and is refused"):
        page = client.get(url(ready, "appointment", first.sysid)).content.decode()
        assert "Registrar chegada" not in page
        response = client.post(url(ready, "check-in", first.sysid), {"revision": first.revision}, follow=True)
        assert "A chegada só é registrada no dia da consulta." in response.content.decode()
        assert current(ready, first).appointment.status == "scheduled"
        with ready.as_user(ready.a.reception) as actor, pytest.raises(Conflict) as error:
            SchedulingService().check_in(actor=actor, appointment_id=first.sysid, expected_revision=first.revision)
        assert error.value.code == "not_today"

    on_monday(monkeypatch, ready, 8, 50)
    with subtests.test("on the day: the arrival is offered and registered"):
        page = client.get(url(ready, "appointment", first.sysid)).content.decode()
        assert "Registrar chegada" in page
        response = client.post(url(ready, "check-in", first.sysid), {"revision": first.revision, "next": "reception"})
        assert response.status_code == 302 and current(ready, first).appointment.status == "arrived"
    with subtests.test("negative: the second arrival of the patient asks first and saves nothing"):
        sent = {"revision": second.revision, "next": "reception"}
        response = client.post(url(ready, "check-in", second.sysid), sent)
        html = response.content.decode()
        assert response.status_code == 409 and current(ready, second).appointment.status == "scheduled"
        assert "O paciente já está como “chegou” na consulta das 09:00, na agenda Agenda da Dra. Ana." in html
        assert 'name="acknowledged" value="arrived_elsewhere"' in html and 'name="next" value="reception"' in html
        assert "Registrar a chegada mesmo assim" in html
    with subtests.test("the same through the generic transition"):
        response = client.post(url(ready, "transition", second.sysid, "check_in"), {"revision": second.revision})
        assert response.status_code == 409 and current(ready, second).appointment.status == "scheduled"
    with subtests.test("confirmed: registered; “Aguardando” counts the patient once"):
        response = client.post(url(ready, "check-in", second.sysid), {**sent, "acknowledged": "arrived_elsewhere"})
        assert response.status_code == 302 and current(ready, second).appointment.status == "arrived"
        reception = client.get(url(ready, "reception")).content.decode()
        waiting = re.search(r'data-summary="(\d+) aguardando', reception)
        assert waiting and waiting.group(1) == "1"
    with subtests.test("the header of a schedule named as its professional says the name once"):
        assert "Daniela Rocha · Daniela Rocha" not in reception
        heading = re.search(rf'<h2 id="schedule-{nutri.sysid}"[^>]*>(.*?)</h2>', reception, re.S).group(1)
        assert heading == "Daniela Rocha"
        assert re.search(r'Agenda da Dra. Ana <span class="cell-secondary">· Dra. Ana</span>', reception)


def test_the_desk_offers_the_arrival_only_on_the_day(ready, monkeypatch):
    from ..views import desk_state

    on_monday(monkeypatch, ready, 8)
    row = book(ready, 9)
    now = at(ready, 8)
    assert desk_state(row, now, writable=True)["check_in"]
    assert not desk_state(row, now - timedelta(days=1), writable=True)["check_in"]
    assert not desk_state(row, now + timedelta(days=7), writable=True)["check_in"]


# ------------------------------------------------------------------ who confirmed, and the patient's panel


def test_the_confirmed_appointment_shows_who_confirmed_and_when(ready):
    row = book(ready, 9)
    client = client_for(ready.a.reception)
    response = client.post(url(ready, "transition", row.sysid, "confirm"), {"revision": row.revision})
    assert response.status_code == 302
    detail = current(ready, row)
    assert detail.confirmed_by_id == ready.a.reception.pk and detail.confirmed_at is not None
    with ready.as_user(ready.a.reception) as actor:
        (person,) = IdentityService().people(actor=actor, user_ids=(ready.a.reception.pk,))
    page = client.get(url(ready, "appointment", row.sysid)).content.decode()
    when = detail.confirmed_at.astimezone(SP)
    assert re.search(rf"Confirmada em</dt><dd>.*{when:%d/%m/%Y}.*· por {re.escape(person.display_name)}</dd>", page)


def test_the_patient_panel_separates_the_state_from_the_schedule(ready):
    book(ready, 9)
    client = client_for(ready.a.reception)
    page = client.get(reverse("med_patients:detail", args=(ready.org_a.pk, ready.patient.sysid))).content.decode()
    # The panel arrives in a region after the page (#311): asked as site.js asks for it.
    region = re.search(r'data-deferred-url="([^"]+med_scheduling\.appointments[^"]+)"', page).group(1)
    page = client.get(region.replace("&amp;", "&"), headers={"X-Skeleton-Fragment": "1"}).content.decode()
    assert '</span> <span class="cell-secondary">· Agenda da Dra. Ana</span>' in page
    assert "AgendadaAgenda" not in re.sub(r"<[^>]+>", "", page)
