"""The administrative notes are written with the core's Markdown editor and read formatted (#375; no database)."""

from django.template import Context, Template

from skeleton.web.markdown_widget import MarkdownTextarea

from ...forms import NOTE_FEATURES, NOTE_MARKDOWN, ConsentForm, GuardianForm, PatientForm

XSS = '<script>alert("x")</script>'


def test_every_long_note_uses_the_editor_with_emphasis_and_lists_only():
    fields = (
        (PatientForm, "notes", 3),
        (GuardianForm, "notes", 2),
        (ConsentForm, "evidence_note", 2),
    )
    for form, name, rows in fields:
        widget = form.base_fields[name].widget
        assert isinstance(widget, MarkdownTextarea), name
        assert widget.features == NOTE_FEATURES == ("emphasis", "lists")
        assert widget.attrs["rows"] == rows


def test_the_field_without_javascript_is_a_textarea_with_the_toolbar_of_its_features():
    html = str(GuardianForm()["notes"])
    assert "<textarea" in html and 'name="notes"' in html
    assert "markdown_editor.js" in html


def test_the_reading_formats_the_note_escapes_html_and_keeps_old_line_breaks():
    text = "**Chamar** depois das 18h\nfalar com a filha\n\n- celular\n- fixo\n\n" + XSS
    html = Template("{% load skeleton_markdown %}{{ note|markdown:features }}").render(
        Context({"note": text, "features": NOTE_MARKDOWN})
    )
    assert "<strong>Chamar</strong>" in html
    assert "depois das 18h<br>" in html  # a note typed before the editor keeps its lines
    assert "<li>celular</li>" in html
    assert XSS not in html and "&lt;script&gt;" in html
