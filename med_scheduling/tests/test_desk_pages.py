"""The pages of the desk (#462): the day solved in the list, who has to be rescheduled and the booking in one page."""

import re
from datetime import timedelta
from html import unescape
from uuid import uuid4

import pytest
from django.contrib.messages import get_messages

from applications.med_patients.service_api import PatientService

from ..service_api import RowMark, SchedulingService
from .booking import at, book, prepare, second_schedule
from .helpers import new_patient, on_the_day
from .test_desk import client_for, content, page, row_of, step, url


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def marks():
    from .. import extension

    before = dict(extension.ROW_MARKS)
    extension.ROW_MARKS.clear()
    yield extension.add_row_marks
    extension.ROW_MARKS.clear()
    extension.ROW_MARKS.update(before)


def service():
    return SchedulingService()


def said(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def advance(ready, appointment, *names):
    for name in names:
        step(ready, name, appointment)


def patients_named(ready, term):
    with ready.as_user(ready.a.reception) as actor:
        return PatientService().search(actor=actor, query=term).items


# ------------------------------------------------------------------------------------ the reception


def test_who_left_without_paying_stays_on_the_list_until_it_is_paid(ready, marks):
    paid, owing = book(ready, 8), book(ready, 9)
    marks(
        "med_scheduling.payment",
        lambda *, actor, ids: {owing.sysid: RowMark("payment", "Falta pagar", "danger", "R$ 250,00")},
        "appointment",
        None,
    )
    with on_the_day(at(ready, 9, 40)):
        advance(ready, paid, "check_in", "start", "complete")
        advance(ready, owing, "check_in", "start", "complete")
        html = content(page(client_for(ready.a.reception), url(ready, "reception")))
        only = content(page(client_for(ready.a.reception), url(ready, "reception"), show="to_pay"))
    assert url(ready, "appointment", paid.sysid) not in html
    assert url(ready, "appointment", owing.sysid) in html and "Falta pagar" in html and "Para receber" in html
    assert url(ready, "appointment", owing.sysid) in only


def test_the_search_of_the_desk_goes_by_post_and_never_into_an_address(ready):
    rita = new_patient(ready, full_name="Rita Buscada")
    hers, other = book(ready, 9, patient_id=rita.sysid), book(ready, 10)
    address = url(ready, "reception")
    with on_the_day(at(ready, 8)):
        client = client_for(ready.a.reception)
        html = content(client.post(address, {"q": "rita"}).content.decode())
        assert url(ready, "appointment", hers.sysid) in html and url(ready, "appointment", other.sysid) not in html
        assert "q=" not in "".join(re.findall(r'(?:href|action)="([^"]*)"', html))
        # In the address the term means nothing: the page is the whole day.
        html = content(page(client, address, q="rita"))
        assert url(ready, "appointment", other.sysid) in html


def test_the_desk_confirms_tomorrow_with_the_phone_and_the_reminder_in_the_row(ready, marks, subtests):
    rita = new_patient(ready, full_name="Rita Amanhã", phone="11987651234")
    waiting, sure = book(ready, 9, patient_id=rita.sysid), book(ready, 10)
    step(ready, "confirm", sure)
    marks(
        "med_scheduling.reminders",
        lambda *, actor, ids: {waiting.sysid: RowMark("reminder", "Não entregue", "danger")},
        "appointment",
        None,
    )
    day = {"date": ready.monday.isoformat()}
    with on_the_day(at(ready, 9) - timedelta(days=1)):
        client = client_for(ready.a.reception)
        with subtests.test("it opens on who still has to confirm, with the phone and what happened to the reminder"):
            html = content(page(client, url(ready, "reception"), **day))
            assert "Recepção de amanhã" in html and "(11) 98765-1234" in html and "Não entregue" in html
            assert url(ready, "appointment", sure.sysid) not in html
        with subtests.test("confirming goes back to the same day"):
            revision = row_of(ready, waiting.sysid).appointment.revision
            response = client.post(
                url(ready, "transition", waiting.sysid, "confirm"),
                {"revision": revision, "next": "reception", "day": day["date"]},
            )
            assert (response.status_code, response["Location"]) == (
                302,
                f"{url(ready, 'reception')}?date={day['date']}",
            )
            assert row_of(ready, waiting.sysid).appointment.status == "confirmed"
        with subtests.test("negative: a day already past, or too far, is today"):
            for wrong in ((ready.monday - timedelta(days=9)).isoformat(), "2099-01-01", "ontem"):
                assert "Recepção de hoje" in content(page(client, url(ready, "reception"), date=wrong))


# ------------------------------------------------------------------------------------ a remarcar


def block_page(ready, client, *, seen=None, **values):
    data = {
        "block-day": ready.monday.isoformat(),
        "block-end_day": ready.monday.isoformat(),
        "block-start": "08:00",
        "block-end": "12:00",
        "block-reason": "meeting",
        "idempotency_key": "block-page",
        **values,
    }
    if seen is not None:
        data |= {"seen": seen, "block-who": "self"}
    return client.post(url(ready, "block"), data)


def test_blocking_shows_who_is_booked_before_it_saves_and_leads_to_the_list(ready, subtests):
    rita = new_patient(ready, full_name="Rita Bloqueada", phone="11987651234")
    row = book(ready, 9, patient_id=rita.sysid)
    client = client_for(ready.a.reception)
    with subtests.test("the first step names them, with the phone, and blocks nothing"):
        response = block_page(ready, client)
        html = content(response.content.decode())
        assert response.status_code == 200 and "Rita Bloqueada" in html and "(11) 98765-1234" in html
        with ready.as_user(ready.a.reception) as actor:
            assert service().rescheduling(actor=actor) == ()
        seen = re.search(r'name="seen" value="([^"]+)"', html).group(1)
    with subtests.test("negative: somebody booked in between refuses the block and shows the list of now"):
        late = book(ready, 10)
        response = block_page(ready, client, seen=seen)
        html = content(response.content.decode())
        assert response.status_code == 400 and "Maria Paciente Secreta" in html
        seen = re.search(r'name="seen" value="([^"]+)"', html).group(1)
    with subtests.test("saved, it leads to the list with the phone, the mark and Remarcar"):
        response = block_page(ready, client, seen=seen)
        assert (response.status_code, response["Location"]) == (302, url(ready, "to-reschedule"))
        html = content(page(client, url(ready, "to-reschedule")))
        assert "(11) 98765-1234" in html and html.count("Falta avisar") == 2
        for item in (row, late):
            assert f'href="{url(ready, "reschedule", item.sysid)}?next=to-reschedule"' in html
    with subtests.test("who was told is marked in the row; a stale revision changes nothing"):
        contact = url(ready, "contact", row.sysid)
        revision = row_of(ready, row.sysid).appointment.revision
        assert client.post(contact, {"revision": revision, "outcome": "told"}).status_code == 302
        assert "Avisado" in content(page(client, url(ready, "to-reschedule")))
        assert client.post(contact, {"revision": revision, "outcome": "no_answer"}).status_code == 302
        with ready.as_user(ready.a.reception) as actor:
            found = {entry.appointment.sysid: entry.contact for entry in service().rescheduling(actor=actor)}
        assert found[row.sysid] == "told"
    with subtests.test("negative: who does not book there, and the other organization"):
        revision = row_of(ready, row.sysid).appointment.revision
        for user, organization in ((ready.a.finance, ready.org_a), (ready.b.reception, ready.org_b)):
            other = client_for(user)
            address = url(ready, "contact", row.sysid, organization=organization)
            assert other.post(address, {"revision": revision, "outcome": "told"}).status_code == 404
            html = page(other, url(ready, "to-reschedule", organization=organization))
            assert "Rita Bloqueada" not in html
    with subtests.test("rescheduled from the list, it goes back to the list and the row leaves"):
        later = ready.monday + timedelta(days=7)
        address = url(ready, "reschedule", row.sysid)
        asked = page(client, address, next="to-reschedule", day=later.isoformat())
        assert 'name="next" value="to-reschedule"' in asked and "Avise por telefone:" in asked
        response = client.post(
            address,
            {
                "revision": row_of(ready, row.sysid).appointment.revision,
                "day": later.isoformat(),
                "slot": at(ready, 9, day=later).isoformat(),
                "next": "to-reschedule",
            },
        )
        assert (response.status_code, response["Location"]) == (302, url(ready, "to-reschedule"))
        assert url(ready, "appointment", row.sysid) not in content(page(client, url(ready, "to-reschedule")))


# ------------------------------------------------------------------------------------ the booking


def booking_values(ready, **extra):
    return {
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
        "duration": "30",
        "suggested_duration": "30",
        "slot": at(ready, 9).isoformat(),
        "modality": "in_person",
        "idempotency_key": "page",
        **extra,
    }


def rows_of(ready, patient_id=None):
    with ready.as_user(ready.a.reception) as actor:
        return service().appointments(actor=actor, patient_id=patient_id, page_size=50).items


def test_a_newcomer_is_registered_and_booked_in_one_page(ready, subtests):
    client = client_for(ready.a.reception)
    address = url(ready, "book")
    sent = booking_values(
        ready, registering="1", **{"new-full_name": "Nina Novata", "new-phone": "11987651234", "new-birth_date": ""}
    )
    with subtests.test("negative: without the name nothing is written, and the page says what is missing"):
        response = client.post(address, {**sent, "new-full_name": ""})
        assert response.status_code == 400 and rows_of(ready) == () and patients_named(ready, "Novata") == ()
    with subtests.test("both or none: a time already taken registers nobody"):
        taken = book(ready, 9)
        response = client.post(address, sent)
        assert response.status_code == 400 and patients_named(ready, "Novata") == ()
        with ready.as_user(ready.a.reception) as actor:
            service().cancel(
                actor=actor, appointment_id=taken.sysid, reason="patient", expected_revision=taken.revision
            )
    with subtests.test("registered and booked; the same form again repeats nothing"):
        first = client.post(address, sent)
        assert first.status_code == 302 and "Paciente cadastrado e consulta marcada." in said(first)
        assert client.post(address, sent).status_code == 302
        (nina,) = patients_named(ready, "Novata")
        assert len(rows_of(ready, nina.sysid)) == 1
    with subtests.test("a name already registered asks first, and the existing one can be used"):
        again = {**sent, "idempotency_key": "again", "slot": at(ready, 10).isoformat()}
        response = client.post(address, again)
        html = content(response.content.decode())
        assert response.status_code == 400 and "Já existe um cadastro parecido" in html
        assert f'name="use" value="{nina.sysid}"' in html and len(patients_named(ready, "Novata")) == 1
        assert client.post(address, {**again, "use": str(nina.sysid)}).status_code in (200, 302)
        assert len(patients_named(ready, "Novata")) == 1


def test_a_fit_in_now_only_asks_who_the_patient_is(ready):
    with on_the_day(at(ready, 9, 7)):
        client = client_for(ready.a.reception)
        html = page(client, url(ready, "book"), schedule=ready.schedule.sysid, now=1)
        assert "Falta dizer quem é o paciente" in html and re.search(r'name="fit_in"[^>]*checked', html)
        assert re.search(r'name="arrived"[^>]*checked', html)
        hour = re.search(r'name="fit_in_time"[^>]*value="(\d\d:\d\d)|value="(\d\d:\d\d)"[^>]*name="fit_in_time"', html)
        assert next(filter(None, hour.groups())) >= "09:07"


# ------------------------------------------------------------------------------------ the appointment


def test_before_the_visit_is_only_for_who_reads_the_chart(ready, monkeypatch, subtests):
    """The page asks for it only when some app shows something to the person, without reading it."""
    appointment = book(ready, 9)
    address = url(ready, "appointment", appointment.sysid)
    before = url(ready, "appointment-before", appointment.sysid)
    asked = []

    def reads(*, actor, appointment_id, patient_id):
        asked.append((actor.pk, appointment_id, patient_id))
        return actor.pk == ready.a.doctor.pk

    monkeypatch.setattr("applications.med_scheduling.views.reads_turn", reads)
    with on_the_day(at(ready, 9)):
        doctor, reception = client_for(ready.a.doctor), client_for(ready.a.reception)
        with subtests.test("not before the arrival: nobody is asked"):
            assert before not in page(doctor, address) and asked == []
        step(ready, "check_in", appointment)
        with subtests.test("the professional has the region, asked apart from the page"):
            assert before in page(doctor, address)
        with subtests.test("the reception sees no place for it"):
            html = page(reception, address)
            assert before not in html and "Antes de atender" not in html
    with subtests.test("negative: another organization, or an appointment that does not exist"):
        assert client_for(ready.b.doctor).get(before).status_code in (403, 404)
        assert doctor.get(url(ready, "appointment-before", uuid4())).status_code == 404


def test_a_missed_appointment_leads_to_a_new_one_already_filled_in(ready):
    appointment = book(ready, 8)
    with on_the_day(at(ready, 9)):
        client = client_for(ready.a.reception)
        address = url(ready, "transition", appointment.sysid, "mark_no_show")
        asked = content(page(client, address))
        assert "Marcar falta de Maria Paciente Secreta?" in asked and "não pode ser desfeita" in asked
        assert client.post(address, {"revision": appointment.revision}).status_code == 302
        html = content(page(client, url(ready, "appointment", appointment.sysid)))
    link = unescape(re.search(r'class="btn btn-primary" href="([^"]+)">Marcar nova consulta', html).group(1))
    assert link.startswith(url(ready, "book") + "?") and f"patient={ready.patient.sysid}" in link
    assert f"schedule={ready.schedule.sysid}" in link and "Faltas nos últimos 12 meses" in html


def test_cancelling_offers_the_time_to_who_waits_only_while_it_is_free(ready, subtests):
    rita = new_patient(ready, full_name="Rita na Espera", phone="11987651234")
    appointment = book(ready, 9)
    with ready.as_user(ready.a.reception) as actor:
        service().add_to_waitlist(
            actor=actor,
            patient_id=rita.sysid,
            appointment_type_id=ready.kind.sysid,
            earliest_date=ready.monday - timedelta(days=30),
            idempotency_key="wait",
        )
        # Who gives the time up waits as well, and is not offered it back.
        service().add_to_waitlist(
            actor=actor,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            earliest_date=ready.monday - timedelta(days=30),
            idempotency_key="wait-self",
        )
    client = client_for(ready.a.reception)
    address = url(ready, "appointment", appointment.sysid)
    with subtests.test("the reasons to choose leave out the one the system writes"):
        assert 'value="rescheduled"' not in page(client, url(ready, "cancel", appointment.sysid))
    response = client.post(
        url(ready, "cancel", appointment.sysid),
        {"revision": appointment.revision, "reason": "patient", "next": "reception"},
    )
    assert (response.status_code, response["Location"]) == (302, url(ready, "reception"))
    with subtests.test("free: who waits, with the phone"):
        html = content(page(client, address))
        assert "ficou livre" in html and "Rita na Espera" in html and "(11) 98765-1234" in html
        assert html.count("entry=") == 1
    book(ready, 9, key="taken-again")
    with subtests.test("taken again: nothing to offer"):
        assert "ficou livre" not in page(client, address)


# ------------------------------------------------------------------------------------ the cost of the lists


def test_the_lists_of_the_desk_do_not_grow_with_the_rows(ready, subtests):
    from .test_board_queries import statements

    def fill(first, last):
        for number in range(first, last):
            patient = new_patient(ready, full_name=f"Paciente {number:02d}", phone=f"1198765{number:04d}")
            hour, minute = divmod(8 * 60 + 30 * (number % 8), 60)
            schedule = ready.schedule if number < 8 else bruno
            book(ready, hour, minute, key=f"row-{number}", patient_id=patient.sysid, schedule_id=schedule.sysid)

    bruno = second_schedule(ready)
    fill(0, 2)
    fill(8, 9)
    with on_the_day(at(ready, 7)):
        today = statements(ready, "reception")[0]
        day = statements(ready, "day", date=ready.monday.isoformat())[0]
    with on_the_day(at(ready, 7) - timedelta(days=1)):
        coming = statements(ready, "reception", date=ready.monday.isoformat())[0]
    fill(2, 8)
    fill(9, 16)
    with on_the_day(at(ready, 7)), subtests.test("the reception and the day"):
        many, html = statements(ready, "reception")
        assert html.count("Paciente 0") >= 8
        assert (many, statements(ready, "day", date=ready.monday.isoformat())[0]) == (today, day)
    with on_the_day(at(ready, 7) - timedelta(days=1)), subtests.test("the reception of tomorrow"):
        assert statements(ready, "reception", date=ready.monday.isoformat())[0] == coming
    with subtests.test("the list to reschedule"), ready.as_user(ready.a.reception) as actor:
        seen = service().period_bookings(
            actor=actor, schedule_ids=(bruno.sysid,), starts_at=at(ready, 8), ends_at=at(ready, 8, 30)
        )
        service().block_schedules(
            actor=actor,
            schedule_ids=(bruno.sysid,),
            starts_at=at(ready, 8),
            ends_at=at(ready, 8, 30),
            reason="meeting",
            seen_token=seen.token,
            idempotency_key="one",
        )
    one = statements(ready, "to-reschedule")[0]
    with ready.as_user(ready.a.reception) as actor:
        seen = service().period_bookings(
            actor=actor, schedule_ids=(ready.schedule.sysid,), starts_at=at(ready, 8), ends_at=at(ready, 12)
        )
        service().block_schedules(
            actor=actor,
            schedule_ids=(ready.schedule.sysid,),
            starts_at=at(ready, 8),
            ends_at=at(ready, 12),
            reason="meeting",
            seen_token=seen.token,
            idempotency_key="many",
        )
    many, html = statements(ready, "to-reschedule")
    assert html.count("Falta avisar") == 9 and many == one
