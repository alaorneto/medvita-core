"""The board of the day and the week read in batch (#309): the statements do not grow with schedules or days."""

from datetime import date, timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..service_api import AvailabilityRuleInput, SchedulingService
from .booking import at, prepare
from .helpers import as_admin

EVERY_DAY = tuple(AvailabilityRuleInput(weekday, 8 * 60, 12 * 60, date(2026, 1, 1)) for weekday in range(7))


def service():
    return SchedulingService()


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def statements(ready, name, *args, **query):
    """The SQL statements of a warm opening of a page (the first opening warms the caches of the process).

    The fewer of two measured openings: a per-process cache of the core with a 60 s life (instance
    identity, file location) may expire inside one of them on a slow runner, never inside both.
    """
    client = Client()
    client.force_login(ready.a.reception)
    path = reverse(f"med_scheduling:{name}", args=(ready.org_a.pk, *args))
    assert client.get(path, query).status_code == 200
    counts = []
    for _ in range(2):
        with CaptureQueriesContext(connection) as captured:
            response = client.get(path, query)
        assert response.status_code == 200
        counts.append(len(captured.captured_queries))
    return min(counts), response.content.decode()


def add_schedule(ready, number):
    """One more schedule on Mondays 08:00-12:00, with a block and an appointment on the Monday."""
    with as_admin(ready) as admin:
        doctor = service().register_professional(
            actor=admin, display_name=f"Dr. Extra {number}", idempotency_key=f"extra-{number}"
        )
        schedule = service().create_schedule(
            actor=admin,
            name=f"Agenda Extra {number:02d}",
            professional_id=doctor.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            idempotency_key=f"extra-{number}",
        )
    with ready.as_user(ready.a.reception) as actor:
        service().set_availability(
            actor=actor, schedule_id=schedule.sysid, rules=(EVERY_DAY[0],), expected_revision=schedule.revision
        )
        service().add_block(actor=actor, schedule_id=schedule.sysid, starts_at=at(ready, 11), ends_at=at(ready, 12))
        service().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            starts_at=at(ready, 9),
            idempotency_key=f"extra-{number}",
        )


def test_the_board_of_the_day_does_not_grow_with_the_schedules(ready):
    add_schedule(ready, 0)
    two, html = statements(ready, "day", date=ready.monday.isoformat())
    assert "Agenda Extra 00" in html
    for number in range(1, 9):
        add_schedule(ready, number)
    ten, html = statements(ready, "day", date=ready.monday.isoformat())
    assert all(f"Agenda Extra {number:02d}" in html for number in range(9))
    print(f"board of the day: {two} statements with 2 schedules, {ten} with 10")
    assert ten == two


def test_the_week_does_not_grow_with_the_days(ready):
    schedule = ready.schedule
    with ready.as_user(ready.a.reception) as actor:
        current = service().schedule(actor=actor, schedule_id=schedule.sysid)
        service().set_availability(
            actor=actor, schedule_id=schedule.sysid, rules=EVERY_DAY, expected_revision=current.revision
        )

    def book_on(offset):
        day = ready.monday + timedelta(days=offset)
        with ready.as_user(ready.a.reception) as actor:
            service().book(
                actor=actor,
                schedule_id=schedule.sysid,
                patient_id=ready.patient.sysid,
                appointment_type_id=ready.kind.sysid,
                starts_at=at(ready, 9, day=day),
                idempotency_key=f"week-{offset}",
            )

    book_on(0)
    one, _html = statements(ready, "week", schedule.sysid, start=ready.monday.isoformat())
    for offset in range(1, 7):
        book_on(offset)
    seven, html = statements(ready, "week", schedule.sysid, start=ready.monday.isoformat())
    assert html.count("Maria Paciente Secreta") == 7
    print(f"week: {one} statements with 1 day taken, {seven} with 7")
    assert seven == one


def test_days_is_day_for_each_date_and_follows_the_reading(ready, subtests):
    """#309: ``days`` gives what ``day``, ``day_plan`` and ``blocks`` give, date by date, with the same reading."""
    from datetime import datetime, time
    from uuid import uuid4

    from skeleton.service_api import InvalidInput
    from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

    from .booking import SP, book

    schedule = ready.schedule
    book(ready, 9)
    with ready.as_user(ready.a.reception) as actor:
        service().add_block(actor=actor, schedule_id=schedule.sysid, starts_at=at(ready, 11), ends_at=at(ready, 12))
    first, last = ready.monday - timedelta(days=1), ready.monday + timedelta(days=1)

    with subtests.test("each date as day, day_plan and blocks answer it"), ready.as_user(ready.a.reception) as actor:
        found = service().days(actor=actor, start_date=first, end_date=last)
        assert [agenda.day for agenda in found] == [first, ready.monday, last]
        for agenda in found:
            assert (agenda,) == service().day(actor=actor, date=agenda.day)
            assert agenda.periods == service().day_plan(
                actor=actor, schedule_id=schedule.sysid, start_date=agenda.day, end_date=agenda.day
            )
            start = datetime.combine(agenda.day, time(), tzinfo=SP)
            assert agenda.blocks == service().blocks(
                actor=actor, schedule_id=schedule.sysid, start=start, end=start + timedelta(days=1)
            )
        monday = found[1]
        assert len(monday.appointments) == 1 and len(monday.blocks) == 1 and len(monday.periods) == 1
    with subtests.test("default deny: who reads no schedule gets no agenda"), ready.as_user(ready.a.finance) as actor:
        assert service().days(actor=actor, start_date=first, end_date=last) == ()
    with subtests.test("A/B: organization B does not see A's schedule"):
        with ready.as_user(ready.b.admin, ready.org_b) as actor:
            found = service().days(actor=actor, start_date=first, end_date=last, schedule_ids=(schedule.sysid,))
            assert found == ()
    with subtests.test("invalid input"), ready.as_user(ready.a.reception) as actor:
        for bad in (
            {"start_date": last, "end_date": first},
            {"start_date": first, "end_date": first + timedelta(days=31)},
            {"start_date": "2026-01-01", "end_date": last},
            {"start_date": first, "end_date": last, "schedule_ids": tuple(uuid4() for _ in range(21))},
        ):
            with pytest.raises(InvalidInput):
                service().days(actor=actor, **bad)
    with subtests.test("app disabled"):
        assert_unavailable_when_disabled(
            ready.caller(lambda actor: service().days(actor=actor, start_date=first, end_date=last), ready.a.reception),
            disabled=lambda: ready.app_disabled("med_scheduling"),
        )
    with subtests.test("other actor"), ready.as_user(ready.a.reception):
        assert_rejects_other_actor(lambda: service().days(actor=ready.a.doctor, start_date=first, end_date=last))


def test_a_schedule_the_person_does_not_read_stays_out_of_the_board_and_the_week(ready):
    """#309, negative: the finance person reads no schedule here."""
    client = Client()
    client.force_login(ready.a.finance)
    board = client.get(reverse("med_scheduling:day", args=(ready.org_a.pk,)), {"date": ready.monday.isoformat()})
    assert "Agenda da Dra. Ana" not in board.content.decode()
    week = client.get(reverse("med_scheduling:week", args=(ready.org_a.pk, ready.schedule.sysid)))
    assert week.status_code == 404
