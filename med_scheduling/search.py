"""The schedules and appointments in the core's global search (#315, #392; docs/extension-points.md#busca-global).

Two providers, each through ``SchedulingService`` with the actor, in the request's tenant context:

- ``med_scheduling.schedules`` ("Agendas", concept ``med_scheduling.schedule``): the active
  schedules the actor reads whose name, or the name, specialty or council number of their
  professional, has every word of the term (accents and case ignored). Each hit opens the
  schedule's page; the detail names the professional and the specialty, or says it is the schedule
  of a room.
- ``med_scheduling.appointments`` ("Consultas", concept ``med_scheduling.appointment``): the
  appointment whose number is the term (``A123`` or ``A0000123``). The detail is the day and time
  on the clinic's clock, the patient's name (read through ``PatientService``, only when the actor
  reads the registry) and the situation; it opens the appointment's page. An appointment is found
  by its number: by the patient, the person goes through the group "Pacientes" and the patient's
  tabs.

Both providers carry ``ref`` and ``concept`` on every hit and register ``resolve`` for recent
accesses (#392), sharing the same hit-formatting helpers. The core calls them only with the app
effective and the read permission on the schedules (the gate). Nothing of what they return is
logged.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy

from skeleton.service_api import Forbidden, NotFound
from skeleton.system.search_providers import (
    HitBadge,
    ProviderHit,
    ProviderResults,
    SearchProvider,
    SearchSignal,
    Signal,
    register_search_provider,
    register_search_signal,
)
from skeleton.tenancy.context import current_context

SCHEDULE_CONCEPT = "med_scheduling.schedule"
APPOINTMENT_CONCEPT = "med_scheduling.appointment"
PATIENT_CONCEPT = "med_patients.patient"
CHART_CONCEPT = "med_records.chart"
APPOINTMENT_CODE = re.compile(r"[Aa](\d{1,7})")


def plain(value: Any) -> str:
    """Lowercase, without accents and with single spaces, as names are compared."""
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).lower().split())


def _professionals_by_id(service: Any, actor: Any) -> dict[UUID, Any]:
    try:
        return {item.sysid: item for item in service.professionals(actor=actor, active_only=False)}
    except (Forbidden, NotFound):  # The schedules are still found by their own name.
        return {}


def schedule_hit(organization_id: Any, schedule: Any, professionals: Mapping[UUID, Any]) -> ProviderHit:
    """One schedule result, shared by global search and recent accesses."""
    professional = professionals.get(schedule.professional_id) if schedule.professional_id else None
    if professional is not None:
        parts = [professional.display_name] if plain(professional.display_name) != plain(schedule.name) else []
        parts += [professional.specialty] if professional.specialty else []
        detail = " · ".join(parts)
    else:
        detail = gettext("Agenda de sala ou equipamento") if schedule.room_id else ""
    return ProviderHit(
        label=schedule.name,
        url=reverse(
            "med_scheduling:schedule",
            kwargs={"organization_id": organization_id, "schedule_id": schedule.sysid},
        ),
        detail=detail,
        ref=schedule.sysid,
        concept=SCHEDULE_CONCEPT,
    )


def search_schedules(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """Active readable schedules whose name or professional has every word of the term."""
    from .service_api import SchedulingService

    words = plain(term).split()[:8]
    if not words:
        return ProviderResults(hits=())
    service = SchedulingService()
    schedules = service.schedules(actor=actor)
    professionals = _professionals_by_id(service, actor)
    organization_id = current_context().organization_id
    hits = []
    for schedule in schedules:
        professional = professionals.get(schedule.professional_id) if schedule.professional_id else None
        searched = [schedule.name]
        if professional is not None:
            searched += [professional.display_name, professional.specialty, professional.council_number]
        text = plain(" ".join(searched))
        if not all(word in text for word in words):
            continue
        hits.append(schedule_hit(organization_id, schedule, professionals))
    return ProviderResults(hits=tuple(hits[:limit]), has_more=len(hits) > limit)


def resolve_schedules(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, ProviderHit]:
    """Resolve recent schedule accesses in batch; unreadable or deleted schedules drop out."""
    from .service_api import SchedulingService

    if not refs:
        return {}
    wanted = set(refs)
    service = SchedulingService()
    schedules = service.schedules(actor=actor, active_only=False)
    professionals = _professionals_by_id(service, actor)
    organization_id = current_context().organization_id
    return {
        schedule.sysid: schedule_hit(organization_id, schedule, professionals)
        for schedule in schedules
        if schedule.sysid in wanted
    }


def appointment_code(term: str) -> str:
    """The appointment number the term names (``A0000123``), or ``""`` when it names none."""
    match = APPOINTMENT_CODE.fullmatch(term.strip())
    return f"A{int(match[1]):07d}" if match else ""


def _appointment_hits(actor: Any, items: tuple[Any, ...]) -> tuple[ProviderHit, ...]:
    """Build hits for a batch of appointments, shared by global search and recent accesses."""
    from zoneinfo import ZoneInfo

    from django.utils import formats

    from applications.med_patients.service_api import PatientService, clinic_timezone

    from .models import Appointment

    if not items:
        return ()
    try:
        names = {
            patient.sysid: patient.display_name
            for patient in PatientService().summaries(
                actor=actor, patient_ids=tuple(dict.fromkeys(item.patient_id for item in items))
            )
        }
    except (Forbidden, NotFound):  # Whoever reads the schedule but not the registry sees no name.
        names = {}
    zone = ZoneInfo(clinic_timezone(actor=actor).name)
    organization_id = current_context().organization_id
    hits = []
    for item in items:
        when = formats.date_format(item.starts_at.astimezone(zone), "SHORT_DATETIME_FORMAT")
        parts = [when, names.get(item.patient_id, ""), str(Appointment.Status(item.status).label)]
        hits.append(
            ProviderHit(
                label=item.code,
                url=reverse(
                    "med_scheduling:appointment",
                    kwargs={"organization_id": organization_id, "appointment_id": item.sysid},
                ),
                detail=" · ".join(part for part in parts if part),
                ref=item.sysid,
                concept=APPOINTMENT_CONCEPT,
            )
        )
    return tuple(hits)


def search_appointments(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """The readable appointment whose number is the term."""
    from .service_api import SchedulingService

    code = appointment_code(term)
    if not code:
        return ProviderResults(hits=())
    page = SchedulingService().appointments(actor=actor, code=code, page_size=limit)
    if not page.items:
        return ProviderResults(hits=())
    return ProviderResults(hits=_appointment_hits(actor, page.items), has_more=page.next_cursor is not None)


def resolve_appointments(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, ProviderHit]:
    """Resolve recent appointment accesses in batch; unreadable or deleted appointments drop out."""
    from .service_api import SchedulingService

    if not refs:
        return {}
    items = SchedulingService().appointments_by_id(actor=actor, appointment_ids=tuple(refs)[:50])
    return {hit.ref: hit for hit in _appointment_hits(actor, items) if hit.ref is not None}


def patient_day_signal(info: Any, *, zone: Any) -> Signal | None:
    """Turn one ``PatientDayInfo`` into a status pill and weight (#393), never naming type or reason."""
    boost = 3 if info.own_schedule and info.situation != "waitlist" else 0
    if info.situation == "in_progress":
        return Signal(HitBadge(gettext("Em atendimento"), "brand"), min(100, 95 + boost))
    if info.situation == "arrived" and info.at is not None:
        hm = info.at.astimezone(zone).strftime("%H:%M")
        return Signal(HitBadge(gettext("Aguardando desde %(time)s") % {"time": hm}, "warning"), min(100, 90 + boost))
    if info.situation == "today" and info.at is not None:
        hm = info.at.astimezone(zone).strftime("%H:%M")
        return Signal(HitBadge(gettext("Consulta hoje às %(time)s") % {"time": hm}, "neutral"), min(100, 80 + boost))
    if info.situation == "completed" and info.at is not None:
        hm = info.at.astimezone(zone).strftime("%H:%M")
        return Signal(HitBadge(gettext("Atendido hoje às %(time)s") % {"time": hm}, "success"), min(100, 60 + boost))
    if info.situation == "no_show":
        return Signal(HitBadge(gettext("Faltou hoje"), "danger"), min(100, 50 + boost))
    if info.situation == "upcoming" and info.at is not None:
        dm = info.at.astimezone(zone).strftime("%d/%m")
        return Signal(HitBadge(gettext("Consulta em %(day)s") % {"day": dm}, "neutral"), min(100, 30 + boost))
    if info.situation == "waitlist":
        return Signal(HitBadge(gettext("Na lista de espera"), "warning"), 20)
    return None


def annotate_patient_day(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal for patients and charts (#393): today's appointment status, upcoming or waitlist."""
    from zoneinfo import ZoneInfo

    from applications.med_patients.service_api import clinic_timezone

    from .service_api import SchedulingService

    if not refs:
        return {}
    zone = ZoneInfo(clinic_timezone(actor=actor).name)
    items = SchedulingService().patients_day(actor=actor, patient_ids=tuple(refs)[:20])
    out: dict[UUID, Signal] = {}
    for info in items:
        signal = patient_day_signal(info, zone=zone)
        if signal is not None:
            out[info.patient_id] = signal
    return out


def annotate_schedule_owner(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal for schedules (#393): neutral pill (weight 70) on the actor's own schedule."""
    from .service_api import SchedulingService

    if not refs:
        return {}
    badge = HitBadge(gettext("Sua agenda"), "neutral")
    return {
        info.schedule_id: Signal(badge=badge, weight=70)
        for info in SchedulingService().schedules_day(actor=actor, schedule_ids=tuple(refs)[:20])
        if info.own_schedule
    }


def annotate_schedule_day(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal for schedules (#393): warning pill (weight 60) with today's arrived patients count."""
    from .service_api import SchedulingService

    if not refs:
        return {}
    return {
        info.schedule_id: Signal(
            badge=HitBadge(gettext("%(count)d aguardando") % {"count": info.waiting_count}, "warning"),
            weight=60,
        )
        for info in SchedulingService().schedules_day(actor=actor, schedule_ids=tuple(refs)[:20])
        if info.waiting_count > 0
    }


SCHEDULES = SearchProvider(
    name="med_scheduling.schedules",
    owner_app="med_scheduling",
    label=gettext_lazy("Agendas"),
    search=search_schedules,
    order=20,
    table_key="med_scheduling.schedule",
    action="read",
    concept=SCHEDULE_CONCEPT,
    resolve=resolve_schedules,
)
APPOINTMENTS = SearchProvider(
    name="med_scheduling.appointments",
    owner_app="med_scheduling",
    label=gettext_lazy("Consultas"),
    search=search_appointments,
    order=30,
    table_key="med_scheduling.schedule",
    action="read",
    concept=APPOINTMENT_CONCEPT,
    resolve=resolve_appointments,
)
PATIENT_DAY = SearchSignal(
    name="med_scheduling.patient_day",
    owner_app="med_scheduling",
    concept=PATIENT_CONCEPT,
    providers=("med_patients.patients",),
    annotate=annotate_patient_day,
    order=10,
    table_key="med_scheduling.schedule",
    action="read",
)
CHART_PATIENT_DAY = SearchSignal(
    name="med_scheduling.chart_patient_day",
    owner_app="med_scheduling",
    concept=CHART_CONCEPT,
    providers=("med_records.charts",),
    annotate=annotate_patient_day,
    order=10,
    table_key="med_scheduling.schedule",
    action="read",
)
SCHEDULE_OWNER = SearchSignal(
    name="med_scheduling.schedule_owner",
    owner_app="med_scheduling",
    concept=SCHEDULE_CONCEPT,
    providers=("med_scheduling.schedules",),
    annotate=annotate_schedule_owner,
    order=20,
    table_key="med_scheduling.schedule",
    action="read",
)
SCHEDULE_DAY = SearchSignal(
    name="med_scheduling.schedule_day",
    owner_app="med_scheduling",
    concept=SCHEDULE_CONCEPT,
    providers=("med_scheduling.schedules",),
    annotate=annotate_schedule_day,
    order=25,
    table_key="med_scheduling.schedule",
    action="read",
)


def register() -> None:
    from django.apps import apps

    register_search_provider(SCHEDULES)
    register_search_provider(APPOINTMENTS)
    register_search_signal(PATIENT_DAY)
    if any(config.label == "med_records" for config in apps.get_app_configs()):
        register_search_signal(CHART_PATIENT_DAY)
    register_search_signal(SCHEDULE_OWNER)
    register_search_signal(SCHEDULE_DAY)
