"""Registries of the patient page: codes of the calling app only, no silent replacement (no database).

``register_patient_section`` and ``register_summary_panel`` are deprecated envelopes of the slots
(#178): they keep these rules, contribute to the slot and warn.
"""

import pytest

from skeleton.service_api.inspection import app_slots
from skeleton.testing.slots import isolated_slots

from ...extension import (
    PatientSection,
    SetupStep,
    isolated_registries,
    register_patient_data_provider,
    register_retention_guard,
    register_setup_step,
    register_timeline_provider,
)
from ...service_api import register_patient_section, register_summary_panel
from ...slots import section_contribution, summary_panel_contribution


def provider(**kwargs):
    return ()


def contributed(name):
    return next((item for found in app_slots().values() for item in found.contributions if item.name == name), None)


def deprecated(slot):
    return pytest.warns(DeprecationWarning, match=rf"0\.4\.0.*0\.5\.0.*{slot}")


def test_codes_must_belong_to_the_calling_app(subtests):
    with isolated_registries():
        for name, call in (
            ("other app", lambda: register_timeline_provider("med_scheduling.items", provider)),
            ("no dot", lambda: register_retention_guard("noapp", provider)),
            ("uppercase", lambda: register_patient_data_provider("med_patients.Bad", provider)),
        ):
            with subtests.test(name), pytest.raises(ValueError):
                call()
    with isolated_slots(), deprecated("med_patients.tabs"), pytest.raises(ValueError):
        register_patient_section(PatientSection("other.x", "X", "x"))


def test_same_contribution_twice_is_accepted_another_one_is_refused():
    section = PatientSection("med_patients.extra", "Extra", "med_patients:list", order=5)
    with isolated_slots(), deprecated("med_patients.tabs"):
        assert register_patient_section(section) is section
        register_patient_section(section)
        assert contributed("med_patients.extra_tab") == section_contribution(section)
        with pytest.raises(ValueError, match="already registered"):
            register_patient_section(PatientSection("med_patients.extra", "Outra", "med_patients:list"))
    assert contributed("med_patients.extra_tab") is None


def test_the_icon_of_a_deprecated_tab_or_panel_goes_to_the_suite_s_map():
    """#178: the core's contribution has no icon; the DTO's goes to ``CONTRIBUTION_ICONS`` by page code."""
    from unittest import mock

    from ...extension import SummaryPanel
    from ...slots import CONTRIBUTION_ICONS, icon_of

    section = PatientSection("med_patients.extra", "Extra", "med_patients:list", icon="appointment")
    with isolated_slots(), mock.patch.dict(CONTRIBUTION_ICONS), deprecated("med_patients"):
        register_patient_section(section)
        register_summary_panel(SummaryPanel("med_patients.extra", "Extra", "x.html", icon="charge"))
        assert icon_of(contributed("med_patients.extra_tab")) == "appointment"
        assert icon_of(contributed("med_patients.extra_panel")) == "appointment"  # One code: the first icon stays.
        register_summary_panel(SummaryPanel("med_patients.coverage", "Convênio", "x.html", icon="charge"))
        assert CONTRIBUTION_ICONS["med_patients.coverage"] == "coverages"  # The suite's own icon wins.
    assert "med_patients.extra" not in CONTRIBUTION_ICONS


def test_wrong_types_are_refused(subtests):
    with isolated_slots(), deprecated("med_patients.tabs"), pytest.raises(TypeError):
        register_patient_section("med_patients.x")
    with isolated_registries():
        for name, call in (
            ("step", lambda: register_setup_step({"code": "med_patients.x"})),
            ("provider", lambda: register_timeline_provider("med_patients.x", "not callable")),
        ):
            with subtests.test(name), pytest.raises(TypeError):
                call()
        assert register_setup_step(SetupStep("med_patients.x", "X", "x", lambda **kw: True)).code == "med_patients.x"


def test_summary_panels_follow_the_same_rules(subtests):
    """#136: the code is ``<app_label>.<name>`` of the calling app; the same code with another panel is refused."""
    from ...extension import SummaryPanel

    panel = SummaryPanel("med_patients.extra", "Extra", "med_patients/_summary_coverage.html", order=5)
    with isolated_slots(), deprecated("med_patients.summary"):
        for name, call in (
            ("other app", lambda: register_summary_panel(SummaryPanel("med_records.x", "X", "x.html"))),
            ("no dot", lambda: register_summary_panel(SummaryPanel("nodot", "X", "x.html"))),
            ("uppercase", lambda: register_summary_panel(SummaryPanel("med_patients.Bad", "X", "x.html"))),
        ):
            with subtests.test(name), pytest.raises(ValueError):
                call()
        assert register_summary_panel(panel) is panel
        register_summary_panel(panel)
        assert contributed("med_patients.extra_panel") == summary_panel_contribution(panel)
        with subtests.test("duplicate"), pytest.raises(ValueError):
            register_summary_panel(SummaryPanel("med_patients.extra", "Outro", "med_patients/_summary_coverage.html"))
        with subtests.test("not a panel"), pytest.raises(TypeError):
            register_summary_panel("med_patients.extra")
    assert contributed("med_patients.extra_panel") is None


def test_a_summary_panel_is_checked_when_built(subtests):
    from ...extension import SummaryPanel

    for name, values in (
        ("no template", {"template": ""}),
        ("not a template", {"template": "med_patients/panel.txt"}),
        ("order", {"template": "x.html", "order": "1"}),
        ("visible", {"template": "x.html", "visible": True}),
        ("context", {"template": "x.html", "context": {"a": 1}}),
    ):
        with subtests.test(name), pytest.raises(ValueError):
            SummaryPanel("med_patients.x", "X", **values)
