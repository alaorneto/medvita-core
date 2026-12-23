"""Contributions of the scheduling app to the patient page (tab, summary panels, header action, timeline, data report,
setup step)
and the zone of the clinic's clock (#217).

Each contribution authorizes with the actor's own access: a schedule the actor does not read adds
nothing. Titles and report lines carry dates and statuses only, never notes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.utils.translation import gettext, gettext_lazy

TIMELINE_TITLES = {
    "scheduled": gettext_lazy("Consulta agendada"),
    "confirmed": gettext_lazy("Consulta agendada"),
    "arrived": gettext_lazy("Consulta agendada"),
    "in_progress": gettext_lazy("Consulta agendada"),
    "completed": gettext_lazy("Consulta realizada"),
    "no_show": gettext_lazy("Falta"),
    "cancelled": gettext_lazy("Consulta cancelada"),
}
# A walk-in appointment has no time of its own: the timeline says so, and its date is the start of the period.
WALK_IN_TITLE = gettext_lazy("Consulta por ordem de chegada")
WAITING = ("scheduled", "confirmed", "arrived", "in_progress")


def _readable_appointments(actor: Any, patient_id: UUID) -> Any:
    from skeleton.access.policies import authorized_queryset

    from .models import Appointment

    return authorized_queryset(Appointment, user=actor, action="read").filter(patient_id=patient_id)


def timeline_provider(*, actor: Any, patient_id: UUID, before: datetime | None, limit: int) -> tuple[Any, ...]:
    """Appointments of the patient on the schedules the actor reads, newest first."""
    from applications.med_patients.service_api import TimelineEntry

    rows = _readable_appointments(actor, patient_id)
    if before is not None:
        rows = rows.filter(starts_at__lte=before)
    rows = rows.order_by("-starts_at", "-sysid").only("sysid", "starts_at", "status", "mode")[: max(0, int(limit))]
    return tuple(
        TimelineEntry(
            at=row.starts_at,
            source="med_scheduling.appointments",
            kind="appointment",
            title=str(
                WALK_IN_TITLE
                if row.mode == "walk_in" and row.status in WAITING
                else TIMELINE_TITLES.get(row.status, gettext("Consulta"))
            ),
            url_name="med_scheduling:appointment",
            url_args=(str(row.sysid),),
        )
        for row in rows
    )


def data_provider(*, actor: Any, patient_id: UUID) -> tuple[tuple[str, str], ...]:
    """Date, code and status of each appointment the actor reads (no notes, no priority mark).

    A walk-in appointment shows the period it was booked in, which is all the time it has.
    """
    from .templatetags.med_scheduling_labels import scheduling_label

    rows = (
        _readable_appointments(actor, patient_id)
        .order_by("starts_at", "sysid")
        .only("code", "starts_at", "ends_at", "status", "mode")
    )

    def when(row: Any) -> str:
        if row.mode != "walk_in":
            return f"{row.starts_at:%Y-%m-%d %H:%M} UTC"
        period = f"{row.starts_at:%Y-%m-%d %H:%M}–{row.ends_at:%H:%M} UTC"
        return gettext("%(period)s · ordem de chegada") % {"period": period}

    return tuple(
        (
            gettext("Consulta %(code)s") % {"code": row.code},
            f"{when(row)} · {scheduling_label(row.status, 'status')}",
        )
        for row in rows[:500]
    )


def has_professionals(*, actor: Any) -> bool:
    """The step "Profissionais" is done once the practice has an active professional (#242)."""
    from skeleton.service_api import Forbidden, NotFound

    from .service_api import SchedulingService

    try:
        return bool(SchedulingService().professionals(actor=actor))
    except (NotFound, Forbidden):
        return False


def has_appointment_types(*, actor: Any) -> bool:
    """The step "Tipos de atendimento" is done once the practice has an active kind to book (#242)."""
    from skeleton.service_api import Forbidden, NotFound

    from .service_api import SchedulingService

    try:
        return bool(SchedulingService().appointment_types(actor=actor))
    except (NotFound, Forbidden):
        return False


def has_open_schedule(*, actor: Any) -> bool:
    """The step "Agendas e horários" is done once an active schedule has a period in its weekly grid (#242)."""
    from skeleton.service_api import Forbidden, NotFound

    from .service_api import SchedulingService

    service = SchedulingService()
    try:
        schedule_ids = tuple(item.sysid for item in service.schedules(actor=actor))
        return any(grid.rules for grid in service.availabilities(actor=actor, schedule_ids=schedule_ids))
    except (NotFound, Forbidden):
        return False


def practice_is_set_up(*, actor: Any) -> bool:
    """The setup step is done once the organization has a practice the actor reads."""
    from skeleton.service_api import Forbidden, NotFound

    from .service_api import SchedulingService

    try:
        SchedulingService().practice(actor=actor)
    except (NotFound, Forbidden):
        return False
    return True


def practice_timezone(*, actor: Any) -> str | None:
    """The zone of the clinic's clock (#217): the practice's, or ``None`` with none set up or readable.

    In the portal the person reads no practice, but the pages show the agenda's hours too: the zone
    of the default practice is the clinic's clock, not a member's datum, so it is read as the
    online booking reads the published schedules. The same goes for a job, a consumer and a public
    link, which run with no actor in the organization's context (#473).
    """
    from django.core.exceptions import PermissionDenied

    from skeleton.service_api import NotFound
    from skeleton.tenancy.context import current_context

    from .models import Practice
    from .service_api import practice_zone

    if actor is None or current_context().external:
        return Practice.objects.filter(is_default=True).values_list("timezone", flat=True).first()
    try:
        return practice_zone(actor)
    except (NotFound, PermissionDenied):
        return None


def reads_a_schedule(*, actor: Any, patient_id: UUID) -> bool:
    """The summary panels show only to who reads some schedule (finance reads none)."""
    from .service_api import SchedulingService

    return bool(SchedulingService().schedules(actor=actor))


def books_somewhere(*, actor: Any, patient_id: UUID) -> bool:
    """``visible`` of "Marcar consulta" (#461): who writes in some active schedule, for a patient the agenda books.

    ``book`` refuses a patient that is not active or whose processing is restricted; so does the button.
    """
    from applications.med_patients.service_api import PatientService

    from .service_api import SchedulingService

    if not any(row.writable for row in SchedulingService().schedules(actor=actor)):
        return False
    header = PatientService().header(actor=actor, patient_id=patient_id)
    return header.status == "active" and not header.processing_restricted and not header.anonymized


def _agenda(actor: Any, patient_id: UUID) -> dict[str, Any]:
    """The patient's agenda in short, with the names the panels show and the zone of the clinic's clock.

    Read by ``SchedulingService`` with the actor's access: ``AppointmentInfo`` never carries the
    notes nor the priority mark. The panels load in a request of their own (#311): the patient is read
    first, so one the actor does not read answers NotFound, as one that does not exist.
    """
    from applications.med_patients.service_api import PatientService, clinic_timezone

    from .service_api import SchedulingService

    PatientService().summary(actor=actor, patient_id=patient_id)
    service = SchedulingService()
    found = service.patient_appointments_summary(actor=actor, patient_id=patient_id)
    schedules = {row.sysid: row.name for row in service.schedules(actor=actor, active_only=False)}
    people = {row.sysid: row.display_name for row in service.professionals(actor=actor, active_only=False)}
    kinds = {row.sysid: row.name for row in service.appointment_types(actor=actor, active_only=False)}

    def line(row: Any) -> dict[str, Any]:
        return {
            "row": row,
            "walk_in": row.mode == "walk_in",
            # An agenda of a room or equipment has no professional: its own name says with whom.
            "who": people.get(row.professional_id) or schedules.get(row.schedule_id, ""),
            "kind": kinds.get(row.appointment_type_id, ""),
        }

    return {"found": found, "line": line, "zone": clinic_timezone(actor=actor).name, "service": service}


def summary_context(*, actor: Any, patient_id: UUID, request: Any = None) -> dict[str, Any]:
    """The next appointment, with whom, and whether the actor reschedules or cancels it here (#136, #461)."""
    agenda = _agenda(actor, patient_id)
    found = agenda["found"]
    room = ""
    if found.upcoming is not None and found.upcoming.room_id is not None:
        rooms = agenda["service"].rooms(actor=actor, active_only=False)
        room = next((item.name for item in rooms if item.sysid == found.upcoming.room_id), "")
    return {
        "patient_id": patient_id,
        "next": agenda["line"](found.upcoming) if found.upcoming is not None else None,
        "room": room,
        "can_change": found.upcoming_writable,
        "zone": agenda["zone"],
    }


def history_context(*, actor: Any, patient_id: UUID, request: Any = None) -> dict[str, Any]:
    """The last appointments, with their situation, and how many the patient missed in a year (#461)."""
    agenda = _agenda(actor, patient_id)
    found = agenda["found"]
    return {
        "patient_id": patient_id,
        "recent": [agenda["line"](row) for row in found.recent],
        "no_shows": found.no_shows,
        "zone": agenda["zone"],
    }


def register() -> None:
    from applications.med_patients.service_api import (
        SetupStep,
        register_clinic_timezone,
        register_patient_data_provider,
        register_setup_step,
        register_timeline_provider,
    )
    from skeleton.system.slots import SlotContribution, contribute

    # The tab and the "Resumo" panel of the patient page (slots of med_patients, #175). Contribution
    # names are unique in the core: the tab's "_tab" is left out of its page code.
    contribute(
        SlotContribution(
            slot="med_patients.tabs",
            name="med_scheduling.appointments_tab",
            owner_app="med_scheduling",
            label=gettext_lazy("Consultas"),
            order=20,
            url_name="med_scheduling:patient_section",
        )
    )
    contribute(
        SlotContribution(
            slot="med_patients.summary",
            name="med_scheduling.appointments",
            owner_app="med_scheduling",
            label=gettext_lazy("Próxima consulta"),
            order=10,
            visible=reads_a_schedule,
            context=summary_context,
            template="med_scheduling/_summary_panel.html",
            # Drawn after the page, in a request of its own (#311): the patient opens at once.
            deferred=True,
        )
    )
    contribute(
        SlotContribution(
            slot="med_patients.summary",
            name="med_scheduling.history",
            owner_app="med_scheduling",
            label=gettext_lazy("Últimas consultas"),
            order=25,
            visible=reads_a_schedule,
            context=history_context,
            template="med_scheduling/_summary_history.html",
            deferred=True,
        )
    )
    # The main action of the patient's header (#461): the route takes the patient to the booking page.
    contribute(
        SlotContribution(
            slot="med_patients.actions",
            name="med_scheduling.book_action",
            owner_app="med_scheduling",
            label=gettext_lazy("Marcar consulta"),
            order=10,
            visible=books_somewhere,
            url_name="med_scheduling:patient-book",
        )
    )
    register_timeline_provider("med_scheduling.appointments", timeline_provider)
    # The clinic's clock of every page of the suite is the practice's (#217).
    register_clinic_timezone("med_scheduling.practice", practice_timezone)
    register_patient_data_provider("med_scheduling.appointments", data_provider)
    # The steps of the clinic setup assistant (#242): what booking needs, in the order it needs it.
    for step in (
        SetupStep(
            "med_scheduling.practice", gettext_lazy("Consultório"), "med_scheduling:setup", practice_is_set_up, 20
        ),
        SetupStep(
            "med_scheduling.professionals",
            gettext_lazy("Profissionais"),
            "med_scheduling:setup-professionals",
            has_professionals,
            22,
        ),
        SetupStep(
            "med_scheduling.types",
            gettext_lazy("Tipos de atendimento"),
            "med_scheduling:setup-types",
            has_appointment_types,
            24,
        ),
        SetupStep(
            "med_scheduling.schedules",
            gettext_lazy("Agendas e horários"),
            "med_scheduling:setup-schedules",
            has_open_schedule,
            26,
        ),
    ):
        register_setup_step(step)
