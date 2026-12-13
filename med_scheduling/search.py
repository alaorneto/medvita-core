"""The schedules and appointments in the core's global search (#315; docs/extension-points.md#busca-global).

Two providers, each through ``SchedulingService`` with the actor, in the request's tenant context:

- ``med_scheduling.schedules`` ("Agendas"): the active schedules the actor reads whose name, or the
  name, specialty or council number of their professional, has every word of the term (accents and
  case ignored). Each hit opens the schedule's page; the detail names the professional and the
  specialty, or says it is the schedule of a room.
- ``med_scheduling.appointments`` ("Consultas"): the appointment whose number is the term (``A123``
  or ``A0000123``). The detail is the day and time on the clinic's clock, the patient's name (read
  through ``PatientService``, only when the actor reads the registry) and the situation; it opens
  the appointment's page. An appointment is found by its number: by the patient, the person goes
  through the group "Pacientes" and the patient's tabs.

The core calls them only with the app effective and the read permission on the schedules (the
gate). Nothing of what they return is logged.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy

from skeleton.service_api import Forbidden, NotFound
from skeleton.system.search_providers import ProviderHit, ProviderResults, SearchProvider, register_search_provider
from skeleton.tenancy.context import current_context

APPOINTMENT_CODE = re.compile(r"[Aa](\d{1,7})")


def plain(value: Any) -> str:
    """Lowercase, without accents and with single spaces, as names are compared."""
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).lower().split())


def search_schedules(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """Active readable schedules whose name or professional has every word of the term."""
    from .service_api import SchedulingService

    words = plain(term).split()[:8]
    if not words:
        return ProviderResults(hits=())
    service = SchedulingService()
    schedules = service.schedules(actor=actor)
    try:
        professionals = {item.sysid: item for item in service.professionals(actor=actor, active_only=False)}
    except (Forbidden, NotFound):  # The schedules are still found by their own name.
        professionals = {}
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
        if professional is not None:
            parts = [professional.display_name] if plain(professional.display_name) != plain(schedule.name) else []
            parts += [professional.specialty] if professional.specialty else []
            detail = " · ".join(parts)
        else:
            detail = gettext("Agenda de sala ou equipamento") if schedule.room_id else ""
        hits.append(
            ProviderHit(
                label=schedule.name,
                url=reverse(
                    "med_scheduling:schedule",
                    kwargs={"organization_id": organization_id, "schedule_id": schedule.sysid},
                ),
                detail=detail,
            )
        )
    return ProviderResults(hits=tuple(hits[:limit]), has_more=len(hits) > limit)


def appointment_code(term: str) -> str:
    """The appointment number the term names (``A0000123``), or ``""`` when it names none."""
    match = APPOINTMENT_CODE.fullmatch(term.strip())
    return f"A{int(match[1]):07d}" if match else ""


def search_appointments(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """The readable appointment whose number is the term."""
    from zoneinfo import ZoneInfo

    from django.utils import formats

    from applications.med_patients.service_api import PatientService, clinic_timezone

    from .models import Appointment
    from .service_api import SchedulingService

    code = appointment_code(term)
    if not code:
        return ProviderResults(hits=())
    page = SchedulingService().appointments(actor=actor, code=code, page_size=limit)
    if not page.items:
        return ProviderResults(hits=())
    try:
        names = {
            patient.sysid: patient.display_name
            for patient in PatientService().summaries(
                actor=actor, patient_ids=tuple(dict.fromkeys(item.patient_id for item in page.items))
            )
        }
    except (Forbidden, NotFound):  # Whoever reads the schedule but not the registry sees no name.
        names = {}
    zone = ZoneInfo(clinic_timezone(actor=actor).name)
    organization_id = current_context().organization_id
    hits = []
    for item in page.items:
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
            )
        )
    return ProviderResults(hits=tuple(hits), has_more=page.next_cursor is not None)


SCHEDULES = SearchProvider(
    name="med_scheduling.schedules",
    owner_app="med_scheduling",
    label=gettext_lazy("Agendas"),
    search=search_schedules,
    order=20,
    table_key="med_scheduling.schedule",
    action="read",
)
APPOINTMENTS = SearchProvider(
    name="med_scheduling.appointments",
    owner_app="med_scheduling",
    label=gettext_lazy("Consultas"),
    search=search_appointments,
    order=30,
    table_key="med_scheduling.schedule",
    action="read",
)


def register() -> None:
    register_search_provider(SCHEDULES)
    register_search_provider(APPOINTMENTS)
