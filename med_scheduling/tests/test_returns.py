"""The return asked for at an appointment (#203): the request, the queue of the desk, booking and dismissing."""

import re
from datetime import timedelta
from html import unescape

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.events import capture_events

from ..service_api import SchedulingService
from .booking import at, book, prepare
from .helpers import new_patient


def service():
    return SchedulingService()


@pytest.fixture
def ready(clinic, monkeypatch):
    prepared = prepare(clinic)
    # Monday 09:40 on the practice's clock: the 09:00 appointment arrives, starts and ends.
    monkeypatch.setattr("django.utils.timezone.now", lambda: at(prepared, 9, 40))
    return prepared


def attended(ready, hour=9, *, complete=True, key=None):
    appointment = book(ready, hour, key=key)
    with ready.as_user(ready.a.reception) as actor:
        for name in ("check_in", "start", *(("complete",) if complete else ())):
            current = service().appointment(actor=actor, appointment_id=appointment.sysid).appointment
            getattr(service(), name)(actor=actor, appointment_id=appointment.sysid, expected_revision=current.revision)
    return appointment


def ask(ready, appointment, days=30, *, user=None, key="ret", **values):
    with ready.as_user(user or ready.a.doctor) as actor:
        return service().request_return(
            actor=actor, appointment_id=appointment.sysid, days=days, idempotency_key=key, **values
        )


def queue(ready, user=None, **filters):
    with ready.as_user(user or ready.a.reception) as actor:
        return service().return_requests(actor=actor, **filters).items


def let_finance_read(ready):
    with ready.as_user(ready.a.admin) as admin:
        current = service().schedule(actor=admin, schedule_id=ready.schedule.sysid)
        service().set_schedule_access(
            actor=admin,
            schedule_id=ready.schedule.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            reader_group_ids=(ready.a.groups["finance"],),
            expected_revision=current.revision,
        )


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args):
    return reverse(f"med_scheduling:{name}", args=(ready.org_a.pk, *args))


# ------------------------------------------------------------------------------------- service


def test_the_professional_asks_a_return_the_desk_sees_it(ready):
    appointment = attended(ready)
    with capture_events() as events:
        asked = ask(ready, appointment, 30, note="Trazer os exames")
    # #299: one event, only ids, the target date and the state; never the note to the desk.
    assert [event.event_type for event in events] == ["med_scheduling.return_requested"]
    assert "Trazer" not in repr(dict(events[0].data))
    assert asked.target_date == ready.monday + timedelta(days=30)
    assert (asked.origin_id, asked.origin_code, asked.days, asked.status) == (
        appointment.sysid,
        appointment.code,
        30,
        "open",
    )
    assert asked.appointment_type_id == ready.kind.sysid  # The kind of the appointment, when none is asked.
    assert [item.sysid for item in queue(ready)] == [asked.sysid]
    assert [item.sysid for item in queue(ready, ready.a.doctor)] == [asked.sysid]
    # The same key is the same request; another one while it is open is refused.
    assert ask(ready, appointment, 30).sysid == asked.sysid
    with pytest.raises(Conflict) as error:
        ask(ready, appointment, 15, key="again")
    assert error.value.code == "return_requested"


def test_the_days_the_note_and_the_state_are_checked(ready):
    appointment = attended(ready)
    for days in (0, 366, -1, "30", 30.0, None):
        with pytest.raises(InvalidInput) as error:
            ask(ready, appointment, days, key=f"bad-{days}")
        assert "days" in error.value.errors
    with pytest.raises(InvalidInput) as error:
        ask(ready, appointment, 30, note="x" * 121, key="long")
    assert "note" in error.value.errors
    future = book(ready, 11)
    with pytest.raises(Conflict) as error:
        ask(ready, future, 30, key="future")
    assert error.value.code == "not_attended"
    assert queue(ready) == ()


def test_who_does_not_book_in_the_schedule_neither_sees_nor_asks(ready):
    appointment = attended(ready)
    asked = ask(ready, appointment)
    let_finance_read(ready)
    assert queue(ready, ready.a.finance) == ()
    with ready.as_user(ready.a.finance) as actor:
        with pytest.raises(NotFound):
            service().return_request(actor=actor, request_id=asked.sysid)
        with pytest.raises(Forbidden):
            service().request_return(actor=actor, appointment_id=appointment.sysid, days=10, idempotency_key="f")
        with pytest.raises(NotFound):
            service().dismiss_return(actor=actor, request_id=asked.sysid, reason="Não", expected_revision=1)
    with ready.as_user(ready.b.reception, ready.org_b) as actor:
        assert service().return_requests(actor=actor).items == ()
        with pytest.raises(NotFound):
            service().return_request(actor=actor, request_id=asked.sysid)


def test_booking_from_the_request_links_the_return_and_takes_it_out_of_the_queue(ready):
    appointment = attended(ready)
    asked = ask(ready, appointment, 7)
    other = new_patient(ready, full_name="Outra Pessoa")
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(InvalidInput):
            service().book(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                patient_id=other.sysid,
                appointment_type_id=ready.kind.sysid,
                starts_at=at(ready, 10, day=asked.target_date),
                idempotency_key="other",
                return_request_id=asked.sysid,
            )
        returned = service().book(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            starts_at=at(ready, 10, day=asked.target_date),
            idempotency_key="return",
            return_request_id=asked.sysid,
        )
        detail = service().appointment(actor=actor, appointment_id=returned.sysid)
        current = service().return_request(actor=actor, request_id=asked.sysid)
    assert (detail.return_of_id, detail.return_of_code) == (appointment.sysid, appointment.code)
    assert (current.status, current.booked_appointment_id) == ("booked", returned.sysid)
    assert queue(ready) == ()
    with ready.as_user(ready.a.reception) as actor:
        # The same form sent again is the same appointment; another booking of it is refused.
        again = service().book(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            starts_at=at(ready, 10, day=asked.target_date),
            idempotency_key="return",
            return_request_id=asked.sysid,
        )
        assert again.sysid == returned.sysid
        with pytest.raises(Conflict) as error:
            service().book(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                patient_id=ready.patient.sysid,
                appointment_type_id=ready.kind.sysid,
                starts_at=at(ready, 11, day=asked.target_date),
                idempotency_key="twice",
                return_request_id=asked.sysid,
            )
    assert error.value.code == "invalid_transition"


def test_dismissing_asks_the_reason_and_takes_it_out_of_the_queue(ready):
    asked = ask(ready, attended(ready))
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(InvalidInput):
            service().dismiss_return(actor=actor, request_id=asked.sysid, reason="  ", expected_revision=asked.revision)
        with pytest.raises(InvalidInput):
            service().dismiss_return(
                actor=actor, request_id=asked.sysid, reason="x" * 201, expected_revision=asked.revision
            )
        with pytest.raises(Conflict):
            service().dismiss_return(actor=actor, request_id=asked.sysid, reason="Não", expected_revision=99)
        done = service().dismiss_return(
            actor=actor, request_id=asked.sysid, reason="Paciente vai marcar depois", expected_revision=asked.revision
        )
        with pytest.raises(Conflict) as error:
            service().dismiss_return(
                actor=actor, request_id=asked.sysid, reason="De novo", expected_revision=done.revision
            )
    assert (done.status, done.dismiss_reason) == ("dismissed", "Paciente vai marcar depois")
    assert error.value.code == "invalid_transition"
    assert queue(ready) == ()
    assert [item.status for item in queue(ready, status=None)] == ["dismissed"]


# --------------------------------------------------------------------------------------- pages


def test_concluding_with_a_return_asks_it_and_a_wrong_number_concludes_nothing(ready):
    appointment = attended(ready, complete=False)
    doctor = client_for(ready.a.doctor)
    complete = url(ready, "transition", appointment.sysid, "complete")
    html = doctor.get(complete).content.decode()
    assert 'name="return_days"' in html and 'name="return_note"' in html and 'name="idempotency_key"' in html

    def revision():
        with ready.as_user(ready.a.reception) as actor:
            return service().appointment(actor=actor, appointment_id=appointment.sysid).appointment.revision

    refused = doctor.post(complete, {"revision": revision(), "return_days": "400", "idempotency_key": "k1"})
    assert refused.status_code == 400 and "Retorno em (dias)" in refused.content.decode()
    assert queue(ready) == ()
    with ready.as_user(ready.a.reception) as actor:
        assert service().appointment(actor=actor, appointment_id=appointment.sysid).appointment.status == "in_progress"
    response = doctor.post(
        complete,
        {"revision": revision(), "return_days": "30", "return_note": "Trazer os exames", "idempotency_key": "k2"},
    )
    assert response.status_code == 302
    (asked,) = queue(ready)
    assert (asked.days, asked.note, asked.origin_id) == (30, "Trazer os exames", appointment.sysid)
    with ready.as_user(ready.a.reception) as actor:
        assert service().appointment(actor=actor, appointment_id=appointment.sysid).appointment.status == "completed"


def test_the_desk_books_from_the_queue_and_the_new_appointment_shows_its_origin(ready):
    appointment = attended(ready)
    asked = ask(ready, appointment, 7, note="Trazer os exames")
    desk = client_for(ready.a.reception)
    html = desk.get(url(ready, "returns")).content.decode()
    assert appointment.code in html and "Maria Paciente Secreta" in html and "Trazer os exames" in html
    link = unescape(re.search(r'href="([^"]*/book/\?[^"]*)"', html).group(1))
    assert f"return_request={asked.sysid}" in link and f"day={asked.target_date.isoformat()}" in link
    page = desk.get(link).content.decode()
    assert "data-return-request" in page and f'name="return_request" value="{asked.sysid}"' in page
    starts = at(ready, 10, day=asked.target_date)
    response = desk.post(
        reverse("med_scheduling:book", args=(ready.org_a.pk,)),
        {
            "patient": ready.patient.sysid,
            "return_request": asked.sysid,
            "schedule": ready.schedule.sysid,
            "appointment_type": ready.kind.sysid,
            "day": asked.target_date.isoformat(),
            "duration": "30",
            "suggested_duration": "30",
            "slot": starts.astimezone().isoformat(),
            "idempotency_key": "desk-return",
        },
    )
    assert response.status_code == 302, response.content.decode()[:2000]
    detail = desk.get(response["Location"]).content.decode()
    assert "data-return-of" in detail and appointment.code in detail
    assert desk.get(url(ready, "returns")).content.decode().count("data-return=") == 0


def test_the_desk_dismisses_with_a_reason_and_a_reader_sees_no_queue(ready):
    asked = ask(ready, attended(ready))
    let_finance_read(ready)
    reader = client_for(ready.a.finance)
    assert "data-return=" not in reader.get(url(ready, "returns")).content.decode()
    assert reader.get(url(ready, "return-dismiss", asked.sysid)).status_code == 404
    desk = client_for(ready.a.reception)
    dismiss = url(ready, "return-dismiss", asked.sysid)
    assert "Motivo" in desk.get(dismiss).content.decode()
    assert desk.post(dismiss, {"revision": asked.revision, "reason": ""}).status_code == 400
    response = desk.post(dismiss, {"revision": asked.revision, "reason": "Paciente remarca por telefone"})
    assert response.status_code == 302
    assert queue(ready, status="dismissed")[0].dismiss_reason == "Paciente remarca por telefone"
