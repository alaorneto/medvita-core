"""The slots of the finance screens (#177): their contract (no database)."""

from skeleton.service_api.inspection import app_slots

from ...slots import CHARGE_PANELS, CHARGE_SIDE_PANELS, PATIENT_VIEWS, RECEIPT_PANELS, TABS


def test_the_finance_screens_declare_their_slots():
    declared = {slot.name: slot for slot in app_slots()["med_finance"].slots}
    assert {name: (slot.kind, slot.subject, slot.audience, slot.limit) for name, slot in declared.items()} == {
        CHARGE_PANELS: ("panel", ("charge_id",), "member", 12),
        CHARGE_SIDE_PANELS: ("panel", ("charge_id",), "member", 6),
        RECEIPT_PANELS: ("panel", ("receipt_id",), "member", 12),
        TABS: ("tab", ("organization_id",), "member", 2),
        PATIENT_VIEWS: ("tab", ("patient_id",), "member", 3),
    }
    assert (CHARGE_SIDE_PANELS, TABS) == ("med_finance.charge_side_panels", "med_finance.tabs")
    assert PATIENT_VIEWS == "med_finance.patient_views"
    assert (CHARGE_PANELS, RECEIPT_PANELS) == ("med_finance.charge_panels", "med_finance.receipt_panels")
    assert all(slot.owner_app == "med_finance" for slot in declared.values())
    assert all(str(slot.label) and str(slot.description) for slot in declared.values())


def test_the_deprecated_panels_become_the_equivalent_contributions():
    """#178: a ``ChargePanel`` or a ``ReceiptPanel`` turns into a panel of its slot, a link into a template."""
    from ...extension import ChargePanel, ReceiptPanel
    from ...slots import LINK_TEMPLATE, LegacyPanel, page_code, panel_contribution

    def situation(*, actor, charge_id):
        return {"situation": "Pendente", "charge": charge_id}

    panel = ChargePanel("med_example.fiscal", "Nota", template="x/charge.html", order=90, context=situation)
    made = panel_contribution(CHARGE_PANELS, panel)
    assert (made.slot, made.name, made.owner_app, made.label, made.order, made.visible, made.template) == (
        CHARGE_PANELS,
        "med_example.fiscal_charge",
        "med_example",
        "Nota",
        90,
        None,
        "x/charge.html",
    )
    assert made.context == LegacyPanel("med_example.fiscal", situation) and page_code(made) == "med_example.fiscal"
    assert made.context(request=None, actor=None, charge_id=5) == {"situation": "Pendente", "charge": 5}
    link = panel_contribution(RECEIPT_PANELS, ReceiptPanel("med_example.fiscal", "Recibo", url_name="x:look"))
    assert (link.name, link.template, link.url_name, page_code(link)) == (
        "med_example.fiscal_receipt",
        LINK_TEMPLATE,
        "",
        "med_example.fiscal",
    )
    assert panel_contribution(CHARGE_PANELS, panel) == made  # The same panel again: an equal contribution.
