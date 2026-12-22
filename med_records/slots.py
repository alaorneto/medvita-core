"""The interface slots of the records screens (#176): what other apps put on them through the core.

``med_records`` declares twelve slots of the core (``skeleton.system.slots``) in ``ready()``; any app
fills them with ``contribute(SlotContribution(slot="med_records.<slug>", ...))`` by name only,
without importing this app. The names, kinds and subjects are the public contract of the app
(``docs/service-api.md``): renaming one silently switches its contributions off.

| Slot | Kind | Subject | Where |
|---|---|---|---|
| ``med_records.clinical_highlights`` | highlight | ``patient_id``, ``chart_id`` | In the clinical strip, after the allergies |
| ``med_records.chart_overview`` | panel | ``patient_id``, ``chart_id`` | "Prontuário" tab, above the encounters |
| ``med_records.encounter_draft_actions`` | action | ``patient_id``, ``chart_id``, ``encounter_id`` | Draft editor, author only |
| ``med_records.encounter_panels`` | panel | ``encounter_id`` | Signed encounter |
| ``med_records.document_panels`` | panel | ``document_id`` | Issued document |
| ``med_records.report_panels`` | panel | ``report_id`` | Issued exam report (#359) |
| ``med_records.work_tabs`` | tab | ``organization_id`` | "Prontuário", between "Exames novos" and "Modelos" (#464) |
| ``med_records.drafts`` | panel | ``organization_id`` | "Meus rascunhos", below the own drafts (#464) |
| ``med_records.template_tabs`` | tab | ``organization_id`` | "Modelos", beside "Atendimentos e documentos" (#464) |
| ``med_records.chart_actions`` | action | ``patient_id``, ``chart_id`` | Header of the "Prontuário" tab (#464) |
| ``med_records.encounter_draft_panels`` | panel | ``patient_id``, ``chart_id``, ``encounter_id`` | Beside the draft (#464) |
| ``med_records.sign_review`` | panel | ``encounter_id`` | Review before signing, what goes along with it (#464) |

The subject is only ``sysid`` values. Highlights, the chart overview and the draft actions are drawn
by the core (``{% render_slot %}``); the panels of the signed encounter, of the issued document and
of the issued report keep the page's own frame (``views._panels``), by ``order``. Nothing is drawn
on the printouts.

``listed`` is the same filter the core applies (both apps effective, the optional gate, ``visible``)
through public services and without a request, and ``panel_rows`` runs the ``context`` of what it
lists: ``RecordsService.encounter_panels``, ``document_panels`` and ``report_panels`` answer with them.

The deprecated ``register_encounter_panel`` and ``register_document_panel`` (#178) turn their DTO
into the equivalent contribution here (``panel_contribution``): ``<code>_encounter`` or
``<code>_document``, so one code may still name a panel of each page, with the DTO's code as the
page code. A link panel (``url_name``) becomes a panel drawn by ``LINK_TEMPLATE``.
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

APP_LABEL = "med_records"
FAILED_EVENT = "med_records.contribution_failed"

CLINICAL_HIGHLIGHTS = "med_records.clinical_highlights"
CHART_OVERVIEW = "med_records.chart_overview"
ENCOUNTER_DRAFT_ACTIONS = "med_records.encounter_draft_actions"
ENCOUNTER_PANELS = "med_records.encounter_panels"
DOCUMENT_PANELS = "med_records.document_panels"
REPORT_PANELS = "med_records.report_panels"
WORK_TABS = "med_records.work_tabs"
DRAFTS = "med_records.drafts"
TEMPLATE_TABS = "med_records.template_tabs"
CHART_ACTIONS = "med_records.chart_actions"
ENCOUNTER_DRAFT_PANELS = "med_records.encounter_draft_panels"
SIGN_REVIEW = "med_records.sign_review"

SLOTS = (
    Slot(
        name=CLINICAL_HIGHLIGHTS,
        owner_app="med_records",
        kind="highlight",
        subject=("patient_id", "chart_id"),
        label=gettext_lazy("Destaques clínicos"),
        description=gettext_lazy(
            "Indicadores curtos na faixa clínica, depois das alergias: editor e página do atendimento, "
            "editor do documento, alergias e medicamentos."
        ),
        audience="member",
        limit=6,
    ),
    Slot(
        name=CHART_OVERVIEW,
        owner_app="med_records",
        kind="panel",
        subject=("patient_id", "chart_id"),
        label=gettext_lazy("Visão do prontuário"),
        description=gettext_lazy("Painéis da aba Prontuário, acima da lista de atendimentos."),
        audience="member",
        limit=6,
    ),
    Slot(
        name=ENCOUNTER_DRAFT_ACTIONS,
        owner_app="med_records",
        kind="action",
        subject=("patient_id", "chart_id", "encounter_id"),
        label=gettext_lazy("Ações do rascunho do atendimento"),
        description=gettext_lazy("Botões no cabeçalho do editor do atendimento em rascunho, só para o autor."),
        audience="member",
        limit=6,
    ),
    Slot(
        name=ENCOUNTER_PANELS,
        owner_app="med_records",
        kind="panel",
        subject=("encounter_id",),
        label=gettext_lazy("Painéis do atendimento assinado"),
        description=gettext_lazy("Painéis na página do atendimento assinado, depois do conteúdo do prontuário."),
        audience="member",
        limit=12,
    ),
    Slot(
        name=DOCUMENT_PANELS,
        owner_app="med_records",
        kind="panel",
        subject=("document_id",),
        label=gettext_lazy("Painéis do documento emitido"),
        description=gettext_lazy("Painéis na página do documento emitido, depois do texto."),
        audience="member",
        limit=12,
    ),
    Slot(
        name=REPORT_PANELS,
        owner_app="med_records",
        kind="panel",
        subject=("report_id",),
        label=gettext_lazy("Painéis do laudo emitido"),
        description=gettext_lazy(
            "Painéis na página do laudo emitido, depois do texto: assinatura ICP-Brasil, envio ao paciente."
        ),
        audience="member",
        limit=12,
    ),
    Slot(
        name=WORK_TABS,
        owner_app="med_records",
        kind="tab",
        subject=("organization_id",),
        label=gettext_lazy("Abas do Prontuário"),
        description=gettext_lazy(
            "Abas da rotina de quem atende, entre Exames novos e Modelos: o que mais espera por essa pessoa."
        ),
        audience="member",
        limit=3,
    ),
    Slot(
        name=DRAFTS,
        owner_app="med_records",
        kind="panel",
        subject=("organization_id",),
        label=gettext_lazy("Rascunhos de outras apps"),
        description=gettext_lazy(
            "Painéis em Meus rascunhos, depois dos atendimentos e documentos: o que a pessoa começou em outra app."
        ),
        audience="member",
        limit=4,
    ),
    Slot(
        name=TEMPLATE_TABS,
        owner_app="med_records",
        kind="tab",
        subject=("organization_id",),
        label=gettext_lazy("Vistas de Modelos"),
        description=gettext_lazy("Vistas ao lado de Atendimentos e documentos na aba Modelos."),
        audience="member",
        limit=3,
    ),
    Slot(
        name=CHART_ACTIONS,
        owner_app="med_records",
        kind="action",
        subject=("patient_id", "chart_id"),
        label=gettext_lazy("Ações do prontuário"),
        description=gettext_lazy(
            "Botões no cabeçalho da aba Prontuário, com o prontuário aberto num arquivo que a pessoa escreve."
        ),
        audience="member",
        limit=4,
    ),
    Slot(
        name=ENCOUNTER_DRAFT_PANELS,
        owner_app="med_records",
        kind="panel",
        subject=("patient_id", "chart_id", "encounter_id"),
        label=gettext_lazy("Painéis ao lado do rascunho"),
        description=gettext_lazy("Painéis na coluna ao lado do editor do atendimento em rascunho, só para o autor."),
        audience="member",
        limit=6,
    ),
    Slot(
        name=SIGN_REVIEW,
        owner_app="med_records",
        kind="panel",
        subject=("encounter_id",),
        label=gettext_lazy("O que vai junto com a assinatura"),
        description=gettext_lazy(
            "Painéis na conferência antes de assinar: o que a assinatura do atendimento leva junto em outra app."
        ),
        audience="member",
        limit=6,
    ),
)
BY_NAME = {slot.name: slot for slot in SLOTS}
# The suffix a deprecated panel's contribution takes, by slot (#178).
LEGACY_SUFFIXES = {ENCOUNTER_PANELS: "_encounter", DOCUMENT_PANELS: "_document"}
# What a deprecated link panel draws: "Abrir", to the app's page.
LINK_TEMPLATE = "med_records/_panel_link.html"


def declare_slots() -> None:
    """Called in ``ready()``: the slots of the records screens."""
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

    from .extension import _check_code

    _check_code(kind, panel.code, caller)
    try:
        contribute(panel_contribution(slot_name, panel))
    except ImproperlyConfigured as error:
        raise ValueError(f"{kind}: {panel.code!r} cannot be registered: {error}") from None
