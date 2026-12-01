"""The lab order rules (#187): the canonical text and the intersection of the scope rules (no database)."""

import pytest

from ...extension import LabScope, intersect_scopes
from ...labs import OrderLine, lab_order_text

LINES = (
    OrderLine("Colesterol total", "lipid_profile", "Perfil lipídico"),
    OrderLine("Colesterol HDL", "lipid_profile", "Perfil lipídico"),
    OrderLine("TSH"),
    OrderLine("T4 livre", "thyroid", "Tireoide"),
    OrderLine("Colesterol HDL", "lipid_profile", "Perfil lipídico"),
)


def test_the_text_groups_by_panel_in_order_and_closes_with_the_indication():
    text = lab_order_text(LINES, indication="  Rastreio\n anual  ")
    assert text == (
        "Paciente: {{patient_name}}\n\nSolicito:\n\n"
        "Perfil lipídico\n- Colesterol total\n- Colesterol HDL\n\n"
        "Tireoide\n- T4 livre\n\n"
        "Outros exames\n- TSH\n\n"
        "Indicação clínica:\nRastreio\n anual\n"
    )


def test_the_same_order_gives_the_same_text():
    assert lab_order_text(LINES, indication="x") == lab_order_text(tuple(LINES), indication="x")
    assert lab_order_text(LINES) != lab_order_text(LINES[::-1]), "the order of the items is part of the text"


def test_loose_markers_alone_need_no_heading_and_no_indication_no_line():
    text = lab_order_text((OrderLine("TSH"), OrderLine(" Ferritina  "), OrderLine("  ")))
    assert text == "Paciente: {{patient_name}}\n\nSolicito:\n\n- TSH\n- Ferritina\n"
    assert "Indicação" not in text and "Outros exames" not in text


def test_a_panel_without_a_name_is_named_by_its_code():
    assert "\nthyroid\n- TSH\n" in lab_order_text((OrderLine("TSH", "thyroid", ""),))


def test_scopes_intersect_and_only_restrict():
    everything = intersect_scopes(())
    assert everything == LabScope(None, None) and everything.allows(marker_code="tsh", panel_code="thyroid")
    scope = intersect_scopes(
        (
            LabScope(markers=frozenset({"tsh", "free_t4", "hdl"})),
            LabScope(markers=frozenset({"tsh", "hdl", "ldl"}), panels=frozenset({"thyroid", "lipid_profile"})),
            LabScope(panels=frozenset({"thyroid"})),
        )
    )
    assert scope == LabScope(frozenset({"tsh", "hdl"}), frozenset({"thyroid"}))
    assert scope.allows(marker_code="tsh") and scope.allows(marker_code="tsh", panel_code="thyroid")
    assert not scope.allows(marker_code="free_t4") and not scope.allows(marker_code="hdl", panel_code="lipid_profile")
    nothing = intersect_scopes((LabScope(markers=frozenset()), LabScope()))
    assert not nothing.allows(marker_code="tsh") and nothing.panels is None


@pytest.mark.parametrize("value", [{"tsh"}, ["tsh"], frozenset({1})])
def test_a_scope_takes_frozensets_of_codes(value):
    with pytest.raises(ValueError):
        LabScope(markers=value)
