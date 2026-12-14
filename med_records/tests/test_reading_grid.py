"""The sections of an encounter read on the grid of the editor (#162), only what was registered (#349)."""

import re

import pytest

from .helpers import new_patient, open_chart, prepare, save, start
from .test_views import assert_safe, client_for, url


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    return clinic


def _page(ready, draft) -> str:
    return assert_safe(client_for(ready.a.doctor).get(url(ready, "encounter", draft.header.sysid)))


def test_the_vital_signs_read_only_what_was_registered(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    save(ready, draft, "med_records.vitals", (("systolic", "120"), ("diastolic", "80"), ("temperature", "36,5")))
    html = _page(ready, draft)
    assert '<dl class="form-grid value-grid">' in html
    # The pressure reads as one value where the editor asks it (#350); the temperature, last of the line, takes
    # the room the empty fields left. The unit is joined by a no-break space.
    assert (
        '<div class="field field-span-6"><dt>Pressão arterial</dt><dd class="clinical-text">120/80\u00a0mmHg</dd></div>'
        '<div class="field field-span-6"><dt>Temperatura</dt><dd class="clinical-text">36,5\u00a0°C</dd></div>'
    ) in html
    # A field nobody typed is not shown, nor a "—" in its place.
    for label in ("Frequência cardíaca", "Glicemia capilar", "Peso"):
        assert f"<dt>{label}</dt>" not in html
    assert '<dd class="clinical-text">—</dd>' not in html


def test_a_full_line_keeps_the_widths_of_the_editor(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    values = (("temperature", "36,5"), ("spo2", "98"), ("glucose", "90"), ("weight", "70"))
    save(ready, draft, "med_records.vitals", values)
    html = _page(ready, draft)
    # The temperature, the saturation and the glucose fill their line (4 + 4 + 4); the weight goes alone to the next.
    assert re.search(r"Saturação de oxigênio</dt>.*?</div><div class=\"field field-span-4\"><dt>Glicemia capilar", html)
    assert '<div class="field field-span-4"><dt>Temperatura</dt>' in html
    assert '<div class="field field-span-12"><dt>Peso</dt><dd class="clinical-text">70\u00a0kg</dd></div>' in html


def test_a_section_with_only_notes_shows_the_notes_and_no_empty_field(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    saved = save(ready, draft, "med_records.vitals", (("systolic", "120"),))
    save(
        ready,
        draft,
        "med_records.anamnesis",
        (),
        "Paciente refere **cefaleia**.",
        expected_revision=saved.header.revision,
    )
    html = _page(ready, draft)
    assert "Sinais vitais" in html and "Anamnese" in html
    # The notes ("Observações", #348) are Markdown, rendered by the core.
    assert "<dt>Observações</dt>" in html and "<strong>cefaleia</strong>" in html
    assert "<dt>Queixa principal</dt>" not in html and "<dt>História da doença atual</dt>" not in html
