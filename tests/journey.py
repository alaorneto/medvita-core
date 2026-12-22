"""A clinic set up through the public services of the four apps, for the cross-app tests of the suite.

Organization A and B each get: the patient registry, the practice with Dra. Ana (the doctor of the
clinic fixture) and her schedule (Mondays 08:00–12:00, written by the reception), the shared
clinical archive (professionals), the cash desk (reception and finance) and the price C1.

``set_up(..., pages=True)`` creates the four containers through the steps of the clinic setup
assistant instead (the registry and the practice first, the archive and the desk once the agenda has
its professional, type and schedule), each submitted as it comes: with the groups of the suite's
access profiles checked by default (#181), and the schedule gets the groups the form "Nova agenda"
comes with: the reception writes, the professionals, the finance and the clinic's administrators
only read (#195, #213).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from applications.med_finance.service_api import FinanceService
from applications.med_patients.service_api import PatientInput, PatientService
from applications.med_records.service_api import RecordsService

# For the tests of the example app: a package of an app imports only the service API of another one (E019).
from applications.med_records.tests.helpers import grant_admin_reading as grant_admin_reading
from applications.med_scheduling.service_api import AvailabilityRuleInput, SchedulingService

SP = ZoneInfo("America/Sao_Paulo")


@dataclass
class Clinic:
    side: Any
    professional: Any
    kind: Any
    schedule: Any


def next_monday() -> date:
    day = date.today() + timedelta(days=7)
    return day + timedelta(days=(7 - day.weekday()) % 7)


def monday_at(hour: int, minute: int = 0) -> datetime:
    day = next_monday()
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=SP)


# The pages of the clinic setup assistant (#242) that create a container, with what the administrator
# has to choose. The assistant opens a step only after the ones before it: the registry and the
# practice come first; the archive and the desk only after the professionals, the appointment types
# and the schedules (``LATER_SETUP_PAGES``).
SETUP_PAGES = (
    ("med_patients:setup", {}),
    ("med_scheduling:setup", {}),
)
LATER_SETUP_PAGES = (
    ("med_records:setup", {"mode": "shared"}),
    ("med_finance:setup", {}),
)


def confirm_setups(side: Any, pages: tuple[tuple[str, dict[str, str]], ...] = SETUP_PAGES) -> None:
    """Submit the setup ``pages`` with what each comes with; only the chart's organization is chosen."""
    from django.test import Client
    from django.urls import reverse

    client = Client()
    client.force_login(side.admin)
    for page, chosen in pages:
        url = reverse(page, args=(side.pk,))
        form = client.get(url).context["form"]
        data = {name: form[name].value() for name in form.fields if form[name].value() not in (None, "")}
        response = client.post(url, {**data, **chosen})
        assert response.status_code == 302, (page, response.status_code)


def set_up(clinic: Any, side: Any, *, pages: bool = False) -> Clinic:
    groups = side.groups
    if pages:
        confirm_setups(side)
    scheduling = SchedulingService()
    SCHEDULE_READERS = tuple(groups[name] for name in ("physicians", "professionals", "finance", "clinic_admins"))
    with clinic.as_user(side.admin, side.organization) as admin:
        if not pages:
            _set_up_by_services(admin, groups)
        professional = scheduling.register_professional(
            actor=admin,
            display_name="Dra. Ana",
            council_number="123456",
            council_state="SP",
            tax_id="52998224725",
            membership_user_id=side.doctor.pk,
            idempotency_key="doctor",
        )
        kind = scheduling.add_appointment_type(
            actor=admin, code="consulta", name="Consulta", billing_code="C1", idempotency_key="kind"
        )
        schedule = scheduling.create_schedule(
            actor=admin,
            name="Agenda da Dra. Ana",
            professional_id=professional.sysid,
            writer_group_ids=(groups["reception"],),
            reader_group_ids=SCHEDULE_READERS if pages else (),
            writer_user_ids=(side.doctor.pk,),
            idempotency_key="schedule",
        )
    with clinic.as_user(side.reception, side.organization) as actor:
        scheduling.set_availability(
            actor=actor,
            schedule_id=schedule.sysid,
            rules=(AvailabilityRuleInput(0, 8 * 60, 12 * 60, date(2026, 1, 1)),),
            expected_revision=schedule.revision,
        )
    if pages:
        confirm_setups(side, LATER_SETUP_PAGES)
    with clinic.as_user(side.finance, side.organization) as actor:
        FinanceService().add_price_item(
            actor=actor, code="C1", description="Consulta", amount=25000, idempotency_key="price"
        )
    if pages:
        confirm_setups(side, (("med_finance:payables_setup", {}),))
    return Clinic(side, professional, kind, schedule)


def set_up_containers(clinic: Any, side: Any) -> None:
    """Only the four containers, by the services and with the groups of ``set_up``: the agenda stays empty.

    For ``tools/demo_data.py``, which registers the professionals, types and schedules itself.
    """
    with clinic.as_user(side.admin, side.organization) as admin:
        _set_up_by_services(admin, side.groups)


def _set_up_by_services(admin: Any, groups: dict[str, Any]) -> None:
    """The setups called directly, with the groups the tests choose."""
    PatientService().setup(
        actor=admin,
        name="Pacientes",
        writer_group_ids=(groups["reception"], groups["professionals"]),
        reader_group_ids=(groups["finance"],),
        idempotency_key="patients",
    )
    SchedulingService().setup(
        actor=admin,
        practice_name="Consultório Central",
        reader_group_ids=tuple(groups.values()),
        manager_group_ids=(groups["reception"],),
        idempotency_key="practice",
    )
    RecordsService().setup(actor=admin, member_group_ids=(groups["professionals"],), idempotency_key="records")
    FinanceService().setup(
        actor=admin,
        writer_group_ids=(groups["reception"], groups["finance"]),
        price_manager_group_ids=(groups["finance"],),
        idempotency_key="finance",
    )
    FinanceService().setup_payables(actor=admin, writer_group_ids=(groups["finance"],), idempotency_key="payables")


def new_patient(clinic: Any, side: Any, **values: Any) -> Any:
    with clinic.as_user(side.reception, side.organization) as actor:
        return PatientService().create(actor=actor, data=PatientInput(**values))
