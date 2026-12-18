"""The patients in the core's global search (#315, #392; docs/extension-points.md#busca-global).

The provider ``med_patients.patients`` ("Pacientes") reads the term as the registry's own search
page does (``PatientService.lookup``, #220): a CPF, a code (``P123``), the end of a phone, or the
words of the name, of the social name or of a guardian's name. Each hit carries the patient's
``ref`` and concept ``med_patients.patient``, the patient's name, a detail line that confirms the
person (code, situation, the end of the phone that matched or the guardian whose name matched) and
the patient's page. ``resolve_patients`` resolves recent accesses (#392) through
``PatientService.summaries``, omitting unreadable, deleted and anonymized patients. It runs in the
request's tenant context with the actor; the core calls it only with the app effective and the read
permission on the registry (the gate). Nothing of what it returns is logged.
"""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from datetime import date
from typing import Any
from uuid import UUID

from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy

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

CONCEPT = "med_patients.patient"


def patient_summary_detail(patient: Any) -> str:
    """Code and, when not active, the situation of a patient summary."""
    from .models import Patient

    parts = [patient.code]
    if patient.status != Patient.Status.ACTIVE:
        parts.append(str(Patient.Status(patient.status).label))
    return " · ".join(parts)


def patient_detail(hit: Any, *, kind: str) -> str:
    """Code, the situation when not active, and what matched besides the patient's own name."""
    parts = [patient_summary_detail(hit.patient)]
    if kind == "phone" and hit.phone_end:
        parts.append(gettext("telefone final %(digits)s") % {"digits": hit.phone_end})
    if hit.guardian_name:
        parts.append(gettext("responsável: %(name)s") % {"name": hit.guardian_name})
    return " · ".join(parts)


def patient_hit(organization_id: Any, patient: Any, *, detail: str | None = None) -> ProviderHit:
    """One patient result, shared by global search and recent accesses."""
    return ProviderHit(
        label=patient.display_name,
        url=reverse("med_patients:detail", kwargs={"organization_id": organization_id, "patient_id": patient.sysid}),
        detail=patient_summary_detail(patient) if detail is None else detail,
        ref=patient.sysid,
        concept=CONCEPT,
    )


def search_patients(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """The patients the actor reads that the term finds, as the registry's search page finds them."""
    from .service_api import PatientService

    found = PatientService().lookup(actor=actor, query=term, page_size=limit)
    if found.kind in ("all", "short_phone"):
        return ProviderResults(hits=())  # No words left to match (or too few digits): nothing, never everyone.
    organization_id = current_context().organization_id
    hits = tuple(
        patient_hit(organization_id, hit.patient, detail=patient_detail(hit, kind=found.kind))
        for hit in found.page.items
    )
    return ProviderResults(hits=hits, has_more=found.page.next_cursor is not None)


def resolve_patients(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, ProviderHit]:
    """Resolve recent patient accesses in batch; unreadable, deleted and anonymized patients drop out."""
    from .service_api import PatientService

    if not refs:
        return {}
    organization_id = current_context().organization_id
    summaries = PatientService().summaries(actor=actor, patient_ids=tuple(refs)[:200])
    return {patient.sysid: patient_hit(organization_id, patient) for patient in summaries if not patient.anonymized}


def is_birthday_on(born: date | None, on: date) -> bool:
    """Whether ``born`` falls on ``on`` (29 Feb counts on 28 Feb in non-leap years, #301)."""
    if born is None:
        return False
    if (born.month, born.day) == (on.month, on.day):
        return True
    return not calendar.isleap(on.year) and on.month == 2 and on.day == 28 and born.month == 2 and born.day == 29


def annotate_birthday(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal ``med_patients.birthday`` (#393): neutral pill (weight 10) for birthdays today."""
    from .clock import clinic_today
    from .models import Patient
    from .service_api import PatientService

    if not refs:
        return {}
    today = clinic_today(actor=actor)
    summaries = PatientService().summaries(actor=actor, patient_ids=tuple(refs)[:200])
    badge = HitBadge(text=gettext("Aniversário hoje"), tone="neutral")
    return {
        patient.sysid: Signal(badge=badge, weight=10)
        for patient in summaries
        if not patient.anonymized
        and patient.status != Patient.Status.DECEASED
        and is_birthday_on(patient.birth_date, today)
    }


PATIENTS = SearchProvider(
    name="med_patients.patients",
    owner_app="med_patients",
    label=gettext_lazy("Pacientes"),
    search=search_patients,
    order=10,
    table_key="med_patients.patientregistry",
    action="read",
    concept=CONCEPT,
    resolve=resolve_patients,
)
BIRTHDAY = SearchSignal(
    name="med_patients.birthday",
    owner_app="med_patients",
    concept=CONCEPT,
    providers=("med_patients.patients",),
    annotate=annotate_birthday,
    order=90,
    table_key="med_patients.patientregistry",
    action="read",
)


def register() -> None:
    register_search_provider(PATIENTS)
    register_search_signal(BIRTHDAY)
