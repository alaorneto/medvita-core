"""The booking and the move a patient chose in a conversation with the clinic (#439), as the app calls them.

``clinic.as_system`` is the context of the app's job: ``actor=None`` in the organization's tenant,
once the app identified the patient (by the phone that wrote).
"""

import pytest

from skeleton.service_api import Conflict, Forbidden, NotFound
from skeleton.testing.events import capture_events

from ..service_api import SchedulingService
from .booking import at, book, prepare
from .helpers import as_admin, new_patient


@pytest.fixture
def ready(clinic):
    prepared = prepare(clinic)
    service = SchedulingService()
    with as_admin(clinic) as admin:
        service.update_appointment_type(
            actor=admin,
            type_id=prepared.kind.sysid,
            changes=(("online_booking", True),),
            expected_revision=prepared.kind.revision,
        )
    with clinic.as_user(clinic.a.reception) as actor:
        schedule = service.schedule(actor=actor, schedule_id=prepared.schedule.sysid)
        service.set_online_booking(
            actor=actor,
            schedule_id=schedule.sysid,
            enabled=True,
            min_notice_hours=0,
            horizon_days=60,
            expected_revision=schedule.revision,
        )
    return prepared


def service():
    return SchedulingService()


def slots(ready):
    with ready.as_system() as actor:
        found = service().public_slots(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            appointment_type_id=ready.kind.sysid,
            start_date=ready.monday,
            end_date=ready.monday,
        )
    return [slot.starts_at for slot in found]


def book_by_patient(ready, hour, *, key="conversation", patient=None, minute=0):
    with ready.as_system() as actor:
        return service().book_by_patient(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            appointment_type_id=ready.kind.sysid,
            patient_id=(patient or ready.patient).sysid,
            starts_at=at(ready, hour, minute),
            idempotency_key=key,
        )


def move(ready, appointment, hour, *, expected=None, patient=None):
    with ready.as_system() as actor:
        return service().reschedule_by_patient(
            actor=actor,
            appointment_id=appointment.sysid,
            patient_id=(patient or ready.patient).sysid,
            starts_at=at(ready, hour),
            expected_starts_at=expected or appointment.starts_at,
        )


def test_the_system_sees_the_published_slots_and_books_one(ready):
    with ready.as_system() as actor:
        (published,) = service().public_schedules(actor=actor)
    assert published.sysid == ready.schedule.sysid and [kind.sysid for kind in published.types] == [ready.kind.sysid]
    assert at(ready, 9) in slots(ready) and len(slots(ready)) == 8
    with capture_events() as events:
        booked = book_by_patient(ready, 9)
    assert (booked.status, booked.booked_online, booked.patient_id) == ("scheduled", True, ready.patient.sysid)
    assert [item.event_type for item in events].count("med_scheduling.appointment_booked") == 1
    assert book_by_patient(ready, 9).sysid == booked.sysid  # The same key, the same appointment.
    with pytest.raises(NotFound):  # The same key for another patient.
        book_by_patient(ready, 9, patient=new_patient(ready, full_name="Outro Paciente"))
    assert at(ready, 9) not in slots(ready)
    with pytest.raises(Conflict) as taken:
        book_by_patient(ready, 9, key="again")
    assert taken.value.code == "slot_unavailable"
    with ready.as_system() as actor:
        (listed,) = service().patient_appointments(actor=actor, patient_id=ready.patient.sysid)
    assert (listed.sysid, listed.appointment_type_id) == (booked.sysid, ready.kind.sysid)


def test_the_person_and_the_inactive_patient_are_refused(ready):
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Forbidden):
            service().book_by_patient(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                appointment_type_id=ready.kind.sysid,
                patient_id=ready.patient.sysid,
                starts_at=at(ready, 9),
                idempotency_key="person",
            )
        with pytest.raises(Forbidden):
            service().patient_appointments(actor=actor, patient_id=ready.patient.sysid)
    with ready.as_system(ready.org_b) as actor:
        with pytest.raises(Conflict) as elsewhere:  # Another organization's patient.
            service().book_by_patient(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                appointment_type_id=ready.kind.sysid,
                patient_id=ready.patient.sysid,
                starts_at=at(ready, 9),
                idempotency_key="other",
            )
    assert elsewhere.value.code == "patient_inactive"
    with ready.as_user(ready.a.reception) as actor:
        schedule = service().schedule(actor=actor, schedule_id=ready.schedule.sysid)
        service().set_online_booking(
            actor=actor,
            schedule_id=schedule.sysid,
            enabled=False,
            min_notice_hours=0,
            horizon_days=60,
            expected_revision=schedule.revision,
        )
    with pytest.raises(NotFound):  # Not published any more.
        book_by_patient(ready, 10, key="unpublished")


def test_the_patient_moves_an_appointment_to_an_offered_slot(ready):
    booked = book(ready, 9)
    other = new_patient(ready, full_name="Outro Paciente")
    with pytest.raises(NotFound):
        move(ready, booked, 10, patient=other)
    with capture_events() as events:
        moved = move(ready, booked, 10)
    assert (moved.sysid, moved.starts_at, moved.status) == (booked.sysid, at(ready, 10), "scheduled")
    assert [item.event_type for item in events].count("med_scheduling.appointment_rescheduled") == 1
    assert move(ready, booked, 10, expected=at(ready, 9)).starts_at == at(ready, 10)  # The same choice again.
    with ready.as_user(ready.a.reception) as actor:
        found = service().appointment(actor=actor, appointment_id=booked.sysid)
    assert [line.from_starts_at for line in found.moves] == [at(ready, 9)]
    with pytest.raises(Conflict) as stale:  # Chosen over the time it had before.
        move(ready, booked, 11, expected=at(ready, 9))
    assert stale.value.code == "stale"
    book(ready, 11, key="taken", patient_id=other.sysid)
    with pytest.raises(Conflict) as taken:
        move(ready, moved, 11)
    assert taken.value.code == "slot_unavailable"
    with ready.as_user(ready.a.reception) as actor:
        current = service().appointment(actor=actor, appointment_id=booked.sysid).appointment
        service().cancel(actor=actor, appointment_id=booked.sysid, reason="patient", expected_revision=current.revision)
    with pytest.raises(Conflict) as cancelled:
        move(ready, moved, 8)
    assert cancelled.value.code == "invalid_transition"
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Forbidden):
            service().reschedule_by_patient(
                actor=actor,
                appointment_id=booked.sysid,
                patient_id=ready.patient.sysid,
                starts_at=at(ready, 8),
                expected_starts_at=at(ready, 10),
            )
