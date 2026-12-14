"""Long clinical texts are written with the core's Markdown editor and read formatted (#348)."""

import pytest

from .. import forms as record_forms
from ..sections import BASIC_TYPES
from .helpers import new_patient, open_chart, prepare, save, start
from .test_views import XSS, assert_safe, client_for, url

TYPES = {kind.code: kind for kind in BASIC_TYPES}


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    return clinic


def test_every_long_text_of_the_chart_uses_the_markdown_editor_with_the_closed_features():
    from skeleton.web.markdown_widget import MarkdownTextarea

    anamnesis = record_forms.section_form(TYPES.get("med_records.anamnesis"))
    for name in ("history", "past_history", "family_history", "habits", "text"):
        widget = anamnesis.fields[name].widget
        assert isinstance(widget, MarkdownTextarea), name
        assert widget.features == record_forms.DOCUMENT_TEXT_FEATURES
    # A short text stays an input.
    assert not isinstance(anamnesis.fields["chief_complaint"].widget, MarkdownTextarea)
    assert isinstance(record_forms.AddendumForm().fields["text"].widget, MarkdownTextarea)
    assert isinstance(record_forms.LabOrderForm().fields["clinical_indication"].widget, MarkdownTextarea)


def test_the_notes_and_the_free_section_have_their_new_names():
    assert str(record_forms.section_form(TYPES.get("med_records.plan")).fields["text"].label) == "Observações"
    assert str(TYPES.get("med_records.free_text").label) == "Observações adicionais"


def test_the_editor_offers_the_toolbar_and_the_reading_renders_the_text(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    text = "Refere **dor** há 2 dias.\n\n- febre\n- tosse\n\n" + XSS + "\n\n[site](https://example.com)"
    save(ready, draft, "med_records.anamnesis", (("history", "Início _súbito_."),), text)
    client = client_for(ready.a.doctor)
    editor = client.get(url(ready, "encounter_edit", draft.header.sysid)).content.decode()
    assert (
        "data-markdown-editor" in editor and 'data-markdown-features="emphasis underline heading lists quote"' in editor
    )
    for name in ("encounter", "encounter_print"):
        html = assert_safe(client.get(url(ready, name, draft.header.sysid)))
        assert "<strong>dor</strong>" in html and "<li>febre</li>" in html and "<em>súbito</em>" in html
        # Typed HTML stays text, and a link is not one of the features.
        assert XSS not in html and "&lt;script&gt;" in html
        assert 'href="https://example.com"' not in html


def test_a_text_written_before_the_editor_keeps_its_lines(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    save(ready, draft, "med_records.plan", (), "Linha um\nLinha dois")
    html = assert_safe(client_for(ready.a.doctor).get(url(ready, "encounter", draft.header.sysid)))
    assert "Linha um<br>\nLinha dois" in html
