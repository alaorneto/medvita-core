"""Panels other apps add to a signed encounter and an issued document (deprecated registries, #178)."""

import pytest

from skeleton.service_api.inspection import app_slots
from skeleton.testing.slots import isolated_slots

from ..service_api import DocumentPanel, EncounterPanel, register_document_panel, register_encounter_panel
from ..slots import DOCUMENT_PANELS, ENCOUNTER_PANELS, panel_contribution


def contributed(name):
    return next((item for found in app_slots().values() for item in found.contributions if item.name == name), None)


def deprecated(slot):
    return pytest.warns(DeprecationWarning, match=rf"0\.4\.0.*0\.5\.0.*{slot}")


def test_codes_are_of_the_calling_app_and_unique():
    panel = EncounterPanel("med_records.extra", "Extra", template="med_records/_seal.html")
    with isolated_slots():
        with deprecated(ENCOUNTER_PANELS):
            assert register_encounter_panel(panel) is panel
            register_encounter_panel(panel)  # The same panel again is accepted.
            assert contributed("med_records.extra_encounter") == panel_contribution(ENCOUNTER_PANELS, panel)
            with pytest.raises(ValueError, match="already registered"):
                register_encounter_panel(EncounterPanel("med_records.extra", "Outro", url_name="med_records:home"))
        with deprecated(DOCUMENT_PANELS):
            with pytest.raises(ValueError, match="<app_label>.<name>"):
                register_document_panel(DocumentPanel("extra", "Extra", url_name="med_records:home"))
            with pytest.raises(ValueError, match="cannot register"):
                register_document_panel(DocumentPanel("med_finance.extra", "Extra", url_name="med_records:home"))
            with pytest.raises(TypeError):
                register_document_panel(panel)
            # The same code on the encounter and on the document: two contributions, no collision.
            register_document_panel(DocumentPanel("med_records.extra", "Extra", url_name="med_records:home"))
        assert contributed("med_records.extra_document") is not None
    assert contributed("med_records.extra_encounter") is None


def test_a_panel_is_a_template_or_a_link():
    with pytest.raises(ValueError, match="not both"):
        EncounterPanel("med_records.extra", "Extra")
    with pytest.raises(ValueError, match="not both"):
        DocumentPanel("med_records.extra", "Extra", template="a.html", url_name="med_records:home")
    with pytest.raises(ValueError, match="callable"):
        DocumentPanel("med_records.extra", "Extra", url_name="med_records:home", context={"a": 1})
