"""The slot of the appointment actions (#177): its contract and the suite's contributions (no database)."""

from skeleton.service_api.inspection import app_slots

from ...interface_slots import (
    ACTION_ICONS,
    AGENDA_TABS,
    APPOINTMENT_ACTIONS,
    APPOINTMENT_PANELS,
    RECEPTION_HIGHLIGHTS,
    TURN_HIGHLIGHTS,
)


def test_the_appointment_declares_its_actions_slot():
    slot = next(item for item in app_slots()["med_scheduling"].slots if item.name == APPOINTMENT_ACTIONS)
    assert APPOINTMENT_ACTIONS == "med_scheduling.appointment_actions" == slot.name
    assert (slot.owner_app, slot.kind, slot.subject, slot.audience, slot.limit) == (
        "med_scheduling",
        "action",
        ("appointment_id",),
        "member",
        6,
    )
    assert str(slot.label) and str(slot.description)


def test_the_appointment_declares_its_panels_slot():
    """#302: the panels of other apps on the appointment page, by the sysid only."""
    slot = next(item for item in app_slots()["med_scheduling"].slots if item.name == APPOINTMENT_PANELS)
    assert {item.name for item in app_slots()["med_scheduling"].slots} == {
        AGENDA_TABS,
        APPOINTMENT_ACTIONS,
        APPOINTMENT_PANELS,
        RECEPTION_HIGHLIGHTS,
        TURN_HIGHLIGHTS,
    }
    assert (slot.owner_app, slot.kind, slot.subject, slot.audience, slot.limit) == (
        "med_scheduling",
        "panel",
        ("appointment_id",),
        "member",
        4,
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
        # #199: the same route once the actor's draft of the appointment exists.
        "med_records.resume": ("Continuar atendimento", 10, "med_records:attend", "post"),
        "med_finance.collect": ("Receber", 20, "med_finance:collect", "post"),
    }
    # The state filter is ``visible`` (it hides); no context, no gate: the same people as before.
    assert all(item.visible is not None and item.context is None for item in found.values())
    assert all(not item.table_key and not item.capability for item in found.values())
    assert ACTION_ICONS == {
        "med_records.attend": "encounter",
        "med_records.resume": "encounter",
        "med_finance.collect": "payment",
    }


def test_a_deprecated_action_becomes_the_equivalent_contribution():
    """#178: an ``AppointmentAction`` turns into a POST to the slot, its states into ``visible``."""
    from ...extension import AppointmentAction
    from ...interface_slots import LegacyStatuses, action_contribution, icon_of, page_code

    action = AppointmentAction("med_example.look", "Ver notas", "med_example:look", statuses=["arrived"], order=90)
    made = action_contribution(action)
    assert (made.slot, made.name, made.owner_app, made.label, made.order, made.url_name, made.method) == (
        APPOINTMENT_ACTIONS,
        "med_example.look_action",
        "med_example",
        "Ver notas",
        90,
        "med_example:look",
        "post",
    )
    assert made.visible == LegacyStatuses("med_example.look", ("arrived",))
    assert (made.context, made.template, made.table_key, made.capability) == (None, "", "", "")
    assert page_code(made) == "med_example.look" and icon_of(made) == ""
    assert action_contribution(action) == made  # The same action again: an equal contribution.


def test_the_reception_declares_its_highlights_slot_and_the_finance_fills_it():
    """#319: one card beside the counts of the reception, by the practice only (never a patient)."""
    slot = next(item for item in app_slots()["med_scheduling"].slots if item.name == RECEPTION_HIGHLIGHTS)
    assert (slot.owner_app, slot.kind, slot.subject, slot.limit) == (
        "med_scheduling",
        "highlight",
        ("practice_id",),
        1,
    )
    found = [item for item in app_slots()["med_finance"].contributions if item.slot == RECEPTION_HIGHLIGHTS]
    assert [(item.name, str(item.label)) for item in found] == [("med_finance.receivable_today", "A receber hoje")]
