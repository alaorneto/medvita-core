"""The interface slots of the patient page (#175): what other apps put on it through the core.

``med_patients`` declares six slots of the core (``skeleton.system.slots``) in ``ready()``; any app
fills them with ``contribute(SlotContribution(slot="med_patients.<slug>", ...))`` by name only,
without importing this app. The names, kinds and subject are the public contract of the app
(``docs/service-api.md``): renaming one silently switches its contributions off.

| Slot | Kind | Where |
|---|---|---|
| ``med_patients.header_highlights`` | highlight | In the one patient header, after age and status, on every tab |
| ``med_patients.notices`` | notice | Right below the header, on every tab |
| ``med_patients.summary`` | panel | The "Resumo" tab |
| ``med_patients.tabs`` | tab | The row of tabs |
| ``med_patients.actions`` | action | The buttons of the header on "Resumo" and "Linha do tempo" (#461); the first is the main one |
| ``med_patients.privacy`` | panel | "Cadastro › Privacidade", between the restriction and the report (#461) |

The subject is only the patient's ``sysid`` (``patient_id``). Highlights and notices are drawn by
the core (``{% render_slot %}`` in ``_patient_header.html``); the panels, tabs and actions keep the
page's own frame (the data-panel mark, the icon of the concept, the main action at the right end), so
the page reads them with the core's ``resolve_slot``, or lists them, and draws them itself.

``listed`` is the same filter the core applies (both apps effective in the organization, the
optional gate of the contribution, its ``visible``), through public services and without a
request: the service lists the tabs and panels of the page (``PatientService.page_tabs``,
``page_actions``, ``summary_panels``) for the other apps' tabs and for the tests. It never runs ``context``.

The deprecated ``register_patient_section`` and ``register_summary_panel`` (#178) turn their DTO
into the equivalent contribution here (``section_contribution``, ``summary_panel_contribution``),
named with the suffix of the slot so a tab and a panel of the same code do not collide.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.utils.translation import gettext_lazy

from skeleton.system.slots import Slot, SlotContribution

logger = logging.getLogger(__name__)

HEADER_HIGHLIGHTS = "med_patients.header_highlights"
NOTICES = "med_patients.notices"
SUMMARY = "med_patients.summary"
TABS = "med_patients.tabs"
ACTIONS = "med_patients.actions"
PRIVACY = "med_patients.privacy"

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
    # #461: what the person does next with the patient ("Marcar consulta", "Abrir o prontuário"), in the
    # header of the pages about the whole patient; the pages of each app keep their own main action.
    Slot(
        name=ACTIONS,
        owner_app="med_patients",
        kind="action",
        subject=("patient_id",),
        label=gettext_lazy("Ações do paciente"),
        description=gettext_lazy(
            "Botões do cabeçalho no Resumo e na Linha do tempo; o primeiro é a ação principal da página."
        ),
        audience="member",
        limit=4,
    ),
    # #461: what each app has to say about the privacy of the patient ("Quem leu o prontuário"), for who
    # manages the access to the registry; each ``context`` authorizes what it shows.
    Slot(
        name=PRIVACY,
        owner_app="med_patients",
        kind="panel",
        subject=("patient_id",),
        label=gettext_lazy("Privacidade do paciente"),
        description=gettext_lazy("Painéis da página Privacidade do cadastro, antes do relatório do titular."),
        audience="member",
        limit=4,
    ),
)
BY_NAME = {slot.name: slot for slot in SLOTS}

# The page code of a contribution is its name; the core keeps one name per contribution, so an app
# that adds a tab and a panel about the same thing tells them apart by these suffixes, left out of
# the code (the tab ``med_scheduling.appointments_tab`` is the tab ``med_scheduling.appointments``).
CODE_SUFFIXES = {TABS: "_tab", SUMMARY: "_panel", ACTIONS: "_action"}

# The concept whose icon (#144) a tab or a panel title of the suite shows, by page code. The core's
# contribution has no icon: a contribution of another app shows its label alone.
CONTRIBUTION_ICONS = {
    "med_scheduling.appointments": "appointment",
    "med_records.chart": "chart",
    "med_records.labs": "diagnosis",
    "med_records.allergies": "allergy",
    "med_finance.account": "charge",
    "med_finance.balance": "charge",
    "med_patients.coverage": "coverages",
    "med_patients.contact": "contact",
    "med_scheduling.book": "booking",
    "med_scheduling.history": "appointment",
    "med_records.open_chart": "chart",
    "med_records.reads": "audit",
}


# Names the summary page gives every panel template: a panel's values never override them.
RESERVED_PANEL_NAMES = frozenset({"panel", "organization_id", "patient_id", "request", "csrf_token"})
LEGACY_CODE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")


def declare_slots() -> None:
    """Called in ``ready()``: the slots of the patient page."""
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
    if slot.kind in ("tab", "action"):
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


def _shown(contribution: SlotContribution, *, actor: Any, **subject: UUID) -> bool:
    """``visible`` in a savepoint: a refusal hides the contribution, any other error hides and is logged."""
    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    from skeleton.service_api import Forbidden, NotFound, Unavailable

    if contribution.visible is None:
        return True
    try:
        with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
            return bool(contribution.visible(actor=actor, **subject))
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
    slot = BY_NAME.get(slot_name)
    if slot is None or not _declared(slot_name):
        return ()
    return offered(slot, actor=actor, **({} if patient_id is None else {"patient_id": patient_id}))


def offered(slot: Slot, *, actor: Any, **subject: UUID) -> tuple[SlotContribution, ...]:
    """``listed`` for any slot of this app (#460): with no ``subject``, ``visible`` is not asked."""
    from skeleton.service_api.applications import ApplicationService

    applications = ApplicationService()
    enabled: dict[str, bool] = {}
    capabilities: list[tuple[str, ...]] = []
    shown = []
    for contribution in _candidates(slot.name):
        if len(shown) >= slot.limit:
            break
        app = contribution.owner_app
        if app not in enabled:
            enabled[app] = applications.is_enabled(actor=actor, app_id=app)
        if not enabled[app] or not _fits(slot, contribution):
            continue
        if not _passes_gate(contribution, actor=actor, capabilities=capabilities):
            continue
        if subject and not _shown(contribution, actor=actor, **subject):
            continue
        shown.append(contribution)
    return tuple(shown)


def panel_values(*, actor: Any, patient_id: UUID, code: str) -> dict[str, Any] | None:
    """What the panel ``code`` of the "Resumo" tab shows for the actor (``summary_panel_context``).

    The panel's ``context`` runs without a request, in a savepoint, with the actor's access. ``None``
    when no panel of an active app has that code, when ``context`` is refused, fails, has nothing to
    show or returns something that is not a mapping of names (logged by name and error type only).
    """
    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    from skeleton.service_api import Forbidden, NotFound, Unavailable
    from skeleton.service_api.applications import ApplicationService

    contribution = next((item for item in _candidates(SUMMARY) if page_code(item) == code), None)
    if contribution is None or contribution.context is None:
        return None
    if not ApplicationService().is_enabled(actor=actor, app_id=contribution.owner_app):
        return None
    try:
        with transaction.atomic():  # A failed query of the app never breaks the caller's transaction.
            values = contribution.context(request=None, actor=actor, patient_id=patient_id)
    except (PermissionDenied, NotFound, Forbidden, Unavailable):
        return None
    except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the patient page
        logger.warning(
            "med_patients.contribution_failed", extra={"contribution": contribution.name, "error": type(exc).__name__}
        )
        return None
    if values is None:
        return None
    if not isinstance(values, Mapping) or not all(
        isinstance(name, str) and name.isidentifier() and name not in RESERVED_PANEL_NAMES for name in values
    ):
        logger.warning(
            "med_patients.contribution_failed", extra={"contribution": contribution.name, "error": "context"}
        )
        return None
    return dict(values)


# ----------------------------------------------------------------- deprecated registries (#178)


@dataclass(frozen=True)
class LegacyPanelContext:
    """The ``context`` of a panel of the deprecated ``register_summary_panel``.

    The old ``context(actor=..., patient_id=...)`` takes no request; a panel that had none shows its
    template with no values of its own (``{}``), as before. Two of these are equal when they run the
    same callable, so registering the same panel again is accepted.
    """

    function: Callable[..., Any] | None = None

    def __call__(self, *, actor: Any, request: Any = None, **subject: UUID) -> Any:
        if self.function is None:
            return {}
        return self.function(actor=actor, **subject)


def _owner(code: str) -> str:
    return code.split(".", 1)[0]


def section_contribution(section: Any) -> SlotContribution:
    """The contribution to ``med_patients.tabs`` equivalent to a ``PatientSection``: ``<code>_tab``.

    Label, order, ``visible`` and route are the section's; its page code is the section's code.
    """
    return SlotContribution(
        slot=TABS,
        name=section.code + CODE_SUFFIXES[TABS],
        owner_app=_owner(section.code),
        label=section.label,
        order=section.order,
        visible=section.visible,
        url_name=section.url_name,
    )


def summary_panel_contribution(panel: Any) -> SlotContribution:
    """The contribution to ``med_patients.summary`` equivalent to a ``SummaryPanel``: ``<code>_panel``.

    Label, order, ``visible`` and template are the panel's; its ``context`` runs through
    ``LegacyPanelContext``; its page code is the panel's code.
    """
    return SlotContribution(
        slot=SUMMARY,
        name=panel.code + CODE_SUFFIXES[SUMMARY],
        owner_app=_owner(panel.code),
        label=panel.label,
        order=panel.order,
        visible=panel.visible,
        context=LegacyPanelContext(panel.context),
        template=panel.template,
    )


def contribute_legacy(
    kind: str, code: Any, build: Callable[[], SlotContribution], *, caller: str | None, icon: str
) -> None:
    """Register what a deprecated registry received as the equivalent slot contribution.

    The rules of the old registry stay: a code ``<app_label>.<name>`` of the calling app, the same
    item again accepted, another one under the same code refused (``ValueError``). The item's icon
    goes to ``CONTRIBUTION_ICONS`` by page code, unless the suite already gives one.
    """
    from django.core.exceptions import ImproperlyConfigured

    from skeleton.system.slots import contribute

    if not isinstance(code, str) or not LEGACY_CODE.fullmatch(code):
        raise ValueError(f"{kind}: code must look like '<app_label>.<name>' (got {code!r}).")
    if caller is not None and _owner(code) != caller:
        raise ValueError(f"{kind}: {caller} cannot register {code!r}, which belongs to {_owner(code)}.")
    try:
        contribute(build())
    except ImproperlyConfigured as error:
        raise ValueError(f"{kind}: {code!r} cannot be registered: {error}") from None
    if icon:
        CONTRIBUTION_ICONS.setdefault(code, icon)
