"""Appointments by id in one read (#310), with the reading of each schedule."""

from uuid import uuid4

import pytest

from skeleton.service_api import InvalidInput
from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

from ..service_api import SchedulingService
from .booking import book, prepare, second_schedule


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def service():
    return SchedulingService()


def test_appointments_by_id_gives_what_appointment_gives_for_each(ready, subtests):
    first, later = book(ready, 9), book(ready, 10)
    other = second_schedule(ready)
    elsewhere = book(ready, 9, schedule_id=other.sysid, key="elsewhere")

    def found(user, ids, organization=None):
        with ready.as_user(user, organization) as actor:
            return service().appointments_by_id(actor=actor, appointment_ids=ids)

    with subtests.test("authorized: the DTO of appointment, once each, in the order asked"):
        got = found(ready.a.reception, (later.sysid, uuid4(), first.sysid, later.sysid, elsewhere.sysid))
        with ready.as_user(ready.a.reception) as actor:
            alone = [
                service().appointment(actor=actor, appointment_id=pk).appointment
                for pk in (later.sysid, first.sysid, elsewhere.sysid)
            ]
        assert list(got) == alone
    with subtests.test("default deny: who reads no schedule gets nothing"):
        assert found(ready.a.finance, (first.sysid, elsewhere.sysid)) == ()
    with subtests.test("A/B: organization B gets nothing of A"):
        assert found(ready.b.admin, (first.sysid, elsewhere.sysid), ready.org_b) == ()
    with subtests.test("unreadable, missing and foreign are left out the same way"):
        assert found(ready.a.reception, (uuid4(),)) == found(ready.a.finance, (first.sysid,)) == ()
    with subtests.test("nothing asked"):
        assert found(ready.a.reception, ()) == ()
    with subtests.test("invalid input"):
        for bad in ([first.sysid], tuple(uuid4() for _ in range(51)), ("not-a-uuid",)):
            with pytest.raises(InvalidInput):
                found(ready.a.reception, bad)
    with subtests.test("app disabled"):
        assert_unavailable_when_disabled(
            ready.caller(
                lambda actor: service().appointments_by_id(actor=actor, appointment_ids=(first.sysid,)),
                ready.a.reception,
            ),
            disabled=lambda: ready.app_disabled("med_scheduling"),
        )
    with subtests.test("other actor"), ready.as_user(ready.a.reception):
        assert_rejects_other_actor(
            lambda: service().appointments_by_id(actor=ready.a.doctor, appointment_ids=(first.sysid,))
        )
