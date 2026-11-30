"""The interface slots of the patient page (#175): what other apps put on it through the core.

``med_patients`` declares four slots of the core (``skeleton.system.slots``) in ``ready()``; any app
fills them with ``contribute(SlotContribution(slot="med_patients.<slug>", ...))`` by name only,
without importing this app. The names, kinds and subject are the public contract of the app
(``docs/service-api.md``): renaming one silently switches its contributions off.

| Slot | Kind | Where |
|---|---|---|
| ``med_patients.header_highlights`` | highlight | In the one patient header, after age and status, on every tab |
| ``med_patients.notices`` | notice | Right below the header, on every tab |
| ``med_patients.summary`` | panel | The "Resumo" tab |
| ``med_patients.tabs`` | tab | The row of tabs |

The subject is only the patient's ``sysid`` (``patient_id``). Highlights and notices are drawn by
the core (``{% render_slot %}`` in ``_patient_header.html``); the panels and tabs keep the page's
own frame (the data-panel mark, the icon of the concept), so the page reads them with the core's
``resolve_slot`` and draws them itself.

``listed`` is the same filter the core applies (both apps effective in the organization, the
optional gate of the contribution, its ``visible``), through public services and without a
request: the service lists the tabs and panels of the page (``PatientService.page_tabs``,
``summary_panels``) for the other apps' tabs and for the tests. It never runs ``context``.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from django.utils.translation import gettext_lazy

from skeleton.system.slots import Slot, SlotContribution

logger = logging.getLogger(__name__)

HEADER_HIGHLIGHTS = "med_patients.header_highlights"
NOTICES = "med_patients.notices"
SUMMARY = "med_patients.summary"
TABS = "med_patients.tabs"

SLOTS = (
    Slot(
        name=HEADER_HIGHLIGHTS,
        owner_app="med_patients",
        kind="highlight",
        subject=("patient_id",),
        label=gettext_lazy("Destaques do paciente"),
        description=gettext_lazy("Indicadores curtos no cabeçalho do paciente, depois da idade e da situação."),
        audience="member",
        limit=6,
    ),
    Slot(
        name=NOTICES,
        owner_app="med_patients",
        kind="notice",
        subject=("patient_id",),
        label=gettext_lazy("Avisos do paciente"),
        description=gettext_lazy("Situações que pedem atenção, logo abaixo do cabeçalho do paciente."),
        audience="member",
        limit=6,
    ),
    Slot(
        name=SUMMARY,
        owner_app="med_patients",
        kind="panel",
        subject=("patient_id",),
        label=gettext_lazy("Resumo do paciente"),
        description=gettext_lazy("Painéis da aba Resumo, a primeira da página do paciente."),
        audience="member",
        limit=12,
    ),
    Slot(
        name=TABS,
        owner_app="med_patients",
        kind="tab",
        subject=("patient_id",),
        label=gettext_lazy("Abas do paciente"),
        description=gettext_lazy("Abas da página do paciente, entre o Resumo e as do cadastro."),
        audience="member",
        limit=12,
    ),
)
BY_NAME = {slot.name: slot for slot in SLOTS}

# The page code of a contribution is its name; the core keeps one name per contribution, so an app
# that adds a tab and a panel about the same thing tells them apart by these suffixes, left out of
# the code (the tab ``med_scheduling.appointments_tab`` is the tab ``med_scheduling.appointments``).
CODE_SUFFIXES = {TABS: "_tab", SUMMARY: "_panel"}

# The concept whose icon (#144) a tab or a panel title of the suite shows, by page code. The core's
# contribution has no icon: a contribution of another app shows its label alone.
CONTRIBUTION_ICONS = {
    "med_scheduling.appointments": "appointment",
    "med_records.chart": "chart",
    "med_records.allergies": "allergy",
    "med_finance.account": "charge",
    "med_finance.balance": "charge",
    "med_patients.coverage": "coverages",
}


def declare_slots() -> None:
    """Called in ``ready()``: the four slots of the patient page."""
    from skeleton.system.slots import declare_slot

    for slot in SLOTS:
        declare_slot(slot)


def page_code(contribution: SlotContribution) -> str:
    """The code the page and the DTOs give a contribution (``PatientSectionInfo.code``, ``data-panel``)."""
    suffix = CODE_SUFFIXES.get(contribution.slot, "")
    name = contribution.name
    return name[: -len(suffix)] if suffix and name.endswith(suffix) and len(name) > len(suffix) else name


def icon_of(contribution: SlotContribution) -> str:
    return CONTRIBUTION_ICONS.get(page_code(contribution), "")


def _declared(slot_name: str) -> bool:
    from skeleton.service_api.inspection import app_slots

    found = app_slots().get("med_patients")
    return found is not None and any(slot.name == slot_name for slot in found.slots)


def _candidates(slot_name: str) -> list[SlotContribution]:
    from skeleton.service_api.inspection import app_slots

    rows = [item for found in app_slots().values() for item in found.contributions if item.slot == slot_name]
    return sorted(rows, key=lambda item: (item.order, item.name))


def _fits(slot: Slot, contribution: SlotContribution) -> bool:
    """The part a contribution of the slot's kind needs (the core's check E056 reports the rest)."""
    if slot.kind == "panel":
        return bool(contribution.template) and contribution.context is not None
    if slot.kind == "tab":
        return bool(contribution.url_name)
    return contribution.context is not None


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


def _shown(contribution: SlotContribution, *, actor: Any, patient_id: UUID) -> bool:
    """``visible`` in a savepoint: a refusal hides the contribution, any other error hides and is logged."""
    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    from skeleton.service_api import Forbidden, NotFound, Unavailable

    if contribution.visible is None:
        return True
    try:
        with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
            return bool(contribution.visible(actor=actor, patient_id=patient_id))
    except (PermissionDenied, NotFound, Forbidden, Unavailable):
        return False
    except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the patient page
        logger.warning(
            "med_patients.contribution_failed", extra={"contribution": contribution.name, "error": type(exc).__name__}
        )
        return False


def listed(slot_name: str, *, actor: Any, patient_id: UUID | None) -> tuple[SlotContribution, ...]:
    """The contributions to ``slot_name`` the actor would see, by ``order`` then name, cut at the slot's limit.

    Both apps effective in the organization, the gate passed and, with a ``patient_id``, ``visible``
    true. Empty for a slot that is not declared (the tests that start without contributions).
    Requires the actor's tenant context; runs no ``context``.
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
        if not enabled[app] or not _fits(slot, contribution):
            continue
        if not _passes_gate(contribution, actor=actor, capabilities=capabilities):
            continue
        if patient_id is not None and not _shown(contribution, actor=actor, patient_id=patient_id):
            continue
        shown.append(contribution)
    return tuple(shown)
