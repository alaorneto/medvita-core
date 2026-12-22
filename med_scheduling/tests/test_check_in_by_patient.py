"""The arrival the patient registers at a link or a kiosk (#437), as the app that owns them calls it.

``clinic.as_system`` is the context of the public link's handler: ``actor=None`` in the
organization's tenant, once the app checked the patient.
"""

from datetime import timedelta

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.service_api.notifications import NotificationService
from skeleton.testing.events import capture_events
from skeleton.testing.jobs import run_pending_jobs

from ..service_api import SchedulingService
from .booking import at, book, prepare
from .helpers import new_patient, on_the_day
from .test_walk_in import AFTERNOON, grid, walk_in


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def service():
    return SchedulingService()


def detail(ready, appointment_id):
    with ready.as_user(ready.a.reception) as actor:
        return service().appointment(actor=actor, appointment_id=appointment_id)


def state(ready, appointment_id):
    return detail(ready, appointment_id).appointment.status


def check_in(ready, moment, organization=None, **target):
    with ready.as_system(organization) as actor, on_the_day(moment):
        return service().check_in_by_patient(actor=actor, **target)


def test_the_patient_arrives_by_the_appointment_once_and_the_professional_is_told(ready, monkeypatch):
    """Acceptance: the arrival of ``check_in``, its event and its notice; a second use changes nothing."""
    appointment = book(ready, 9)
    with capture_events() as events:
        notice = check_in(ready, at(ready, 8, 50), appointment_id=appointment.sysid)
        again = check_in(ready, at(ready, 8, 52), appointment_id=appointment.sysid)
    assert notice.status == again.status == "arrived"
    arrived = [event for event in events if event.event_type == "med_scheduling.appointment_arrived"]
    assert len(arrived) == 1 and "Maria" not in str(arrived[0].data)
    found = detail(ready, appointment.sysid)
    assert found.appointment.status == "arrived" and found.arrived_at == at(ready, 8, 50)
    monkeypatch.setattr("django.utils.timezone.now", lambda: at(ready, 8, 53))
    run_pending_jobs()
    with ready.as_user(ready.a.doctor) as actor:
        inbox = NotificationService().inbox(actor=actor).items
    assert [item.type_code for item in inbox] == ["med_scheduling.patient_arrived"]


def test_by_the_patient_the_appointment_of_the_day_that_has_not_ended(ready):
    missed = book(ready, 8, key="missed")
    coming = book(ready, 11, key="coming")
    other = new_patient(ready, full_name="Outro Paciente")
    book(ready, 10, key="other", patient_id=other.sysid)
    notice = check_in(ready, at(ready, 10, 40), patient_id=ready.patient.sysid)
    assert notice.appointment_id == coming.sysid and state(ready, missed.sysid) == "scheduled"
    # Identified again, the patient gets the arrival already registered... of the one still waiting.
    late = check_in(ready, at(ready, 11, 45), patient_id=ready.patient.sysid)
    assert late.appointment_id == missed.sysid and late.status == "arrived"
    assert check_in(ready, at(ready, 11, 46), patient_id=ready.patient.sysid).status == "arrived"
    # No appointment of the day: None, without saying why.
    nobody = new_patient(ready, full_name="Sem Consulta")
    assert check_in(ready, at(ready, 9), patient_id=nobody.sysid) is None
    assert check_in(ready, at(ready, 9, day=ready.monday + timedelta(days=1)), patient_id=other.sysid) is None


def test_a_walk_in_arrival_takes_the_next_number_of_the_session(ready):
    grid(ready, walk_in(), AFTERNOON)
    first = book(ready, 9, key="first", mode="walk_in")
    second = book(ready, 9, key="second", mode="walk_in", patient_id=new_patient(ready, full_name="Segundo").sysid)
    with ready.as_system() as actor:
        assert service().appointment_notice(actor=actor, appointment_id=first.sysid).arrival_number is None
    told = (
        check_in(ready, at(ready, 8, 30), appointment_id=second.sysid).arrival_number,
        check_in(ready, at(ready, 8, 31), patient_id=ready.patient.sysid).arrival_number,
    )
    numbers = (
        detail(ready, second.sysid).appointment.arrival_number,
        detail(ready, first.sysid).appointment.arrival_number,
    )
    assert numbers == told == (1, 2)  # The page of the arrival says by which number the patient is called.


def test_what_the_patient_cannot_arrive_for(ready, subtests):
    appointment = book(ready, 9)
    with subtests.test("another day"), pytest.raises(Conflict) as error:
        check_in(ready, at(ready, 9) - timedelta(days=1), appointment_id=appointment.sysid)
    assert error.value.code == "not_today"
    cancelled = book(ready, 10, key="cancelled")
    with ready.as_user(ready.a.reception) as actor:
        service().cancel(
            actor=actor, appointment_id=cancelled.sysid, reason="clinic", expected_revision=cancelled.revision
        )
    with subtests.test("cancelled"), pytest.raises(Conflict) as error:
        check_in(ready, at(ready, 9, 50), appointment_id=cancelled.sysid)
    assert error.value.code == "invalid_transition"
    with subtests.test("another patient's appointment"), pytest.raises(NotFound):
        other = new_patient(ready, full_name="Outra Pessoa")
        check_in(ready, at(ready, 8, 50), appointment_id=appointment.sysid, patient_id=other.sysid)
    with subtests.test("neither"), pytest.raises(InvalidInput):
        check_in(ready, at(ready, 8, 50))
    with subtests.test("another organization"), pytest.raises(NotFound):
        check_in(ready, at(ready, 8, 50), ready.b.organization, appointment_id=appointment.sysid)
    assert check_in(ready, at(ready, 8, 50), ready.b.organization, patient_id=ready.patient.sysid) is None
    with subtests.test("a person"), ready.as_user(ready.a.reception) as actor, pytest.raises(Forbidden):
        service().check_in_by_patient(actor=actor, appointment_id=appointment.sysid)
    assert state(ready, appointment.sysid) == "scheduled"
