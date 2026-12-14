"""Numbers of the chart with the unit inside the box, an example and a mask; the pressure in one control (#350)."""

import json
import re

import pytest

from .. import forms as record_forms
from ..sections import BASIC_TYPES
from .helpers import new_patient, open_chart, prepare, save, start
from .test_encounter_editor import doctor_client, edit_url, info
from .test_views import assert_safe, client_for, url

TYPES = {kind.code: kind for kind in BASIC_TYPES}
VITALS = TYPES["med_records.vitals"]


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    return clinic


def test_a_number_has_its_unit_inside_the_box_the_example_and_the_mask():
    form = record_forms.section_form(VITALS, prefix="s0")
    html = str(form["temperature"])
    assert form.fields["temperature"].label == "Temperatura"  # The unit left the label.
    assert '<span class="unit-input unit-input-u2">' in html
    assert '<span class="unit-input-affix unit-input-unit" id="id_s0-temperature_unit">°C</span>' in html
    assert 'placeholder="36,5"' in html and 'inputmode="decimal"' in html
    assert 'data-unit-mask="decimal"' in html and 'data-decimals="1"' in html
    assert 'data-min="30"' in html and 'data-max="45"' in html
    assert 'data-range-message="Use um valor entre 30 e 45 °C."' in html
    assert 'aria-describedby="id_s0-temperature_unit id_s0-temperature_helptext"' in html
    assert str(form.fields["temperature"].help_text) == "Com vírgula, até 1 casa decimal, de 30 a 45."
    assert 'inputmode="numeric"' in str(form["heart_rate"]) and 'data-unit-mask="integer"' in str(form["heart_rate"])


def test_the_page_draws_the_field_with_the_help_and_the_unit_described(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    save(ready, draft, "med_records.vitals", (("temperature", "36,5"),))
    html = doctor_client(ready).get(edit_url(ready, draft.header.sysid)).content.decode()
    field = re.search(r'<input[^>]*name="s0-temperature"[^>]*>', html).group(0)
    # The help and the unit both describe the field; the stored decimal comes back with a comma.
    assert 'aria-describedby="id_s0-temperature_unit id_s0-temperature_helptext"' in field
    assert 'value="36,5"' in field
    assert "med_patients/fields.js" in html and "med_patients/fields.css" in html


def test_the_pressure_is_one_control_stored_as_its_two_numbers(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    form = record_forms.section_form(VITALS, prefix="s0")
    assert "pressure" in form.fields and "systolic" not in form.fields and "diastolic" not in form.fields
    assert 'placeholder="120/80"' in str(form["pressure"]) and ">mmHg</span>" in str(form["pressure"])
    current = info(ready, draft.header.sysid)
    response = doctor_client(ready).post(
        edit_url(ready, draft.header.sysid),
        {
            "action": "save",
            "revision": current.header.revision,
            "cards": 1,
            "s0-type": "med_records.vitals",
            "s0-position": 0,
            "s0-pressure": "120 x 80",
        },
    )
    assert response.status_code == 302
    (section,) = info(ready, draft.header.sysid).sections
    assert json.loads(section.data_json) == {"systolic": 120, "diastolic": 80}
    editor = doctor_client(ready).get(edit_url(ready, draft.header.sysid)).content.decode()
    assert re.search(r'<input[^>]*name="s0-pressure"[^>]*value="120/80"', editor)
    page = assert_safe(client_for(ready.a.doctor).get(url(ready, "encounter", draft.header.sysid)))
    assert '<div class="field field-span-12"><dt>Pressão arterial</dt><dd class="clinical-text">120/80 mmHg' in page


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ("120", "Informe a sistólica e a diastólica, como 120/80."),
        ("12/80", "Pressão sistólica: Use um valor entre 30 e 300 mmHg."),
        ("120/5", "Pressão diastólica: Use um valor entre 20 e 200 mmHg."),
    ],
)
def test_a_pressure_typed_wrong_is_told_on_its_control(typed, message):
    form = record_forms.section_form(VITALS, {"s0-pressure": typed}, prefix="s0")
    assert not form.is_valid()
    assert form.errors["pressure"] == [message]


def test_a_pressure_left_empty_saves_nothing_of_it():
    form = record_forms.section_form(VITALS, {"s0-pressure": "", "s0-temperature": "36,5"}, prefix="s0")
    assert form.is_valid()
    assert dict(record_forms.section_data(VITALS, form.cleaned_data)) == {"temperature": "36,5"}
