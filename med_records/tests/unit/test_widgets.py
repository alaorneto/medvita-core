"""The Markdown field rendered once per process gives the same HTML as the core's (#464)."""

import pytest
from django.utils import translation

from skeleton.web.markdown_widget import MarkdownTextarea

from ...forms import DOCUMENT_TEXT_FEATURES
from ...widgets import ClinicalTextarea

VALUES = (None, "", 'febre <b>39</b> & "tosse"\n\n**piora**', "mr-hole-id mr-hole-value mr-hole-name")
FIELDS = (
    {},
    {"id": "id_s0-text"},
    {"id": "id_s0-text", "aria-describedby": "id_s0-text_error", "aria-invalid": "true"},
)
WIDGETS = ({"rows": 4}, {"rows": 12, "autocomplete": "off", "required": True, "maxlength": "4000"})


@pytest.mark.parametrize("language", ["pt-br", "en"])
def test_the_field_is_the_one_the_core_draws(language):
    with translation.override(language):
        for value in VALUES:
            for attrs in FIELDS:
                for own in WIDGETS:
                    core = MarkdownTextarea(attrs=own, features=DOCUMENT_TEXT_FEATURES)
                    ours = ClinicalTextarea(attrs=own, features=DOCUMENT_TEXT_FEATURES)
                    expected = core.render("s0-text", value, attrs)
                    assert ours.render("s0-text", value, attrs) == expected
                    assert ours.render("s0-text", value, attrs) == expected  # From what was kept.


def test_the_text_of_one_field_never_reaches_another():
    widget = ClinicalTextarea(attrs={"rows": 4}, features=DOCUMENT_TEXT_FEATURES)
    assert "segredo clínico" in widget.render("a", "segredo clínico", {"id": "id_a"})
    other = widget.render("b", "outro texto", {"id": "id_b"})
    assert "segredo clínico" not in other and "id_a" not in other and "outro texto" in other
