"""The six slots of the records screens (#176, #359): their contract (no database)."""

from skeleton.service_api.inspection import app_slots

from ...slots import (
    CHART_OVERVIEW,
    CLINICAL_HIGHLIGHTS,
    DOCUMENT_PANELS,
    ENCOUNTER_DRAFT_ACTIONS,
    ENCOUNTER_PANELS,
    REPORT_PANELS,
)


def test_the_records_screens_declare_their_six_slots():
    declared = {slot.name: slot for slot in app_slots()["med_records"].slots}
    assert {name: (slot.kind, slot.subject, slot.audience, slot.limit) for name, slot in declared.items()} == {
        CLINICAL_HIGHLIGHTS: ("highlight", ("patient_id", "chart_id"), "member", 6),
        CHART_OVERVIEW: ("panel", ("patient_id", "chart_id"), "member", 6),
        ENCOUNTER_DRAFT_ACTIONS: ("action", ("patient_id", "chart_id", "encounter_id"), "member", 6),
        ENCOUNTER_PANELS: ("panel", ("encounter_id",), "member", 12),
        DOCUMENT_PANELS: ("panel", ("document_id",), "member", 12),
        REPORT_PANELS: ("panel", ("report_id",), "member", 12),
    }
    assert (
        CLINICAL_HIGHLIGHTS,
        CHART_OVERVIEW,
        ENCOUNTER_DRAFT_ACTIONS,
        ENCOUNTER_PANELS,
        DOCUMENT_PANELS,
        REPORT_PANELS,
    ) == (
        "med_records.clinical_highlights",
        "med_records.chart_overview",
        "med_records.encounter_draft_actions",
        "med_records.encounter_panels",
        "med_records.document_panels",
        "med_records.report_panels",
    )
    assert all(slot.owner_app == "med_records" for slot in declared.values())
    assert all(str(slot.label) and str(slot.description) for slot in declared.values())


def test_the_deprecated_panels_become_the_equivalent_contributions():
    """#178: an ``EncounterPanel`` or a ``DocumentPanel`` turns into a panel of its slot, a link into a template."""
    from ...extension import DocumentPanel, EncounterPanel
    from ...slots import LINK_TEMPLATE, LegacyPanel, page_code, panel_contribution

    def shown(*, actor, encounter_id):
        return True

    def values(*, actor, encounter_id):
        return {"situation": encounter_id}

    panel = EncounterPanel("med_example.signature", "Assinatura", template="x/panel.html", order=90, visible=shown)
    made = panel_contribution(ENCOUNTER_PANELS, panel)
    assert (made.slot, made.name, made.owner_app, made.label, made.order, made.visible, made.template) == (
        ENCOUNTER_PANELS,
        "med_example.signature_encounter",
        "med_example",
        "Assinatura",
        90,
        shown,
        "x/panel.html",
    )
    assert (made.url_name, made.method, made.table_key, made.capability) == ("", "get", "", "")
    assert made.context == LegacyPanel("med_example.signature") and page_code(made) == "med_example.signature"
    assert made.context(request=None, actor=None, encounter_id=1) == {}
    with_context = panel_contribution(ENCOUNTER_PANELS, EncounterPanel("x.y", "Y", template="x/y.html", context=values))
    assert with_context.context(request=object(), actor=None, encounter_id=3) == {"situation": 3}
    link = panel_contribution(DOCUMENT_PANELS, DocumentPanel("med_example.signature", "Doc", url_name="x:look"))
    assert (link.name, link.template, link.url_name, page_code(link)) == (
        "med_example.signature_document",
        LINK_TEMPLATE,
        "",
        "med_example.signature",
    )
    assert link.context == LegacyPanel("med_example.signature", None, "x:look") and link.name != made.name
    assert panel_contribution(ENCOUNTER_PANELS, panel) == made  # The same panel again: an equal contribution.
