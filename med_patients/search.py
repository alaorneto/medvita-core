"""The patients in the core's global search (#315; docs/extension-points.md#busca-global).

The provider ``med_patients.patients`` ("Pacientes") reads the term as the registry's own search
page does (``PatientService.lookup``, #220): a CPF, a code (``P123``), the end of a phone, or the
words of the name, of the social name or of a guardian's name. Each hit is the patient's name, a
detail line that confirms the person (code, situation, the end of the phone that matched or the
guardian whose name matched) and the patient's page. It runs in the request's tenant context with
the actor, so it only finds what the person reads; the core calls it only with the app effective
and the read permission on the registry (the gate). Nothing of what it returns is logged.
"""

from __future__ import annotations

from typing import Any

from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy

from skeleton.system.search_providers import ProviderHit, ProviderResults, SearchProvider, register_search_provider
from skeleton.tenancy.context import current_context


def patient_detail(hit: Any, *, kind: str) -> str:
    """Code, the situation when not active, and what matched besides the patient's own name."""
    from .models import Patient

    patient = hit.patient
    parts = [patient.code]
    if patient.status != Patient.Status.ACTIVE:
        parts.append(str(Patient.Status(patient.status).label))
    if kind == "phone" and hit.phone_end:
        parts.append(gettext("telefone final %(digits)s") % {"digits": hit.phone_end})
    if hit.guardian_name:
        parts.append(gettext("responsável: %(name)s") % {"name": hit.guardian_name})
    return " · ".join(parts)


def search_patients(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """The patients the actor reads that the term finds, as the registry's search page finds them."""
    from .service_api import PatientService

    found = PatientService().lookup(actor=actor, query=term, page_size=limit)
    if found.kind in ("all", "short_phone"):
        return ProviderResults(hits=())  # No words left to match (or too few digits): nothing, never everyone.
    organization_id = current_context().organization_id
    hits = tuple(
        ProviderHit(
            label=hit.patient.display_name,
            url=reverse(
                "med_patients:detail", kwargs={"organization_id": organization_id, "patient_id": hit.patient.sysid}
            ),
            detail=patient_detail(hit, kind=found.kind),
        )
        for hit in found.page.items
    )
    return ProviderResults(hits=hits, has_more=found.page.next_cursor is not None)


PATIENTS = SearchProvider(
    name="med_patients.patients",
    owner_app="med_patients",
    label=gettext_lazy("Pacientes"),
    search=search_patients,
    order=10,
    table_key="med_patients.patientregistry",
    action="read",
)


def register() -> None:
    register_search_provider(PATIENTS)
