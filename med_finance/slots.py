"""The interface slots of the finance screens (#177): the panels other apps put on them through the core.

``med_finance`` declares five slots of the core (``skeleton.system.slots``) in ``ready()``; any app
fills them with ``contribute(SlotContribution(slot="med_finance.<slug>", ...))`` by name only,
without importing this app. The names, kinds and subjects are the public contract of the app
(``docs/service-api.md``): renaming one silently switches its contributions off.

| Slot | Kind | Subject | Where |
|---|---|---|---|
| ``med_finance.charge_panels`` | panel | ``charge_id`` | Charge page, right after "Receber" (#465) |
| ``med_finance.charge_side_panels`` | panel | ``charge_id`` | Side column of the charge page (#465) |
| ``med_finance.receipt_panels`` | panel | ``receipt_id`` | Side column of the receipt page (never on the printout) |
| ``med_finance.tabs`` | tab | ``organization_id`` | Tabs of the finance, after "Contas a pagar" (#465) |
| ``med_finance.patient_views`` | tab | ``patient_id`` | Views of the tab "Financeiro" of the patient, after "Contas" (#466) |

"Pagamento online", which receives, belongs beside "Receber"; what is only told of the charge (the
invoice, the health receipt) belongs in the side column.

The views of the patient's tab show, as a second level under it, only when an app fills them. The app draws
its own page with the same header and includes ``med_finance/_patient_views.html``, the same second level.

The subject is only the ``sysid``. The pages already require reading the cash desk (who does not
read it gets 404), so a panel shows only to who reads it; each contribution still authorizes what
it shows through its own app's service. The panels keep the page's own frame (``views._panels``),
by ``order``.

``listed`` is the same filter the core applies (both apps effective, the optional gate, ``visible``)
through public services and without a request, and ``panel_rows`` runs the ``context`` of what it
lists: ``FinanceService.charge_panels`` and ``receipt_panels`` answer with them.

The deprecated ``register_charge_panel`` and ``register_receipt_panel`` (#178) turn their DTO into
the equivalent contribution here (``panel_contribution``): ``<code>_charge`` or ``<code>_receipt``,
so one code may still name a panel of each page, with the DTO's code as the page code. A link panel
(``url_name``) becomes a panel drawn by ``LINK_TEMPLATE``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.utils.translation import gettext_lazy

from skeleton.system.slots import Slot, SlotContribution

logger = logging.getLogger(__name__)

APP_LABEL = "med_finance"
FAILED_EVENT = "med_finance.contribution_failed"

CHARGE_PANELS = "med_finance.charge_panels"
CHARGE_SIDE_PANELS = "med_finance.charge_side_panels"
RECEIPT_PANELS = "med_finance.receipt_panels"
TABS = "med_finance.tabs"
PATIENT_VIEWS = "med_finance.patient_views"

SLOTS = (
    Slot(
        name=CHARGE_PANELS,
        owner_app="med_finance",
        kind="panel",
        subject=("charge_id",),
        label=gettext_lazy("Painéis da conta"),
        description=gettext_lazy("Painéis da página da conta, logo depois de Receber."),
        audience="member",
        limit=12,
    ),
    Slot(
        name=CHARGE_SIDE_PANELS,
        owner_app="med_finance",
        kind="panel",
        subject=("charge_id",),
        label=gettext_lazy("Painéis ao lado da conta"),
        description=gettext_lazy("Painéis da coluna ao lado da conta: a nota fiscal, por exemplo."),
        audience="member",
        limit=6,
    ),
    Slot(
        name=RECEIPT_PANELS,
        owner_app="med_finance",
        kind="panel",
        subject=("receipt_id",),
        label=gettext_lazy("Painéis do recibo"),
        description=gettext_lazy("Painéis da coluna ao lado do recibo; nunca na impressão."),
        audience="member",
        limit=12,
    ),
    Slot(
        name=TABS,
        owner_app="med_finance",
        kind="tab",
        subject=("organization_id",),
        label=gettext_lazy("Abas do financeiro"),
        description=gettext_lazy("Abas depois de Contas a pagar: a conciliação, por exemplo."),
        audience="member",
        limit=2,
    ),
    Slot(
        name=PATIENT_VIEWS,
        owner_app="med_finance",
        kind="tab",
        subject=("patient_id",),
        label=gettext_lazy("Vistas do financeiro do paciente"),
        description=gettext_lazy("Vistas da aba Financeiro do paciente, depois de Contas: os pacotes, por exemplo."),
        audience="member",
        limit=3,
    ),
)
BY_NAME = {slot.name: slot for slot in SLOTS}
# The suffix a deprecated panel's contribution takes, by slot (#178).
LEGACY_SUFFIXES = {CHARGE_PANELS: "_charge", RECEIPT_PANELS: "_receipt"}
# What a deprecated link panel draws: "Abrir", to the app's page.
LINK_TEMPLATE = "med_finance/_panel_link.html"


def declare_slots() -> None:
    """Called in ``ready()``: the slots of the finance screens."""
    from skeleton.system.slots import declare_slot

    for slot in SLOTS:
        declare_slot(slot)


def page_code(contribution: SlotContribution) -> str:
    """The code the page and ``PanelInfo`` give a panel: its name, or the code of a deprecated panel."""
    context = contribution.context
    return context.code if isinstance(context, LegacyPanel) else contribution.name


def _candidates(slot_name: str) -> list[SlotContribution]:
    from skeleton.service_api.inspection import app_slots

    rows = [item for found in app_slots().values() for item in found.contributions if item.slot == slot_name]
    return sorted(rows, key=lambda item: (item.order, item.name))


def _declared(slot_name: str) -> bool:
    from skeleton.service_api.inspection import app_slots

    found = app_slots().get(APP_LABEL)
    return found is not None and any(slot.name == slot_name for slot in found.slots)


def _passes_gate(contribution: SlotContribution, *, actor: Any, capabilities: list[tuple[str, ...]]) -> bool:
    from skeleton.service_api.access import AccessService

    if contribution.table_key and not AccessService().can(
        actor=actor, action=contribution.action, table_key=contribution.table_key
    ):
        return False
    if contribution.capability:
        if not capabilities:
            capabilities.append(AccessService().capabilities(actor=actor))
        if contribution.capability not in capabilities[0]:
            return False
    return True


def _run(contribution: SlotContribution, function: Callable[..., Any], **arguments: Any) -> tuple[bool, Any]:
    """Run ``visible`` or ``context`` in a savepoint: a refusal gives ``(False, None)``, an error too, logged."""
    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    from skeleton.service_api import Forbidden, NotFound, Unavailable

    try:
        with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
            return True, function(**arguments)
    except (PermissionDenied, NotFound, Forbidden, Unavailable):
        return False, None
    except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the page
        logger.warning(FAILED_EVENT, extra={"contribution": contribution.name, "error": type(exc).__name__})
        return False, None


def listed(slot_name: str, *, actor: Any, **subject: UUID) -> tuple[SlotContribution, ...]:
    """The panels of ``slot_name`` the actor would see, by ``order`` then name, cut at the slot's limit.

    Both apps effective in the organization, a template and a context, the gate passed and
    ``visible`` true. Empty for a slot that is not declared. Requires the actor's tenant context;
    runs no ``context``.
    """
    from skeleton.service_api.applications import ApplicationService

    slot = BY_NAME.get(slot_name)
    if slot is None or not _declared(slot_name):
        return ()
    applications = ApplicationService()
    enabled: dict[str, bool] = {}
    capabilities: list[tuple[str, ...]] = []
    shown = []
    for contribution in _candidates(slot_name):
        if len(shown) >= slot.limit:
            break
        app = contribution.owner_app
        if app not in enabled:
            enabled[app] = applications.is_enabled(actor=actor, app_id=app)
        if not enabled[app] or not contribution.template or contribution.context is None:
            continue
        if not _passes_gate(contribution, actor=actor, capabilities=capabilities):
            continue
        if contribution.visible is not None:
            ok, visible = _run(contribution, contribution.visible, actor=actor, **subject)
            if not (ok and visible):
                continue
        shown.append(contribution)
    return tuple(shown)


def panel_rows(slot_name: str, *, actor: Any, **subject: UUID) -> list[tuple[SlotContribution, dict[str, Any]]]:
    """``listed`` with what each ``context`` returns, run without a request: the panels with something to show.

    A ``context`` that is refused, fails, returns ``None`` or does not return a mapping leaves the
    panel out (a failure is logged by name and error type only).
    """
    rows = []
    for contribution in listed(slot_name, actor=actor, **subject):
        ok, values = _run(contribution, contribution.context, request=None, actor=actor, **subject)
        if not ok or values is None:
            continue
        if not isinstance(values, Mapping):
            logger.warning(FAILED_EVENT, extra={"contribution": contribution.name, "error": "context"})
            continue
        rows.append((contribution, dict(values)))
    return rows


# ----------------------------------------------------------------- deprecated registries (#178)


@dataclass(frozen=True)
class LegacyPanel:
    """The ``context`` of a panel of a deprecated panel registry of this app.

    It carries the panel's code (the page code) and runs the old ``context(actor=..., <target>=...)``,
    without the request; a panel that had none shows its template with no values of its own. A link
    panel (``url_name``) adds ``panel_url``: the route with the organization and the ``sysid``, as
    before. Two of these are equal when they hold the same panel, so registering it again is accepted.
    """

    code: str
    function: Callable[..., Any] | None = None
    url_name: str = ""

    def __call__(self, *, actor: Any, request: Any = None, **subject: UUID) -> Any:
        values = {} if self.function is None else self.function(actor=actor, **subject)
        if not self.url_name:
            return values
        from django.urls import reverse

        from skeleton.tenancy.context import current_context

        url = reverse(self.url_name, args=(current_context().organization_id, *subject.values()))
        return {**dict(values or {}), "panel_url": url}


def panel_contribution(slot_name: str, panel: Any) -> SlotContribution:
    """The contribution to ``slot_name`` equivalent to a panel DTO of the deprecated registries.

    Named ``<code>`` plus the slot's suffix, with the panel's label, order and ``visible``; its
    template, or ``LINK_TEMPLATE`` for a link; its ``context`` through ``LegacyPanel``.
    """
    return SlotContribution(
        slot=slot_name,
        name=panel.code + LEGACY_SUFFIXES[slot_name],
        owner_app=panel.code.split(".", 1)[0],
        label=panel.label,
        order=panel.order,
        visible=panel.visible,
        context=LegacyPanel(panel.code, panel.context, panel.url_name),
        template=panel.template or LINK_TEMPLATE,
    )


def contribute_legacy(kind: str, slot_name: str, panel: Any, *, caller: str | None) -> None:
    """Register a deprecated panel as its slot contribution, with the rules of the old registry.

    A code ``<app_label>.<name>`` of the calling app; the same panel again accepted, another one
    under the same code refused (``ValueError``).
    """
    from django.core.exceptions import ImproperlyConfigured

    from skeleton.system.slots import contribute

    from .extension import check_code

    check_code(kind, panel.code, caller)
    try:
        contribute(panel_contribution(slot_name, panel))
    except ImproperlyConfigured as error:
        raise ValueError(f"{kind}: {panel.code!r} cannot be registered: {error}") from None
