"""The six slots of the patient page (#175): their contract, and the suite's own contributions in them (no database)."""

from skeleton.service_api.inspection import app_slots
from skeleton.system.slots import SlotContribution

from ...slots import (
    ACTIONS,
    CONTRIBUTION_ICONS,
    HEADER_HIGHLIGHTS,
    NOTICES,
    PRIVACY,
    SUMMARY,
    TABS,
    icon_of,
    page_code,
)


def test_the_patient_page_declares_its_six_slots():
    # The slots about a patient; those of the home (#460) are about the organization.
    slots = app_slots()["med_patients"].slots
    declared = {slot.name: slot for slot in slots if slot.subject == ("patient_id",)}
    assert {name: (slot.kind, slot.subject, slot.audience, slot.limit) for name, slot in declared.items()} == {
        HEADER_HIGHLIGHTS: ("highlight", ("patient_id",), "member", 6),
        NOTICES: ("notice", ("patient_id",), "member", 6),
        SUMMARY: ("panel", ("patient_id",), "member", 12),
        TABS: ("tab", ("patient_id",), "member", 12),
        ACTIONS: ("action", ("patient_id",), "member", 4),
        PRIVACY: ("panel", ("patient_id",), "member", 4),
    }
    assert (HEADER_HIGHLIGHTS, NOTICES, SUMMARY, TABS, ACTIONS, PRIVACY) == (
        "med_patients.header_highlights",
        "med_patients.notices",
        "med_patients.summary",
        "med_patients.tabs",
        "med_patients.actions",
        "med_patients.privacy",
    )
    assert all(str(slot.label) and str(slot.description) for slot in declared.values())


def test_the_suite_contributes_its_panels_and_tabs_in_the_same_places():
    every = [item for found in app_slots().values() for item in found.contributions]
    by_slot = {
        name: [
            (page_code(item), item.order, item.owner_app)
            for item in sorted(every, key=lambda c: (c.order, c.name))
            if item.slot == name
        ]
        for name in (SUMMARY, TABS, ACTIONS, PRIVACY)
    }
    suite = ("med_patients", "med_scheduling", "med_records", "med_finance")
    assert [row for row in by_slot[SUMMARY] if row[2] in suite] == [
        ("med_records.allergies", 5, "med_records"),
        ("med_scheduling.appointments", 10, "med_scheduling"),
        ("med_patients.contact", 15, "med_patients"),
        ("med_scheduling.history", 25, "med_scheduling"),
        ("med_finance.balance", 30, "med_finance"),
        ("med_patients.coverage", 40, "med_patients"),
    ]
    assert [row for row in by_slot[TABS] if row[2] in suite] == [
        ("med_scheduling.appointments", 20, "med_scheduling"),
        ("med_records.chart", 30, "med_records"),
        ("med_records.labs", 34, "med_records"),
        ("med_finance.account", 40, "med_finance"),
    ]
    assert [row for row in by_slot[ACTIONS] if row[2] in suite] == [
        ("med_scheduling.book", 10, "med_scheduling"),
        ("med_records.open_chart", 20, "med_records"),
    ]
    assert [row for row in by_slot[PRIVACY] if row[2] in suite] == [("med_records.reads", 10, "med_records")]
    clinical = {item.name: item for item in every if item.owner_app == "med_records" and item.slot in (SUMMARY, TABS)}
    assert all(item.visible is not None for item in clinical.values())  # The reception sees no clinical tab or panel.
    assert {icon_of(item) for item in every if item.owner_app in suite and item.slot in (SUMMARY, TABS)} <= set(
        CONTRIBUTION_ICONS.values()
    )


def test_the_page_code_leaves_out_the_kind_suffix_only():
    def made(slot, name):
        return SlotContribution(slot=slot, name=name, owner_app=name.split(".")[0], label="x")

    assert page_code(made(TABS, "med_scheduling.appointments_tab")) == "med_scheduling.appointments"
    assert page_code(made(SUMMARY, "med_example.notes_panel")) == "med_example.notes"
    assert page_code(made(SUMMARY, "med_example.notes_tab")) == "med_example.notes_tab"
    assert page_code(made(TABS, "med_records.chart")) == "med_records.chart"
    assert page_code(made(ACTIONS, "med_scheduling.book_action")) == "med_scheduling.book"
    assert page_code(made(HEADER_HIGHLIGHTS, "med_example.weight_tab")) == "med_example.weight_tab"
    assert icon_of(made(TABS, "med_example.other")) == ""


def test_the_deprecated_registries_become_the_equivalent_contributions():
    """#178: a ``PatientSection`` and a ``SummaryPanel`` turn into the contribution to the tabs and the summary."""
    from ...extension import PatientSection, SummaryPanel
    from ...slots import LegacyPanelContext, section_contribution, summary_panel_contribution

    def shown(*, actor, patient_id):
        return True

    def values(*, actor, patient_id):
        return {"count": patient_id}

    section = PatientSection("med_example.notes", "Notas", "med_example:notes", order=90, visible=shown, icon="x")
    tab = section_contribution(section)
    assert (tab.slot, tab.name, tab.owner_app, tab.label, tab.order, tab.visible, tab.url_name) == (
        TABS,
        "med_example.notes_tab",
        "med_example",
        "Notas",
        90,
        shown,
        "med_example:notes",
    )
    assert (tab.context, tab.template, tab.method, tab.table_key, tab.capability) == (None, "", "get", "", "")
    panel = SummaryPanel("med_example.notes", "Notas de exemplo", "med_example/summary_panel.html", 90, shown, values)
    made = summary_panel_contribution(panel)
    assert (made.slot, made.name, made.owner_app, made.label, made.order, made.visible, made.template) == (
        SUMMARY,
        "med_example.notes_panel",
        "med_example",
        "Notas de exemplo",
        90,
        shown,
        "med_example/summary_panel.html",
    )
    # The tab and the panel of one code do not collide, and both keep the code on the page.
    assert page_code(tab) == page_code(made) == "med_example.notes" and tab.name != made.name
    # The old context takes no request; a panel without one shows its template with no values.
    assert made.context == LegacyPanelContext(values) and made.context(request=object(), actor=None, patient_id=7) == {
        "count": 7
    }
    bare = summary_panel_contribution(SummaryPanel("med_example.bare", "Sem dados", "med_example/summary_panel.html"))
    assert bare.context(request=None, actor=None, patient_id=7) == {} and bare.visible is None
    # The same DTO makes an equal contribution: registering it again is accepted by the core.
    assert summary_panel_contribution(panel) == made and section_contribution(section) == tab
