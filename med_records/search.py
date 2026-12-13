"""The charts in the core's global search (#315; docs/extension-points.md#busca-global).

The provider ``med_records.charts`` ("Prontuários") finds the patients the term finds in the
registry (``PatientService.lookup``: name, social name, guardian, code, CPF or the end of a phone)
and keeps those with a chart in an archive the actor reads clinically
(``RecordsService.charted_patients``, #218). Each hit is the patient's name, the code as detail,
and the patient's chart page. Nothing of the chart's content is read: being in the results opens no
chart and writes nothing to the access trail; opening the page does, as always.

Recepção, Financeiro and Administrador da clínica read no archive clinically, so they never get the
group, whatever the gate says (the setup gives the table permission of the archive to every member).
It runs in the request's tenant context with the actor; nothing of what it returns is logged.
"""

from __future__ import annotations

from typing import Any

from django.urls import reverse
from django.utils.translation import gettext_lazy

from skeleton.system.search_providers import ProviderHit, ProviderResults, SearchProvider, register_search_provider
from skeleton.tenancy.context import current_context

PAGE = 50  # Patients the registry search returns per round.
ROUNDS = 3  # At most 150 patients of the registry are checked for a chart per search.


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
    hits = tuple(
        ProviderHit(
            label=patient.display_name,
            url=reverse(
                "med_records:patient_section", kwargs={"organization_id": organization_id, "patient_id": patient.sysid}
            ),
            detail=patient.code,
        )
        for patient in found[:limit]
    )
    return ProviderResults(hits=hits, has_more=more or len(found) > limit)


CHARTS = SearchProvider(
    name="med_records.charts",
    owner_app="med_records",
    label=gettext_lazy("Prontuários"),
    search=search_charts,
    order=40,
    table_key="med_records.archive",
    action="read",
)


def register() -> None:
    register_search_provider(CHARTS)
