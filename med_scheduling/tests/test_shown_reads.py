"""What a page that only shows reads once per request (#480), and what a write never takes from there."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from skeleton.service_api import NotFound

from ..service_api import SchedulingService
from .booking import at, prepare


def reads_of(table, captured):
    """The queries that read a table itself, not the ones that only filter by it in a subquery."""
    wanted = f'FROM "med_scheduling_{table}"'
    return [query["sql"] for query in captured.captured_queries if wanted in query["sql"].split(" WHERE ")[0]]


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def shown(ready, actor):
    """What the reschedule page asks of a schedule for one stretch of days."""
    service, schedule = SchedulingService(), ready.schedule.sysid
    days = {"start_date": ready.monday, "end_date": ready.monday}
    kinds = service.schedule_types(actor=actor, schedule_id=schedule)
    slots = service.available_slots(
        actor=actor, schedule_id=schedule, appointment_type_id=kinds[0].appointment_type_id, **days
    )
    return kinds, slots, service.day_plan(actor=actor, schedule_id=schedule, **days)


def test_the_page_reads_the_schedule_and_its_grid_once(ready):
    with ready.as_user(ready.a.reception) as actor:
        with CaptureQueriesContext(connection) as captured:
            kinds, slots, plan = shown(ready, actor)
        assert kinds and slots and plan
        for table in ("schedule", "practice", "professional", "availabilityrule", "scheduleblock", "appointmenttype"):
            # The kinds of the practice and the one asked for are two reads of the same table.
            most = 2 if table == "appointmenttype" else 1
            assert len(reads_of(table, captured)) <= most, table
        with CaptureQueriesContext(connection) as again:
            assert shown(ready, actor)[0] == kinds
        assert not reads_of("schedule", again)


def test_a_write_ends_what_was_kept(ready):
    """A period closed in the same request is closed for the next read, and for the booking."""
    with ready.as_user(ready.a.reception) as actor:
        before = [slot.starts_at for slot in shown(ready, actor)[1]]
        assert at(ready, 9) in before
        SchedulingService().add_block(
            actor=actor, schedule_id=ready.schedule.sysid, starts_at=at(ready, 9), ends_at=at(ready, 10)
        )
        assert at(ready, 9) not in [slot.starts_at for slot in shown(ready, actor)[1]]


def test_who_does_not_read_the_schedule_reads_nothing_kept_by_another(ready):
    service, schedule = SchedulingService(), ready.schedule.sysid
    with ready.as_user(ready.a.reception) as actor:
        shown(ready, actor)
    with ready.as_user(ready.b.reception, ready.org_b) as stranger:
        for read in (
            lambda: service.schedule_types(actor=stranger, schedule_id=schedule),
            lambda: service.day_plan(
                actor=stranger, schedule_id=schedule, start_date=ready.monday, end_date=ready.monday
            ),
        ):
            with pytest.raises(NotFound):
                read()
