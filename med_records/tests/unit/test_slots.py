"""The five slots of the records screens (#176): their contract (no database)."""

from skeleton.service_api.inspection import app_slots

from ...slots import CHART_OVERVIEW, CLINICAL_HIGHLIGHTS, DOCUMENT_PANELS, ENCOUNTER_DRAFT_ACTIONS, ENCOUNTER_PANELS


def test_the_records_screens_declare_their_five_slots():
    declared = {slot.name: slot for slot in app_slots()["med_records"].slots}
    assert {name: (slot.kind, slot.subject, slot.audience, slot.limit) for name, slot in declared.items()} == {
        CLINICAL_HIGHLIGHTS: ("highlight", ("patient_id", "chart_id"), "member", 6),
        CHART_OVERVIEW: ("panel", ("patient_id", "chart_id"), "member", 6),
        ENCOUNTER_DRAFT_ACTIONS: ("action", ("patient_id", "chart_id", "encounter_id"), "member", 6),
        ENCOUNTER_PANELS: ("panel", ("encounter_id",), "member", 12),
        DOCUMENT_PANELS: ("panel", ("document_id",), "member", 12),
    }
    assert (CLINICAL_HIGHLIGHTS, CHART_OVERVIEW, ENCOUNTER_DRAFT_ACTIONS, ENCOUNTER_PANELS, DOCUMENT_PANELS) == (
        "med_records.clinical_highlights",
        "med_records.chart_overview",
        "med_records.encounter_draft_actions",
        "med_records.encounter_panels",
        "med_records.document_panels",
    )
    assert all(slot.owner_app == "med_records" for slot in declared.values())
    assert all(str(slot.label) and str(slot.description) for slot in declared.values())
