"""The interface slots of the records screens (#176): what other apps put on them through the core.

``med_records`` declares five slots of the core (``skeleton.system.slots``) in ``ready()``; any app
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

The subject is only ``sysid`` values. Highlights, the chart overview and the draft actions are drawn
by the core (``{% render_slot %}``); the panels of the signed encounter and of the issued document
keep the page's own frame next to the panels of ``register_encounter_panel`` and
``register_document_panel`` (``views._panels``), by ``order``. Nothing is drawn on the printouts.
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy

from skeleton.system.slots import Slot

CLINICAL_HIGHLIGHTS = "med_records.clinical_highlights"
CHART_OVERVIEW = "med_records.chart_overview"
ENCOUNTER_DRAFT_ACTIONS = "med_records.encounter_draft_actions"
ENCOUNTER_PANELS = "med_records.encounter_panels"
DOCUMENT_PANELS = "med_records.document_panels"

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
)
BY_NAME = {slot.name: slot for slot in SLOTS}


def declare_slots() -> None:
    """Called in ``ready()``: the five slots of the records screens."""
    from skeleton.system.slots import declare_slot

    for slot in SLOTS:
        declare_slot(slot)
