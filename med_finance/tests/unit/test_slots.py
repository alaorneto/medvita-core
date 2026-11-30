"""The two slots of the finance screens (#177): their contract (no database)."""

from skeleton.service_api.inspection import app_slots

from ...slots import CHARGE_PANELS, RECEIPT_PANELS


def test_the_finance_screens_declare_their_two_slots():
    declared = {slot.name: slot for slot in app_slots()["med_finance"].slots}
    assert {name: (slot.kind, slot.subject, slot.audience, slot.limit) for name, slot in declared.items()} == {
        CHARGE_PANELS: ("panel", ("charge_id",), "member", 12),
        RECEIPT_PANELS: ("panel", ("receipt_id",), "member", 12),
    }
    assert (CHARGE_PANELS, RECEIPT_PANELS) == ("med_finance.charge_panels", "med_finance.receipt_panels")
    assert all(slot.owner_app == "med_finance" for slot in declared.values())
    assert all(str(slot.label) and str(slot.description) for slot in declared.values())
