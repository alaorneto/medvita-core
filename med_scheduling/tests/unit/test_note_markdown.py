"""The reception's note is written with the core's Markdown editor and read formatted (#375; no database)."""

from pathlib import Path

from skeleton.web.markdown_widget import MarkdownTextarea

from ...forms import NOTE_FEATURES, BookForm

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "med_scheduling"


def test_the_reception_note_uses_the_editor_with_emphasis_and_lists_only():
    widget = BookForm.base_fields["notes"].widget
    assert isinstance(widget, MarkdownTextarea)
    assert widget.features == NOTE_FEATURES == ("emphasis", "lists")
    assert BookForm.base_fields["notes"].max_length == 2000


def test_the_appointment_page_renders_the_note_with_the_same_features():
    page = (TEMPLATES / "appointment.html").read_text(encoding="utf-8")
    assert '{{ detail.notes|markdown:"emphasis,lists" }}' in page
    assert "whitespace-pre-line" not in page
