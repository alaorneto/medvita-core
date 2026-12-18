"""The charts in the core's global search (#315, #392; docs/extension-points.md#busca-global).

The provider ``med_records.charts`` ("Prontuários") finds the patients the term finds in the
registry (``PatientService.lookup``: name, social name, guardian, code, CPF or the end of a phone)
and keeps those with a chart in an archive the actor reads clinically
(``RecordsService.charted_patients``, #218). Each hit carries the patient's ``ref`` and concept
``med_records.chart``, the patient's name, the code as detail, and the patient's chart page.
``resolve_charts`` resolves recent chart accesses (#392) through ``charted_patients`` and
``PatientService.summaries`` without opening a chart or writing to the access trail; opening the
page does, as always.

Recepção, Financeiro and Administrador da clínica read no archive clinically, so they never get the
group or recent chart items, whatever the gate says (the setup gives the table permission of the
archive to every member). It runs in the request's tenant context with the actor; nothing of what
it returns is logged.
"""

from __future__ import annotations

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

CONCEPT = "med_records.chart"
PATIENT_CONCEPT = "med_patients.patient"
PAGE = 50  # Patients the registry search returns per round.
ROUNDS = 3  # At most 150 patients of the registry are checked for a chart per search.


def chart_hit(organization_id: Any, patient: Any) -> ProviderHit:
    """One chart result, shared by global search and recent accesses."""
    return ProviderHit(
        label=patient.display_name,
        url=reverse(
            "med_records:patient_section", kwargs={"organization_id": organization_id, "patient_id": patient.sysid}
        ),
        detail=patient.code,
        ref=patient.sysid,
        concept=CONCEPT,
    )


def search_charts(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """Patients found by the term who have a chart the actor reads clinically."""
    from applications.med_patients.service_api import PatientService

    from .service_api import RecordsService

    patients, records = PatientService(), RecordsService()
    found: list[Any] = []
    cursor = None
    more = False
    for _ in range(ROUNDS):
        lookup = patients.lookup(actor=actor, query=term, cursor=cursor, page_size=PAGE)
        if lookup.kind in ("all", "short_phone"):
            return ProviderResults(hits=())  # No words left to match: nothing, never everyone.
        summaries = {hit.patient.sysid: hit.patient for hit in lookup.page.items}
        charted = records.charted_patients(actor=actor, patient_ids=tuple(summaries))
        found += [summaries[pk] for pk in charted]
        cursor = lookup.page.next_cursor
        if len(found) > limit or cursor is None:
            break
    else:
        more = cursor is not None  # Registry results left unchecked: there may be more charts.
    organization_id = current_context().organization_id
    hits = tuple(chart_hit(organization_id, patient) for patient in found[:limit])
    return ProviderResults(hits=hits, has_more=more or len(found) > limit)


def resolve_charts(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, ProviderHit]:
    """Resolve recent chart accesses in batch via clinical archive reading, without writing AccessLog."""
    from applications.med_patients.service_api import PatientService

    from .service_api import RecordsService

    if not refs:
        return {}
    charted = RecordsService().charted_patients(actor=actor, patient_ids=tuple(refs)[:200])
    if not charted:
        return {}
    try:
        summaries = PatientService().summaries(actor=actor, patient_ids=charted)
    except (Forbidden, NotFound):
        return {}
    organization_id = current_context().organization_id
    return {patient.sysid: chart_hit(organization_id, patient) for patient in summaries if not patient.anonymized}


def own_encounter_signal(info: Any) -> Signal | None:
    """Turn one ``OpenEncounterInfo`` into a status pill and weight (#394); never carries clinical content."""
    if info.state == "ready_to_sign":
        return Signal(HitBadge(gettext("Pronto para assinar"), "brand"), 85)
    if info.state == "draft":
        return Signal(HitBadge(gettext("Seu atendimento em rascunho"), "neutral"), 75)
    return None


def annotate_own_encounter(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal for the actor's own open encounters (#394); writes nothing to AccessLog."""
    from .service_api import RecordsService

    if not refs:
        return {}
    out: dict[UUID, Signal] = {}
    for info in RecordsService().own_open_encounters(actor=actor, patient_ids=tuple(refs)[:20]):
        signal = own_encounter_signal(info)
        if signal is not None:
            out[info.patient_id] = signal
    return out


CHARTS = SearchProvider(
    name="med_records.charts",
    owner_app="med_records",
    label=gettext_lazy("Prontuários"),
    search=search_charts,
    order=40,
    table_key="med_records.archive",
    action="read",
    concept=CONCEPT,
    resolve=resolve_charts,
)
OWN_ENCOUNTER = SearchSignal(
    name="med_records.own_encounter",
    owner_app="med_records",
    concept=PATIENT_CONCEPT,
    providers=("med_patients.patients",),
    annotate=annotate_own_encounter,
    order=20,
    table_key="med_records.archive",
    action="read",
)
OWN_CHART_ENCOUNTER = SearchSignal(
    name="med_records.own_chart_encounter",
    owner_app="med_records",
    concept=CONCEPT,
    providers=("med_records.charts",),
    annotate=annotate_own_encounter,
    order=20,
    table_key="med_records.archive",
    action="read",
)


def register() -> None:
    register_search_provider(CHARTS)
    register_search_signal(OWN_ENCOUNTER)
    register_search_signal(OWN_CHART_ENCOUNTER)
