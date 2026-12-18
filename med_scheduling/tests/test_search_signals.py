"""Unit tests for scheduling search resolution (#392) and context signals (#393)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from skeleton.service_api import InvalidInput
from skeleton.system.search_providers import HitBadge, Signal
from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

from ..search import (
    APPOINTMENT_CONCEPT,
    SCHEDULE_CONCEPT,
    patient_day_signal,
    resolve_appointments,
    resolve_schedules,
)
from ..service_api import AvailabilityRuleInput, PatientDayInfo, SchedulingService
from .booking import book, prepare, second_schedule


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def service():
    return SchedulingService()


def test_patient_day_signal_cases_and_own_schedule_boost():
    zone = ZoneInfo("America/Sao_Paulo")
    pid = uuid4()
    at_1430 = datetime(2026, 12, 17, 17, 30, tzinfo=ZoneInfo("UTC"))  # 14:30 SP
    at_1410 = datetime(2026, 12, 17, 17, 10, tzinfo=ZoneInfo("UTC"))  # 14:10 SP
    at_0910 = datetime(2026, 12, 17, 12, 10, tzinfo=ZoneInfo("UTC"))  # 09:10 SP
    at_1812 = datetime(2026, 12, 18, 13, 0, tzinfo=ZoneInfo("UTC"))  # 18/12 10:00 SP

    assert patient_day_signal(PatientDayInfo(pid, "in_progress", at_1430, False), zone=zone) == Signal(
        HitBadge("Em atendimento", "brand"), 95
    )
    assert patient_day_signal(PatientDayInfo(pid, "in_progress", at_1430, True), zone=zone) == Signal(
        HitBadge("Em atendimento", "brand"), 98
    )
    assert patient_day_signal(PatientDayInfo(pid, "arrived", at_1410, False), zone=zone) == Signal(
        HitBadge("Aguardando desde 14:10", "warning"), 90
    )
    assert patient_day_signal(PatientDayInfo(pid, "today", at_1430, False), zone=zone) == Signal(
        HitBadge("Consulta hoje às 14:30", "neutral"), 80
    )
    assert patient_day_signal(PatientDayInfo(pid, "today", at_1430, True), zone=zone) == Signal(
        HitBadge("Consulta hoje às 14:30", "neutral"), 83
    )
    assert patient_day_signal(PatientDayInfo(pid, "completed", at_0910, False), zone=zone) == Signal(
        HitBadge("Atendido hoje às 09:10", "success"), 60
    )
    assert patient_day_signal(PatientDayInfo(pid, "no_show", None, False), zone=zone) == Signal(
        HitBadge("Faltou hoje", "danger"), 50
    )
    assert patient_day_signal(PatientDayInfo(pid, "upcoming", at_1812, False), zone=zone) == Signal(
        HitBadge("Consulta em 18/12", "neutral"), 30
    )
    assert patient_day_signal(PatientDayInfo(pid, "waitlist", None, False), zone=zone) == Signal(
        HitBadge("Na lista de espera", "warning"), 20
    )


def test_patients_day_and_schedules_day_contracts(ready, subtests, monkeypatch):
    zone = ZoneInfo("America/Sao_Paulo")
    day = ready.monday
    monkeypatch.setattr(
        timezone, "now", lambda: datetime(day.year, day.month, day.day, 10, 0, tzinfo=zone).astimezone(ZoneInfo("UTC"))
    )

    with ready.as_user(ready.a.reception) as actor:
        current = service().schedule(actor=actor, schedule_id=ready.schedule.sysid)
        service().set_availability(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            rules=tuple(AvailabilityRuleInput(w, 8 * 60, 18 * 60, date(2025, 1, 1)) for w in range(7)),
            expected_revision=current.revision,
        )
    appt_early = book(ready, 9, key="early")
    appt_late = book(ready, 11, key="late")
    # Put another patient on the waitlist.
    from applications.med_patients.service_api import PatientInput, PatientService

    with ready.as_user(ready.a.reception) as actor:
        wait_patient = PatientService().create(actor=actor, data=PatientInput(full_name="Paciente Espera"))
        service().add_to_waitlist(
            actor=actor,
            patient_id=wait_patient.sysid,
            earliest_date=day,
            idempotency_key="wl-1",
        )

    with subtests.test("patients_day picks closest appointment of same rank and falls back to waitlist"):
        with ready.as_user(ready.a.reception) as actor:
            ids = (ready.patient.sysid, wait_patient.sysid, uuid4())
            rows = service().patients_day(actor=actor, patient_ids=ids, on=day)
            assert service().patients_day(actor=actor, patient_ids=ids[::-1], on=day) == rows[::-1]
        assert [row.patient_id for row in rows] == [ready.patient.sysid, wait_patient.sysid]
        assert rows[0].situation == "today"
        assert rows[0].at == appt_early.starts_at  # 09:00 and 11:00 equidistant from 10:00 -> earlier starts_at wins
        assert rows[1].situation == "waitlist"

    with subtests.test("memoized schedules follow the requested order"):
        other = second_schedule(ready)
        with ready.as_user(ready.a.doctor) as actor:
            ids = (ready.schedule.sysid, other.sysid)
            rows = service().schedules_day(actor=actor, schedule_ids=ids, on=day)
            assert tuple(row.schedule_id for row in rows) == ids
            assert service().schedules_day(actor=actor, schedule_ids=ids[::-1], on=day) == rows[::-1]

    with subtests.test("doctor sees own_schedule=True; finance (no schedule read) gets nothing"):
        with ready.as_user(ready.a.doctor) as actor:
            rows = service().patients_day(actor=actor, patient_ids=(ready.patient.sysid,), on=day)
            sched_rows = service().schedules_day(actor=actor, schedule_ids=(ready.schedule.sysid,), on=day)
        assert rows[0].own_schedule is True
        assert sched_rows[0].own_schedule is True and sched_rows[0].waiting_count == 0
        with ready.as_user(ready.a.finance) as actor:
            assert service().patients_day(actor=actor, patient_ids=(ready.patient.sysid,), on=day) == ()
            assert service().schedules_day(actor=actor, schedule_ids=(ready.schedule.sysid,), on=day) == ()

    with subtests.test("A/B isolation"):
        with ready.as_user(ready.b.admin, ready.org_b) as actor:
            assert service().patients_day(actor=actor, patient_ids=(ready.patient.sysid,), on=day) == ()
            assert service().schedules_day(actor=actor, schedule_ids=(ready.schedule.sysid,), on=day) == ()

    with subtests.test("invalid inputs"):
        with ready.as_user(ready.a.reception) as actor:
            for bad in ([ready.patient.sysid], tuple(uuid4() for _ in range(21)), ("bad",)):
                with pytest.raises(InvalidInput):
                    service().patients_day(actor=actor, patient_ids=bad, on=day)
            with pytest.raises(InvalidInput):
                service().patients_day(actor=actor, patient_ids=(ready.patient.sysid,), on="2026-01-01")
            for bad in ([ready.schedule.sysid], tuple(uuid4() for _ in range(21))):
                with pytest.raises(InvalidInput):
                    service().schedules_day(actor=actor, schedule_ids=bad, on=day)

    with subtests.test("disabled and mismatched actor"):
        assert_unavailable_when_disabled(
            ready.caller(
                lambda actor: service().patients_day(actor=actor, patient_ids=(ready.patient.sysid,), on=day),
                ready.a.reception,
            ),
            disabled=lambda: ready.app_disabled("med_scheduling"),
        )
        assert_unavailable_when_disabled(
            ready.caller(
                lambda actor: service().schedules_day(actor=actor, schedule_ids=(ready.schedule.sysid,), on=day),
                ready.a.reception,
            ),
            disabled=lambda: ready.app_disabled("med_scheduling"),
        )
        with ready.as_user(ready.a.reception):
            assert_rejects_other_actor(
                lambda: service().patients_day(actor=ready.a.doctor, patient_ids=(ready.patient.sysid,), on=day)
            )

    with subtests.test("resolve_schedules and resolve_appointments omit unreadable"):
        with ready.as_user(ready.a.reception) as actor:
            sched_map = resolve_schedules(actor=actor, refs=(ready.schedule.sysid, uuid4()))
            appt_map = resolve_appointments(actor=actor, refs=(appt_late.sysid, uuid4()))
        assert set(sched_map) == {ready.schedule.sysid}
        assert sched_map[ready.schedule.sysid].concept == SCHEDULE_CONCEPT
        assert set(appt_map) == {appt_late.sysid}
        assert appt_map[appt_late.sysid].concept == APPOINTMENT_CONCEPT
        with ready.as_user(ready.a.finance) as actor:
            assert resolve_schedules(actor=actor, refs=(ready.schedule.sysid,)) == {}
            assert resolve_appointments(actor=actor, refs=(appt_late.sysid,)) == {}

    # Upcoming 7 days boundary: +7 days included, +8 days excluded.
    with subtests.test("upcoming 7 day window"):
        future_in = day + timedelta(days=7)
        future_out = day + timedelta(days=8)
        with ready.as_user(ready.a.reception) as actor:
            p_in = PatientService().create(actor=actor, data=PatientInput(full_name="Dentro Sete Dias"))
            p_out = PatientService().create(actor=actor, data=PatientInput(full_name="Fora Sete Dias"))
            service().book(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                patient_id=p_in.sysid,
                appointment_type_id=ready.kind.sysid,
                starts_at=datetime(future_in.year, future_in.month, future_in.day, 9, 0, tzinfo=zone),
                idempotency_key="in-7",
            )
            service().book(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                patient_id=p_out.sysid,
                appointment_type_id=ready.kind.sysid,
                starts_at=datetime(future_out.year, future_out.month, future_out.day, 9, 0, tzinfo=zone),
                idempotency_key="out-8",
            )
            rows = service().patients_day(actor=actor, patient_ids=(p_in.sysid, p_out.sysid), on=day)
        assert [row.patient_id for row in rows] == [p_in.sysid]
        assert rows[0].situation == "upcoming"
