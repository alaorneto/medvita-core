"""The sections of an encounter read on the grid of the editor, "—" for a field left empty (#162)."""

import re

import pytest

from .helpers import new_patient, open_chart, prepare, save, start
from .test_views import assert_safe, client_for, url


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    return clinic


def test_the_vital_signs_read_in_the_widths_of_the_editor(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    save(ready, draft, "med_records.vitals", (("systolic", "120"), ("temperature", "36,5")))
    html = assert_safe(client_for(ready.a.doctor).get(url(ready, "encounter", draft.header.sysid)))
    assert '<dl class="form-grid value-grid">' in html
    assert (
        '<div class="field field-span-3"><dt>Pressão sistólica</dt><dd class="clinical-text">120 mmHg</dd></div>'
        in html
    )
    # A field nobody typed reads "—" in its place, instead of vanishing.
    assert '<div class="field field-span-3"><dt>Pressão diastólica</dt><dd class="clinical-text">—</dd></div>' in html
    # The glucose closes the row of the temperature and the saturation, as in the editor.
    assert re.search(r"Saturação de oxigênio</dt>.*?</div><div class=\"field field-span-4\"><dt>Glicemia capilar", html)
    assert '<div class="field field-span-4"><dt>Temperatura</dt><dd class="clinical-text">36.5 °C</dd></div>' in html
