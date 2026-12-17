"""The charges and suppliers in the core's global search (#315, #392; docs/extension-points.md#busca-global).

Two providers, each through ``FinanceService`` with the actor, in the request's tenant context:

- ``med_finance.charges`` ("Contas", concept ``med_finance.charge``): the charge whose number is
  the term (``C123`` or ``C00000123``). The detail is the patient's name (read through
  ``PatientService``, only when the actor reads the registry) and the situation; it opens the
  charge's page. By the patient, the person goes through the group "Pacientes" and the patient's
  tab Financeiro.
- ``med_finance.suppliers`` ("Fornecedores", concept ``med_finance.supplier``): the suppliers of
  the wallets the actor reads whose name has the term, or whose CNPJ or CPF starts with its digits;
  it opens the supplier's page.

Both providers carry ``ref`` and ``concept`` on every hit and register ``resolve`` for recent
accesses (#392), sharing the same hit-formatting helpers. The core calls them only with the app
effective and the read permission on the desks or on the wallets (the gates). Nothing of what they
return is logged.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from typing import Any
from uuid import UUID

from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy, ngettext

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

PATIENT_CONCEPT = "med_patients.patient"
CHARGE_CONCEPT = "med_finance.charge"
SUPPLIER_CONCEPT = "med_finance.supplier"
CHARGE_CODE = re.compile(r"[Cc](\d{1,8})")
SUPPLIER_QUERY = 100  # The longest query ``FinanceService.suppliers`` takes.


def charge_code(term: str) -> str:
    """The charge number the term names (``C00000123``), or ``""`` when it names none."""
    match = CHARGE_CODE.fullmatch(term.strip())
    return f"C{int(match[1]):08d}" if match else ""


def _charge_hits(actor: Any, items: tuple[Any, ...]) -> tuple[ProviderHit, ...]:
    """Build hits for a batch of charges, shared by global search and recent accesses."""
    from applications.med_patients.service_api import PatientService

    from .models import Charge

    if not items:
        return ()
    try:
        names = {
            patient.sysid: patient.display_name
            for patient in PatientService().summaries(
                actor=actor, patient_ids=tuple(dict.fromkeys(item.patient_id for item in items))
            )
        }
    except (Forbidden, NotFound):  # Whoever reads the desk but not the registry sees no name.
        names = {}
    organization_id = current_context().organization_id
    return tuple(
        ProviderHit(
            label=item.code,
            url=reverse("med_finance:charge", kwargs={"organization_id": organization_id, "charge_id": item.sysid}),
            detail=" · ".join(
                part for part in (names.get(item.patient_id, ""), str(Charge.Status(item.status).label)) if part
            ),
            ref=item.sysid,
            concept=CHARGE_CONCEPT,
        )
        for item in items
    )


def search_charges(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """The readable charge whose number is the term."""
    from .service_api import FinanceService

    code = charge_code(term)
    if not code:
        return ProviderResults(hits=())
    page = FinanceService().charges(actor=actor, code=code, page_size=limit)
    if not page.items:
        return ProviderResults(hits=())
    return ProviderResults(hits=_charge_hits(actor, page.items), has_more=page.next_cursor is not None)


def resolve_charges(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, ProviderHit]:
    """Resolve recent charge accesses in batch; unreadable or deleted charges drop out."""
    from .service_api import FinanceService

    if not refs:
        return {}
    items = FinanceService().charges_by_id(actor=actor, charge_ids=tuple(refs)[:50])
    return {hit.ref: hit for hit in _charge_hits(actor, items) if hit.ref is not None}


def supplier_hit(organization_id: Any, supplier: Any) -> ProviderHit:
    """One supplier result, shared by global search and recent accesses."""
    return ProviderHit(
        label=supplier.name,
        url=reverse("med_finance:supplier", kwargs={"organization_id": organization_id, "supplier_id": supplier.sysid}),
        detail="" if supplier.is_active else gettext("Inativo"),
        ref=supplier.sysid,
        concept=SUPPLIER_CONCEPT,
    )


def search_suppliers(*, actor: Any, term: str, limit: int) -> ProviderResults:
    """Suppliers of the readable wallets whose name has the term or whose document starts with its digits."""
    from .service_api import FinanceService

    suppliers = FinanceService().suppliers(actor=actor, query=term[:SUPPLIER_QUERY])
    organization_id = current_context().organization_id
    hits = tuple(supplier_hit(organization_id, supplier) for supplier in suppliers[:limit])
    return ProviderResults(hits=hits, has_more=len(suppliers) > limit)


def resolve_suppliers(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, ProviderHit]:
    """Resolve recent supplier accesses in batch; unreadable or deleted suppliers drop out."""
    from .service_api import FinanceService

    if not refs:
        return {}
    suppliers = FinanceService().suppliers_by_id(actor=actor, supplier_ids=tuple(refs)[:50])
    organization_id = current_context().organization_id
    return {supplier.sysid: supplier_hit(organization_id, supplier) for supplier in suppliers}


def patient_due_signal(info: Any) -> Signal | None:
    """Turn one ``PatientDueInfo`` into a status pill and weight (#394), never carrying money amounts."""
    if info.state == "overdue":
        return Signal(HitBadge(gettext("Conta vencida"), "danger"), 55)
    if info.state == "due_today":
        return Signal(HitBadge(gettext("Conta vence hoje"), "warning"), 45)
    if info.state == "open":
        return Signal(HitBadge(gettext("Conta em aberto"), "warning"), 40)
    return None


def charge_due_signal(charge: Any, *, on: date) -> Signal | None:
    """Status pill and weight for an open charge due on or before ``on`` (#394); never carries money amounts."""
    from .models import Charge

    if charge.status not in (Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID):
        return None
    if charge.due_date < on:
        days = (on - charge.due_date).days
        text = ngettext("Vencida há %(days)d dia", "Vencida há %(days)d dias", days) % {"days": days}
        return Signal(HitBadge(text, "danger"), 55)
    if charge.due_date == on:
        return Signal(HitBadge(gettext("Vence hoje"), "warning"), 45)
    return None


def supplier_due_signal(info: Any) -> Signal | None:
    """Turn one ``SupplierDueInfo`` into a status pill and weight (#394), never carrying money amounts."""
    if info.state == "overdue":
        return Signal(HitBadge(gettext("Pagamento vencido"), "danger"), 55)
    if info.state == "due_today":
        return Signal(HitBadge(gettext("Pagamento vence hoje"), "warning"), 45)
    return None


def annotate_patient_charges(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal ``med_finance.patient_charges`` (#394): overdue, due today or open charges."""
    from .service_api import FinanceService

    if not refs:
        return {}
    out: dict[UUID, Signal] = {}
    for info in FinanceService().patients_due(actor=actor, patient_ids=tuple(refs)[:20]):
        signal = patient_due_signal(info)
        if signal is not None:
            out[info.patient_id] = signal
    return out


def annotate_charge_due(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal ``med_finance.charge_due`` (#394): overdue days or due today on charges."""
    from applications.med_patients.service_api import clinic_today

    from .service_api import FinanceService

    if not refs:
        return {}
    today = clinic_today(actor=actor)
    out: dict[UUID, Signal] = {}
    for charge in FinanceService().charges_by_id(actor=actor, charge_ids=tuple(refs)[:20]):
        signal = charge_due_signal(charge, on=today)
        if signal is not None:
            out[charge.sysid] = signal
    return out


def annotate_supplier_due(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    """Context signal ``med_finance.supplier_due`` (#394): overdue or due-today payable bills."""
    from .service_api import FinanceService

    if not refs:
        return {}
    out: dict[UUID, Signal] = {}
    for info in FinanceService().suppliers_due(actor=actor, supplier_ids=tuple(refs)[:20]):
        signal = supplier_due_signal(info)
        if signal is not None:
            out[info.supplier_id] = signal
    return out


CHARGES = SearchProvider(
    name="med_finance.charges",
    owner_app="med_finance",
    label=gettext_lazy("Contas"),
    search=search_charges,
    order=50,
    table_key="med_finance.cashdesk",
    action="read",
    concept=CHARGE_CONCEPT,
    resolve=resolve_charges,
)
SUPPLIERS = SearchProvider(
    name="med_finance.suppliers",
    owner_app="med_finance",
    label=gettext_lazy("Fornecedores"),
    search=search_suppliers,
    order=60,
    table_key="med_finance.payablewallet",
    action="read",
    concept=SUPPLIER_CONCEPT,
    resolve=resolve_suppliers,
)
PATIENT_CHARGES = SearchSignal(
    name="med_finance.patient_charges",
    owner_app="med_finance",
    concept=PATIENT_CONCEPT,
    providers=("med_patients.patients",),
    annotate=annotate_patient_charges,
    order=40,
    table_key="med_finance.cashdesk",
    action="read",
)
CHARGE_DUE = SearchSignal(
    name="med_finance.charge_due",
    owner_app="med_finance",
    concept=CHARGE_CONCEPT,
    providers=("med_finance.charges",),
    annotate=annotate_charge_due,
    order=40,
    table_key="med_finance.cashdesk",
    action="read",
)
SUPPLIER_DUE = SearchSignal(
    name="med_finance.supplier_due",
    owner_app="med_finance",
    concept=SUPPLIER_CONCEPT,
    providers=("med_finance.suppliers",),
    annotate=annotate_supplier_due,
    order=40,
    table_key="med_finance.payablewallet",
    action="read",
)


def register() -> None:
    register_search_provider(CHARGES)
    register_search_provider(SUPPLIERS)
    register_search_signal(PATIENT_CHARGES)
    register_search_signal(CHARGE_DUE)
    register_search_signal(SUPPLIER_DUE)
