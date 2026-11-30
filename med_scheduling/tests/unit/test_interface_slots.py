"""The slot of the appointment actions (#177): its contract and the suite's contributions (no database)."""

from skeleton.service_api.inspection import app_slots

from ...interface_slots import ACTION_ICONS, APPOINTMENT_ACTIONS


def test_the_appointment_declares_its_actions_slot():
    (slot,) = app_slots()["med_scheduling"].slots
    assert APPOINTMENT_ACTIONS == "med_scheduling.appointment_actions" == slot.name
    assert (slot.owner_app, slot.kind, slot.subject, slot.audience, slot.limit) == (
        "med_scheduling",
        "action",
        ("appointment_id",),
        "member",
        6,
    )
    assert str(slot.label) and str(slot.description)


def test_atender_and_receber_are_contributions_to_the_slot_with_their_place_of_before():
    found = {
        item.name: item
        for label in ("med_records", "med_finance")
        for item in app_slots()[label].contributions
        if item.slot == APPOINTMENT_ACTIONS
    }
    assert {name: (str(item.label), item.order, item.url_name, item.method) for name, item in found.items()} == {
        "med_records.attend": ("Atender", 10, "med_records:attend", "post"),
        "med_finance.collect": ("Receber", 20, "med_finance:collect", "post"),
    }
    # The state filter is ``visible`` (it hides); no context, no gate: the same people as before.
    assert all(item.visible is not None and item.context is None for item in found.values())
    assert all(not item.table_key and not item.capability for item in found.values())
    assert ACTION_ICONS == {"med_records.attend": "encounter", "med_finance.collect": "payment"}
