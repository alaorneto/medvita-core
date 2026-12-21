"""Notices to the patient and the patient's answers (#293), as a job or a consumer of an app calls them.

``clinic.as_system`` is the context of a job or an event consumer: ``actor=None`` in the
organization's tenant. The answers of the patient (confirm, cancel, accept a time offered to the
waitlist) run there once the app checked the patient's link.
"""

from datetime import date, timedelta
from uuid import uuid4

import pytest

from skeleton.service_api import Conflict, Forbidden, NotFound
from skeleton.testing.events import capture_events

from ..service_api import SchedulingService
from .booking import at, book, prepare
from .helpers import new_patient, on_the_day
from .test_reschedule_and_waitlist import client_for, other_schedule, url, wait


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def service():
    return SchedulingService()


def detail(ready, appointment_id):
    with ready.as_user(ready.a.reception) as actor:
        return service().appointment(actor=actor, appointment_id=appointment_id)


def events_of(events, suffix):
    return [event for event in events if event.event_type == f"med_scheduling.appointment_{suffix}"]


# ------------------------------------------------------------------ appointment_notice (#295)


def test_the_notice_reads_when_where_and_with_whom(ready, subtests):
    """Acceptance: with no actor, the time, the schedule, the professional and the clinic; nothing clinical."""
    appointment = book(ready, 9, notes="Paciente ansiosa com o exame")
    with ready.as_system() as actor:
        notice = service().appointment_notice(actor=actor, appointment_id=appointment.sysid)
    assert (notice.appointment_id, notice.patient_id, notice.code, notice.status) == (
        appointment.sysid,
        ready.patient.sysid,
        appointment.code,
        "scheduled",
    )
    assert notice.starts_at == at(ready, 9) and notice.ends_at == at(ready, 9, 30)
    assert (notice.schedule_name, notice.professional_name, notice.clinic_name, notice.type_label) == (
        "Agenda da Dra. Ana",
        "Dra. Ana",
        "Consultório Central",
        "Consulta",
    )
    assert "ansiosa" not in repr(notice)
    with subtests.test("a person reads it with the read of the schedule"), ready.as_user(ready.a.reception) as actor:
        assert service().appointment_notice(actor=actor, appointment_id=appointment.sysid) == notice
    with subtests.test("another organization"), ready.as_system(ready.b.organization) as actor:
        with pytest.raises(NotFound):
            service().appointment_notice(actor=actor, appointment_id=appointment.sysid)
    with subtests.test("an appointment that does not exist"), ready.as_system() as actor:
        with pytest.raises(NotFound):
            service().appointment_notice(actor=actor, appointment_id=uuid4())


def test_a_discreet_kind_leaves_its_name_out_of_the_notice(ready):
    """Acceptance: the kind marked discreet (editable like any field of the kind) has no label in a notice."""
    appointment = book(ready, 9)
    with ready.as_user(ready.a.admin) as admin:
        kind = service().update_appointment_type(
            actor=admin, type_id=ready.kind.sysid, changes=(("discreet", True),), expected_revision=ready.kind.revision
        )
    assert kind.discreet is True
    with ready.as_system() as actor:
        assert service().appointment_notice(actor=actor, appointment_id=appointment.sysid).type_label == ""


# ------------------------------------------------------------------ the patient answers (#296)


def test_the_patient_confirms_by_the_message(ready):
    """Acceptance: confirmed with the origin, shown on the appointment, the event of version 2 says it."""
    appointment = book(ready, 9)
    with ready.as_system() as actor, capture_events() as events:
        notice = service().confirm_by_patient(
            actor=actor, appointment_id=appointment.sysid, expected_starts_at=appointment.starts_at
        )
        again = service().confirm_by_patient(
            actor=actor, appointment_id=appointment.sysid, expected_starts_at=appointment.starts_at
        )
    assert notice.status == again.status == "confirmed" and notice.confirmed_via == "patient_link"
    [event] = events_of(events, "confirmed")
    assert event.version == 2 and event.data["confirmed_via"] == "patient_link"
    found = detail(ready, appointment.sysid)
    assert (found.confirmed_via, found.confirmed_by_id) == ("patient_link", None)
    assert found.confirmed_at is not None
    page = client_for(ready.a.reception).get(url(ready, "appointment", appointment.sysid))
    assert page.status_code == 200 and "pelo paciente, pela mensagem" in page.content.decode()


def test_the_patient_cancels_by_the_message_once(ready):
    appointment = book(ready, 9)
    with ready.as_system() as actor, capture_events() as events:
        notice = service().cancel_by_patient(
            actor=actor, appointment_id=appointment.sysid, expected_starts_at=appointment.starts_at
        )
        with pytest.raises(Conflict) as error:
            service().cancel_by_patient(
                actor=actor, appointment_id=appointment.sysid, expected_starts_at=appointment.starts_at
            )
    assert error.value.code == "invalid_transition"
    assert notice.status == "cancelled"
    [event] = events_of(events, "cancelled")
    assert (event.data["cancel_reason"], event.data["cancelled_via"], event.data["rescheduled_to"]) == (
        "patient",
        "patient_link",
        "",
    )
    found = detail(ready, appointment.sysid)
    assert (found.cancel_reason, found.cancelled_via) == ("patient", "patient_link")


def test_the_answer_is_refused_when_the_time_moved_or_the_appointment_started(ready, subtests):
    """Negative: moved since the message, started, arrived, a person, another organization."""
    moved = book(ready, 9)
    with ready.as_user(ready.a.reception) as actor:
        moved_now = service().reschedule(
            actor=actor, appointment_id=moved.sysid, starts_at=at(ready, 10), expected_revision=moved.revision
        )
    with subtests.test("moved"), ready.as_system() as actor:
        with pytest.raises(Conflict) as error:
            service().confirm_by_patient(actor=actor, appointment_id=moved.sysid, expected_starts_at=at(ready, 9))
        assert error.value.code == "rescheduled"
    with subtests.test("started"), ready.as_system() as actor, on_the_day(at(ready, 10, 5)):
        with pytest.raises(Conflict) as error:
            service().cancel_by_patient(actor=actor, appointment_id=moved.sysid, expected_starts_at=moved_now.starts_at)
        assert error.value.code == "started"
    arrived = book(ready, 11)
    with ready.as_user(ready.a.reception) as actor, on_the_day(at(ready, 10, 50)):
        service().check_in(actor=actor, appointment_id=arrived.sysid, expected_revision=arrived.revision)
    with subtests.test("arrived"), ready.as_system() as actor, on_the_day(at(ready, 10, 50)):
        with pytest.raises(Conflict) as error:
            service().cancel_by_patient(actor=actor, appointment_id=arrived.sysid, expected_starts_at=arrived.starts_at)
        assert error.value.code == "invalid_transition"
    with subtests.test("a person"), ready.as_user(ready.a.reception) as actor, pytest.raises(Forbidden):
        service().confirm_by_patient(actor=actor, appointment_id=moved.sysid, expected_starts_at=moved_now.starts_at)
    with subtests.test("another organization"), ready.as_system(ready.b.organization) as actor:
        with pytest.raises(NotFound):
            service().confirm_by_patient(
                actor=actor, appointment_id=moved.sysid, expected_starts_at=moved_now.starts_at
            )


# ------------------------------------------------------------------ the cancellation event (#297)


def test_a_move_to_another_schedule_names_the_new_appointment_in_the_cancellation(ready):
    """Acceptance: version 2 of the event; a plain cancellation has no ``rescheduled_to``."""
    other = other_schedule(ready, kinds=(ready.kind,))
    moving = book(ready, 9)
    plain = book(ready, 10)
    with ready.as_user(ready.a.reception) as actor, capture_events() as events:
        moved = service().reschedule(
            actor=actor,
            appointment_id=moving.sysid,
            schedule_id=other.sysid,
            starts_at=at(ready, 9),
            expected_revision=moving.revision,
        )
        service().cancel(actor=actor, appointment_id=plain.sysid, reason="clinic", expected_revision=plain.revision)
    cancelled = {event.record_sysid: event for event in events_of(events, "cancelled")}
    assert cancelled[moving.sysid].version == 2
    data = cancelled[moving.sysid].data
    assert (data["cancel_reason"], data["cancelled_via"], data["rescheduled_to"]) == (
        "rescheduled",
        "staff",
        str(moved.sysid),
    )
    assert (cancelled[plain.sysid].data["cancel_reason"], cancelled[plain.sysid].data["rescheduled_to"]) == (
        "clinic",
        "",
    )
    # A consumer of version 1 reads the same fields it always read.
    assert {"code", "schedule", "patient", "starts_at", "status"} <= set(cancelled[plain.sysid].data)


# ------------------------------------------------------------------ the waitlist offer (#298)


def offer_on(ready, schedule=None, enabled=True):
    schedule = schedule or ready.schedule
    with ready.as_user(ready.a.reception) as actor:
        current = service().schedule(actor=actor, schedule_id=schedule.sysid)
        return service().set_online_booking(
            actor=actor,
            schedule_id=schedule.sysid,
            enabled=current.online_booking,
            offer_waitlist=enabled,
            expected_revision=current.revision,
        )


def cancelled_slot(ready, hour=9):
    appointment = book(ready, hour, key=f"slot-{hour}")
    with ready.as_user(ready.a.reception) as actor:
        service().cancel(
            actor=actor, appointment_id=appointment.sysid, reason="patient", expected_revision=appointment.revision
        )
    return appointment


def test_the_offer_needs_the_reception_to_turn_it_on(ready):
    """Negative: off by default (invariant 6), the candidates and the booking are refused."""
    slot = cancelled_slot(ready)
    entry = wait(ready, "w1", patient=new_patient(ready, full_name="Quem Espera"))
    with ready.as_system() as actor:
        with pytest.raises(Conflict) as error:
            service().waitlist_offer_candidates(actor=actor, appointment_id=slot.sysid)
        assert error.value.code == "offer_disabled"
        with pytest.raises(Conflict) as error:
            service().book_from_waitlist_by_patient(
                actor=actor, entry_id=entry.sysid, schedule_id=ready.schedule.sysid, starts_at=slot.starts_at
            )
        assert error.value.code == "offer_disabled"
    assert offer_on(ready).offer_waitlist is True


def test_the_first_who_accepts_takes_the_time(ready):
    """Acceptance: candidates in the list's order; one books, the second gets ``slot_taken``."""
    offer_on(ready)
    slot = cancelled_slot(ready)
    first_patient = new_patient(ready, full_name="Primeira da Fila")
    second_patient = new_patient(ready, full_name="Segunda da Fila")
    first = wait(ready, "w1", patient=first_patient)
    second = wait(ready, "w2", patient=second_patient, schedule=ready.schedule)
    with ready.as_system() as actor:
        offers = service().waitlist_offer_candidates(actor=actor, appointment_id=slot.sysid)
        assert [offer.entry_id for offer in offers] == [first.sysid, second.sysid]
        assert (offers[0].starts_at, offers[0].ends_at) == (slot.starts_at, slot.ends_at)
        with capture_events() as events:
            booked = service().book_from_waitlist_by_patient(
                actor=actor, entry_id=second.sysid, schedule_id=ready.schedule.sysid, starts_at=slot.starts_at
            )
        again = service().book_from_waitlist_by_patient(
            actor=actor, entry_id=second.sysid, schedule_id=ready.schedule.sysid, starts_at=slot.starts_at
        )
        with pytest.raises(Conflict) as error:
            service().book_from_waitlist_by_patient(
                actor=actor, entry_id=first.sysid, schedule_id=ready.schedule.sysid, starts_at=slot.starts_at
            )
        assert error.value.code == "slot_taken"
        assert service().waitlist_offer_candidates(actor=actor, appointment_id=slot.sysid) == ()
    assert again.sysid == booked.sysid
    assert (booked.patient_id, booked.starts_at, booked.status) == (second_patient.sysid, slot.starts_at, "scheduled")
    assert [event.record_sysid for event in events_of(events, "booked")] == [booked.sysid]
    assert detail(ready, booked.sysid).booked_via == "patient_link"
    with ready.as_user(ready.a.reception) as actor:
        waiting = {row.sysid: row for row in service().waitlist(actor=actor).items}
        taken = service().waitlist(actor=actor, status="booked").items
    assert first.sysid in waiting
    assert [(row.sysid, row.booked_appointment_id) for row in taken] == [(second.sysid, booked.sysid)]
    # The entry already booked takes no other time.
    other_slot = cancelled_slot(ready, 10)
    with ready.as_system() as actor, pytest.raises(Conflict):
        service().book_from_waitlist_by_patient(
            actor=actor, entry_id=second.sysid, schedule_id=ready.schedule.sysid, starts_at=other_slot.starts_at
        )


def test_an_entry_expired_of_another_schedule_or_a_person_is_refused(ready, subtests):
    offer_on(ready)
    slot = cancelled_slot(ready)
    other = other_schedule(ready, kinds=(ready.kind,))
    elsewhere = wait(ready, "w-other", patient=new_patient(ready, full_name="Outra Agenda"), schedule=other)
    late = new_patient(ready, full_name="Vencida")
    with ready.as_user(ready.a.reception) as actor:
        # The entry waited until the Sunday before the time.
        expired = service().add_to_waitlist(
            actor=actor,
            patient_id=late.sysid,
            appointment_type_id=ready.kind.sysid,
            earliest_date=ready.monday - timedelta(days=7),
            latest_date=ready.monday - timedelta(days=1),
            idempotency_key="w-expired",
        )

    def accept(entry_id):
        with ready.as_system() as actor:
            return service().book_from_waitlist_by_patient(
                actor=actor, entry_id=entry_id, schedule_id=ready.schedule.sysid, starts_at=slot.starts_at
            )

    with subtests.test("another schedule"), pytest.raises(NotFound):
        accept(elsewhere.sysid)
    with subtests.test("expired"), pytest.raises(Conflict) as error:
        accept(expired.sysid)
    assert error.value.code == "expired"
    with subtests.test("a person"), ready.as_user(ready.a.reception) as actor, pytest.raises(Forbidden):
        service().waitlist_offer_candidates(actor=actor, appointment_id=slot.sysid)


# ------------------------------------------------------------------ returns (#299)


def test_a_return_asked_publishes_its_event_and_the_system_reads_it(ready, monkeypatch):
    """Acceptance: the event carries ids and the target date; the notice says whether it is booked."""
    monkeypatch.setattr("django.utils.timezone.now", lambda: at(ready, 9, 40))
    appointment = book(ready, 9)
    with ready.as_user(ready.a.reception) as actor:
        for name in ("check_in", "start", "complete"):
            current = service().appointment(actor=actor, appointment_id=appointment.sysid).appointment
            getattr(service(), name)(actor=actor, appointment_id=appointment.sysid, expected_revision=current.revision)
    with ready.as_user(ready.a.doctor) as actor, capture_events() as events:
        request = service().request_return(
            actor=actor, appointment_id=appointment.sysid, days=30, note="Trazer exames", idempotency_key="r1"
        )
    [event] = [event for event in events if event.event_type == "med_scheduling.return_requested"]
    assert dict(event.data) == {
        "schedule": str(ready.schedule.sysid),
        "origin": str(appointment.sysid),
        "patient": str(ready.patient.sysid),
        "appointment_type": str(ready.kind.sysid),
        "target_date": (ready.monday + timedelta(days=30)).isoformat(),
        "status": "open",
    }
    with ready.as_system() as actor:
        notice = service().return_notice(actor=actor, request_id=request.sysid)
    assert (notice.target_date, notice.status, notice.has_appointment) == (
        ready.monday + timedelta(days=30),
        "open",
        False,
    )
    assert "Trazer" not in repr(notice)
    book(ready, 10, key="next-one")
    with ready.as_system() as actor:
        assert service().return_notice(actor=actor, request_id=request.sysid).has_appointment is True
    with ready.as_user(ready.a.reception) as actor:
        service().dismiss_return(actor=actor, request_id=request.sysid, reason="Paciente avisou", expected_revision=1)
    with ready.as_system() as actor:
        assert service().return_notice(actor=actor, request_id=request.sysid).status == "dismissed"
    with ready.as_system(ready.b.organization) as actor, pytest.raises(NotFound):
        service().return_notice(actor=actor, request_id=request.sysid)


# ------------------------------------------------------------------ inactive patients (#301)


def test_inactive_patients_by_the_last_appointment_attended(ready):
    """Acceptance: only ids; the patient with an appointment to come and a restricted one are out."""
    from applications.med_patients.service_api import PatientService

    away = ready.patient
    coming_back = new_patient(ready, full_name="Volta Logo")
    restricted = new_patient(ready, full_name="Restrita")
    for hour, patient in ((8, away), (9, coming_back), (10, restricted)):
        appointment = book(ready, hour, key=f"past-{hour}", patient_id=patient.sysid)
        with ready.as_user(ready.a.reception) as actor, on_the_day(at(ready, 11, 30)):
            for name in ("check_in", "start", "complete"):
                current = service().appointment(actor=actor, appointment_id=appointment.sysid).appointment
                getattr(service(), name)(
                    actor=actor, appointment_id=appointment.sysid, expected_revision=current.revision
                )
    with ready.as_user(ready.a.admin) as admin:
        PatientService().restrict_processing(
            actor=admin, patient_id=restricted.sysid, restricted=True, expected_revision=1
        )
    later = ready.monday + timedelta(days=28)
    with ready.as_user(ready.a.reception) as actor:
        service().book(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            patient_id=coming_back.sysid,
            appointment_type_id=ready.kind.sysid,
            starts_at=at(ready, 9, day=later + timedelta(days=7)),
            idempotency_key="coming-back",
        )
    with ready.as_system() as actor, on_the_day(at(ready, 12, day=later)):
        assert service().inactive_patients(actor=actor, since=ready.monday).items == ()
        assert service().inactive_patients(actor=actor, since=later).items == (away.sysid,)
    with ready.as_system(ready.b.organization) as actor, on_the_day(at(ready, 12, day=later)):
        assert service().inactive_patients(actor=actor, since=later).items == ()
    with ready.as_user(ready.a.admin) as admin, pytest.raises(Forbidden):
        service().inactive_patients(actor=admin, since=date(2027, 1, 1))


def test_the_notice_names_the_professional_of_the_schedule(ready):
    """#433: the apps that share by who saw the patient read the professional of the appointment."""
    appointment = book(ready, 9, key="professional")
    with ready.as_system() as system:
        notice = SchedulingService().appointment_notice(actor=system, appointment_id=appointment.sysid)
    assert notice.professional_id == ready.doctor.sysid
