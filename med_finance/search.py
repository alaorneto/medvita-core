"""The charges and suppliers in the core's global search (#315; docs/extension-points.md#busca-global).

Two providers, each through ``FinanceService`` with the actor, in the request's tenant context:

- ``med_finance.charges`` ("Contas"): the charge whose number is the term (``C123`` or
  ``C00000123``). The detail is the patient's name (read through ``PatientService``, only when the
  actor reads the registry) and the situation; it opens the charge's page. By the patient, the
  person goes through the group "Pacientes" and the patient's tab Financeiro.
- ``med_finance.suppliers`` ("Fornecedores"): the suppliers of the wallets the actor reads whose
  name has the term, or whose CNPJ or CPF starts with its digits; it opens the supplier's page.

The core calls them only with the app effective and the read permission on the desks or on the
wallets (the gates). Nothing of what they return is logged.
"""

from __future__ import annotations

import re
from typing import Any

from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy

from skeleton.service_api import Forbidden, NotFound
from skeleton.system.search_providers import ProviderHit, ProviderResults, SearchProvider, register_search_provider
from skeleton.tenancy.context import current_context

CHARGE_CODE = re.compile(r"[Cc](\d{1,8})")
SUPPLIER_QUERY = 100  # The longest query ``FinanceService.suppliers`` takes.


def charge_code(term: str) -> str:
    """The charge number the term names (``C00000123``), or ``""`` when it names none."""
    match = CHARGE_CODE.fullmatch(term.strip())
    return f"C{int(match[1]):08d}" if match else ""


def search_charges(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """The readable charge whose number is the term."""
    from applications.med_patients.service_api import PatientService

    from .models import Charge
    from .service_api import FinanceService

    code = charge_code(term)
    if not code:
        return ProviderResults(hits=())
    page = FinanceService().charges(actor=actor, code=code, page_size=limit)
    if not page.items:
        return ProviderResults(hits=())
    try:
        names = {
            patient.sysid: patient.display_name
            for patient in PatientService().summaries(
                actor=actor, patient_ids=tuple(dict.fromkeys(item.patient_id for item in page.items))
            )
        }
    except (Forbidden, NotFound):  # Whoever reads the desk but not the registry sees no name.
        names = {}
    organization_id = current_context().organization_id
    hits = tuple(
        ProviderHit(
            label=item.code,
            url=reverse("med_finance:charge", kwargs={"organization_id": organization_id, "charge_id": item.sysid}),
            detail=" · ".join(
                part for part in (names.get(item.patient_id, ""), str(Charge.Status(item.status).label)) if part
            ),
        )
        for item in page.items
    )
    return ProviderResults(hits=hits, has_more=page.next_cursor is not None)


def search_suppliers(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """Suppliers of the readable wallets whose name has the term or whose document starts with its digits."""
    from .service_api import FinanceService

    suppliers = FinanceService().suppliers(actor=actor, query=term[:SUPPLIER_QUERY])
    organization_id = current_context().organization_id
    hits = tuple(
        ProviderHit(
            label=supplier.name,
            url=reverse(
                "med_finance:supplier", kwargs={"organization_id": organization_id, "supplier_id": supplier.sysid}
            ),
            detail="" if supplier.is_active else gettext("Inativo"),
        )
        for supplier in suppliers[:limit]
    )
    return ProviderResults(hits=hits, has_more=len(suppliers) > limit)


CHARGES = SearchProvider(
    name="med_finance.charges",
    owner_app="med_finance",
    label=gettext_lazy("Contas"),
    search=search_charges,
    order=50,
    table_key="med_finance.cashdesk",
    action="read",
)
SUPPLIERS = SearchProvider(
    name="med_finance.suppliers",
    owner_app="med_finance",
    label=gettext_lazy("Fornecedores"),
    search=search_suppliers,
    order=60,
    table_key="med_finance.payablewallet",
    action="read",
)


def register() -> None:
    register_search_provider(CHARGES)
    register_search_provider(SUPPLIERS)
