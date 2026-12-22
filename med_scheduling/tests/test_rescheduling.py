"""Who needs another time (#462): blocking knowing who is booked, the list "A remarcar" and the notice of the new time."""

from datetime import timedelta

import pytest

from applications.med_patients.service_api import PatientService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.service_api.notifications import NotificationService
from skeleton.testing.jobs import run_pending_jobs

from ..service_api import RowMark, SchedulingService, register_row_marks
from .booking import at, book, prepare, second_schedule
from .helpers import as_admin, new_patient

PURPOSE = "med_patients.contact"


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def service():
    return SchedulingService()


def look(ready, start=9, end=12, *, schedules=None, user=None):
    with ready.as_user(user or ready.a.reception) as actor:
        return service().period_bookings(
            actor=actor,
            schedule_ids=schedules or (ready.schedule.sysid,),
            starts_at=at(ready, start),
            ends_at=at(ready, end),
        )


def block(ready, token, start=9, end=12, *, schedules=None, user=None, key="block", **extra):
    with ready.as_user(user or ready.a.reception) as actor:
        return service().block_schedules(
            actor=actor,
            schedule_ids=schedules or (ready.schedule.sysid,),
            starts_at=at(ready, start),
            ends_at=at(ready, end),
            reason=extra.pop("reason", "meeting"),
            seen_token=token,
            idempotency_key=key,
            **extra,
        )


def blocks(ready, actor):
    return service().blocks(actor=actor, schedule_id=ready.schedule.sysid, start=at(ready, 0), end=at(ready, 23))


def rescheduling(ready, user=None, **extra):
    with ready.as_user(user or ready.a.reception) as actor:
        return service().rescheduling(actor=actor, **extra)


# ------------------------------------------------------------------------------------- blocking


def test_a_block_says_who_is_booked_and_takes_them_to_the_list(ready):
    bruno = second_schedule(ready)
    book(ready, 8)
    inside = book(ready, 9)
    other = book(ready, 10, key="other", schedule_id=bruno.sysid)
    schedules = (ready.schedule.sysid, bruno.sysid)
    seen = look(ready, schedules=schedules)
    assert [item.sysid for item in seen.appointments] == [inside.sysid, other.sysid] and seen.total == 2
    done = block(ready, seen.token, schedules=schedules)
    assert (len(done.blocks), done.to_reschedule, done.asked) == (2, 2, False)
    # The same key again blocks nothing twice, whatever the set of patients is by then.
    assert [item.sysid for item in block(ready, "", schedules=schedules).blocks] == [item.sysid for item in done.blocks]
    found = rescheduling(ready)
    assert [(item.appointment.sysid, item.reason, item.contact) for item in found] == [
        (inside.sysid, "block", ""),
        (other.sysid, "block", ""),
    ]
    assert found[0].block.schedule_id == ready.schedule.sysid and found[0].block.created_by_id == ready.a.reception.pk
    assert [item.appointment.sysid for item in rescheduling(ready, schedule_id=bruno.sysid)] == [other.sysid]
    with ready.as_user(ready.a.reception) as actor:
        for item in done.blocks:
            service().remove_block(actor=actor, block_id=item.sysid, expected_revision=item.revision)
    assert rescheduling(ready) == ()


def test_a_booking_made_after_the_list_was_shown_refuses_the_block(ready):
    seen = look(ready)
    assert (seen.appointments, seen.total) == ((), 0)
    book(ready, 10)
    with pytest.raises(Conflict) as stale:
        block(ready, seen.token)
    assert stale.value.code == "bookings_changed"
    with ready.as_user(ready.a.reception) as actor:
        assert blocks(ready, actor) == ()
    assert block(ready, look(ready).token).to_reschedule == 1


def test_who_does_not_book_in_a_schedule_blocks_none_of_them(ready, subtests):
    bruno = second_schedule(ready)
    both = (ready.schedule.sysid, bruno.sysid)
    # The doctor books in her schedule and only reads the other one.
    with pytest.raises((Forbidden, NotFound)):
        look(ready, schedules=both, user=ready.a.doctor)
    with pytest.raises((Forbidden, NotFound)):
        block(ready, look(ready, schedules=both).token, schedules=both, user=ready.a.doctor)
    with ready.as_user(ready.b.reception, ready.org_b) as actor, pytest.raises(NotFound):
        service().period_bookings(actor=actor, schedule_ids=both, starts_at=at(ready, 9), ends_at=at(ready, 10))
    with ready.as_user(ready.a.reception) as actor:
        assert blocks(ready, actor) == ()
        for schedules, end in (((), 10), (both, 8), (both[:1], 9 + 24 * 500)):
            with subtests.test(schedules=len(schedules), end=end), pytest.raises(InvalidInput):
                service().period_bookings(
                    actor=actor,
                    schedule_ids=schedules,
                    starts_at=at(ready, 9),
                    ends_at=at(ready, 0) + timedelta(hours=end),
                )
        with pytest.raises(InvalidInput):
            service().block_schedules(
                actor=actor,
                schedule_ids=both,
                starts_at=at(ready, 9),
                ends_at=at(ready, 10),
                reason="nap",
                seen_token="",
                idempotency_key="k",
            )


def test_asking_to_reschedule_tells_who_books_without_naming_a_patient(ready):
    book(ready, 9)
    with as_admin(ready) as admin:
        seen = service().period_bookings(
            actor=admin, schedule_ids=(ready.schedule.sysid,), starts_at=at(ready, 9), ends_at=at(ready, 12)
        )
        done = service().block_schedules(
            actor=admin,
            schedule_ids=(ready.schedule.sysid,),
            starts_at=at(ready, 9),
            ends_at=at(ready, 12),
            reason="vacation",
            note="motivo reservado",
            seen_token=seen.token,
            ask_to_reschedule=True,
            idempotency_key="ask",
        )
    assert done.asked
    run_pending_jobs()
    with ready.as_user(ready.a.reception) as actor:
        [notice] = [
            item
            for item in NotificationService().inbox(actor=actor).items
            if item.type_code == "med_scheduling.reschedule_requested"
        ]
        assert "Agenda da Dra. Ana" in repr(notice) and "Maria" not in repr(notice)
        assert "motivo reservado" not in repr(notice)


# ---------------------------------------------------------------------------- the list "A remarcar"


def test_the_patients_of_who_left_the_clinic_need_another_time(ready):
    moved = book(ready, 9)
    assert rescheduling(ready) == ()
    with as_admin(ready) as admin:
        doctor = service().professional(actor=admin, professional_id=ready.doctor.sysid)
        service().set_professional_active(
            actor=admin, professional_id=doctor.sysid, active=False, expected_revision=doctor.revision
        )
    [found] = rescheduling(ready)
    assert (found.appointment.sysid, found.reason, found.block) == (moved.sysid, "professional", None)
    assert found.professional_id == ready.doctor.sysid


def test_the_list_is_of_who_books_in_the_schedule(ready):
    book(ready, 9)
    block(ready, look(ready).token)
    assert len(rescheduling(ready)) == 1
    assert rescheduling(ready, user=ready.a.finance) == ()
    with ready.as_user(ready.b.reception, ready.org_b) as actor:
        assert service().rescheduling(actor=actor) == ()
        assert service().rescheduling(actor=actor, schedule_id=ready.schedule.sysid) == ()
    with ready.as_user(ready.a.reception) as actor, pytest.raises(InvalidInput):
        service().rescheduling(actor=actor, limit=201)


def test_the_mark_of_who_was_told(ready):
    row = book(ready, 9)

    def mark(outcome, revision, user=ready.a.reception):
        with ready.as_user(user) as actor:
            return service().mark_contact(
                actor=actor, appointment_id=row.sysid, outcome=outcome, expected_revision=revision
            )

    # A call from before the block was about something else: it does not count as told.
    early = mark("told", row.revision)
    block(ready, look(ready).token)
    assert (rescheduling(ready)[0].contact, rescheduling(ready)[0].contacted_at) == ("", None)
    missed = mark("no_answer", early.revision)
    assert rescheduling(ready)[0].contact == "no_answer"
    told = mark("told", missed.revision)
    assert rescheduling(ready)[0].contact == "told" and rescheduling(ready)[0].contacted_at is not None
    with pytest.raises(Conflict) as stale:
        mark("", missed.revision)
    assert stale.value.code == "stale_revision"
    with pytest.raises(InvalidInput):
        mark("maybe", told.revision)
    with pytest.raises((Forbidden, NotFound)):
        mark("told", told.revision, user=ready.a.finance)
    with ready.as_user(ready.b.reception, ready.org_b) as actor, pytest.raises(NotFound):
        service().mark_contact(actor=actor, appointment_id=row.sysid, outcome="told", expected_revision=told.revision)
    cleared = mark("", told.revision)
    assert rescheduling(ready)[0].contact == ""
    # Told and moved: the new time takes the mark away with the row of the list.
    told = mark("told", cleared.revision)
    with ready.as_user(ready.a.reception) as actor:
        moved = service().reschedule(
            actor=actor, appointment_id=row.sysid, starts_at=at(ready, 8), expected_revision=told.revision
        )
        assert service().rescheduling(actor=actor) == ()
        cancelled = service().cancel(
            actor=actor, appointment_id=row.sysid, reason="patient", expected_revision=moved.revision
        )
    with pytest.raises(Conflict) as over:
        mark("told", cancelled.revision)
    assert over.value.code == "invalid_transition"


# ------------------------------------------------------------------------- the notice of the new time


def reachable(ready):
    patient = new_patient(ready, full_name="Rita Avisada", email="rita@example.test", contact_preference="email")
    with ready.as_user(ready.a.reception) as actor:
        PatientService().grant_consent(
            actor=actor, patient_id=patient.sysid, purpose=PURPOSE, collected_via="paper", idempotency_key="consent"
        )
    return patient


def test_the_patient_is_told_the_new_time_by_a_job_and_only_with_consent(ready, mailoutbox):
    told = book(ready, 9, patient_id=reachable(ready).sysid)
    silent = book(ready, 10)
    with ready.as_user(ready.a.reception) as actor:
        for row, hour in ((told, 11), (silent, 8)):
            service().reschedule(
                actor=actor,
                appointment_id=row.sysid,
                starts_at=at(ready, hour),
                expected_revision=row.revision,
                notify_patient=True,
            )
        # Nothing leaves while the page waits.
        assert not mailoutbox
        with pytest.raises(InvalidInput):
            service().reschedule(
                actor=actor,
                appointment_id=told.sysid,
                starts_at=at(ready, 11),
                expected_revision=told.revision + 1,
                notify_patient="sim",
            )
    run_pending_jobs()
    [message] = mailoutbox
    assert message.to == ["rita@example.test"]
    assert "às 11:00" in message.body and f"{ready.monday:%d/%m/%Y}" in message.body
    assert "Dra. Ana" not in message.body and "Consulta" not in message.body.replace("sua consulta", "")


def test_an_appointment_cancelled_before_the_job_says_nothing(ready, mailoutbox):
    row = book(ready, 9, patient_id=reachable(ready).sysid)
    with ready.as_user(ready.a.reception) as actor:
        moved = service().reschedule(
            actor=actor,
            appointment_id=row.sysid,
            starts_at=at(ready, 11),
            expected_revision=row.revision,
            notify_patient=True,
        )
        service().cancel(actor=actor, appointment_id=row.sysid, reason="patient", expected_revision=moved.revision)
    run_pending_jobs()
    assert not mailoutbox


# ---------------------------------------------------------------- what other apps say of the rows


@pytest.fixture
def marks():
    from .. import extension

    before = dict(extension.ROW_MARKS)
    extension.ROW_MARKS.clear()
    yield extension.add_row_marks
    extension.ROW_MARKS.clear()
    extension.ROW_MARKS.update(before)


def test_the_marks_of_the_rows_are_asked_once_and_only_for_what_the_actor_reads(ready, marks, caplog):
    first, second = book(ready, 9), book(ready, 10)
    asked = []

    def paid(*, actor, ids):
        asked.append(ids)
        return {first.sysid: RowMark("payment", "Falta pagar", "warning", "R$ 10,00"), "outro": RowMark("info", "x")}

    def broken(*, actor, ids):
        raise RuntimeError("segredo")

    def refused(*, actor, ids):
        raise Forbidden("nope")

    for code, provider in (("med_scheduling.paid", paid), ("med_scheduling.b", broken), ("med_scheduling.c", refused)):
        marks(code, provider, "appointment", None)
    ids = (first.sysid, second.sysid)
    with ready.as_user(ready.a.reception) as actor:
        found = service().row_marks(actor=actor, rows="appointment", ids=ids)
        assert [(item.row_id, item.kind, item.text, item.detail) for item in found] == [
            (first.sysid, "payment", "Falta pagar", "R$ 10,00")
        ]
        assert service().row_marks(actor=actor, rows="waitlist", ids=ids) == ()
        with pytest.raises(InvalidInput):
            service().row_marks(actor=actor, rows="patients", ids=ids)
    assert asked == [ids]
    assert "segredo" not in caplog.text
    with ready.as_user(ready.b.reception, ready.org_b) as actor:
        assert service().row_marks(actor=actor, rows="appointment", ids=ids) == ()
    assert asked == [ids]


def test_a_mark_is_registered_by_its_own_app(marks):
    with pytest.raises(ValueError):
        RowMark("clinical", "x")
    with pytest.raises(ValueError):
        register_row_marks("sem_ponto", lambda **kwargs: {})
    with pytest.raises(ValueError):
        marks("med_finance.paid", lambda **kwargs: {}, "appointment", "med_records")
    with pytest.raises(ValueError):
        marks("med_finance.paid", lambda **kwargs: {}, "patients", "med_finance")


def test_the_actions_of_a_list_are_the_ones_of_each_appointment(ready):
    rows = [book(ready, hour) for hour in (8, 9, 10)]
    ids = tuple(row.sysid for row in rows)
    with ready.as_user(ready.a.reception) as actor:
        found = service().actions_by_appointment(actor=actor, appointment_ids=ids)
        assert [item.appointment_id for item in found] == list(ids)
        for item in found:
            assert item.actions == service().appointment_actions(actor=actor, appointment_id=item.appointment_id)
        assert service().actions_by_appointment(actor=actor, appointment_ids=()) == ()
        with pytest.raises(InvalidInput):
            service().actions_by_appointment(actor=actor, appointment_ids=list(ids))
    with ready.as_user(ready.b.reception, ready.org_b) as actor:
        assert service().actions_by_appointment(actor=actor, appointment_ids=ids) == ()
