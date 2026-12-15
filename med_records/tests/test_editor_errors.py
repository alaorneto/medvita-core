"""The encounter editor tells every mistake on its field, with what to type, and loses nothing typed (#157)."""

import re

from ..extension import SectionField, SectionType, isolated_registries
from ..forms import section_form
from ..sections import BASIC_TYPES, field_errors
from ..service_api import ConsumableItem, register_consumable_provider
from .test_encounter_editor import doctor_client, draft, edit_url, info, ready, two_cards  # noqa: F401 - fixtures

VITALS = next(item for item in BASIC_TYPES if item.code == "med_records.vitals")
ASSESSMENT = next(item for item in BASIC_TYPES if item.code == "med_records.assessment")
EXTENSION = SectionType(
    "med_records.test_scale",
    "Escala",
    (SectionField("score", "Pontuação", "integer", required=True, min=0, max=10), SectionField("note", "Nota", "text")),
)
LINK = re.compile(r'<a href="#([^"]*)">([^<]*)</a>')


def test_the_messages_say_what_to_type():
    assert field_errors(VITALS, {"temperature": "50,7"}) == {"temperature": "Entre 30 e 45 °C."}
    assert field_errors(VITALS, {"weight": "0,1"}) == {"weight": "Entre 0,3 e 500 kg."}
    assert field_errors(VITALS, {"temperature": "36.6a"}) == {
        "temperature": "Use só números, com vírgula para decimais (ex.: 36,5)."
    }
    assert field_errors(VITALS, {"systolic": "12,5"}) == {"systolic": "Use só números inteiros."}
    diagnoses = [{"code": "J45.0", "description": "Asma"}, {"code": "45", "description": "?"}]
    (message,) = field_errors(ASSESSMENT, {"diagnoses": diagnoses}).values()
    assert message.startswith("Confira o código da linha 2:")


def test_no_message_repeats_the_value_typed():
    for typed in ("50,7", "36.6a", "1234567"):
        for message in field_errors(VITALS, {"temperature": typed, "systolic": typed}).values():
            assert typed not in message, message


def test_a_required_field_of_an_extension_is_marked_and_refused_empty():
    blank = section_form(EXTENSION, {"p-score": "", "p-note": ""}, prefix="p")
    assert blank.is_valid()  # A card nobody typed in is not a section yet.
    form = section_form(EXTENSION, {"p-score": "", "p-note": "observação"}, prefix="p")
    assert not form.is_valid()
    assert form.errors["score"] == ["Preencha este campo."]
    assert form.fields["score"].required and not form.fields["note"].required
    assert "required" not in str(form["score"])  # The browser does not block the editor's other buttons.


def test_a_temperature_out_of_range_is_told_on_the_field_and_nothing_is_saved(ready, draft):  # noqa: F811
    before = info(ready, draft).header.revision
    data = two_cards(ready, draft, first_text="não se perde", pressure="", action="save")
    data["s1-temperature"] = "50,7"
    response = doctor_client(ready).post(edit_url(ready, draft), data)
    assert response.status_code == 400
    html = response.content.decode()
    assert re.search(r'id="id_s1-temperature_error"[^>]*>\s*<li>Entre 30 e 45 °C.', html)
    assert re.search(r'<input[^>]*name="s1-temperature"[^>]*aria-invalid="true"', html)
    links = dict(LINK.findall(html.split("data-error-summary", 1)[1].split("</div>", 1)[0]))
    assert links == {"id_s1-temperature": "Sinais vitais · Temperatura: Entre 30 e 45 °C."}
    assert 'value="50,7"' in html and "não se perde" in html
    assert info(ready, draft).header.revision == before


def test_the_item_used_and_the_template_name_come_back_as_typed(ready, draft):  # noqa: F811
    with isolated_registries():
        register_consumable_provider(
            "med_records.test_stock", lambda *, actor: (ConsumableItem("gauze", "Gaze estéril", "un"),)
        )
        data = two_cards(ready, draft, first_text="x", pressure="", action="consumption_add")
        data.update(
            {"item": "med_records.test_stock|gauze", "quantity": "dois", "lot": "L-77", "template_name": "Curativo"}
        )
        response = doctor_client(ready).post(edit_url(ready, draft), data)
    assert response.status_code == 400
    html = response.content.decode()
    assert 'value="dois"' in html and 'value="L-77"' in html and 'value="Curativo"' in html
    assert re.search(r'id="quantity_error"', html) and 'href="#quantity"' in html
    assert '<option value="med_records.test_stock|gauze" selected>' in html


def test_the_editor_loads_the_optional_script_and_says_what_enter_does_without_it(ready, draft):  # noqa: F811
    html = doctor_client(ready).get(edit_url(ready, draft)).content.decode()
    assert re.search(r'<script src="[^"]*med_records/med_records\.js" defer>', html)
    assert "data-unsaved-warning" in html and "data-enter-action" in html
    # #378: the ICD-10 and the exams are the core's live fields; no search of the app's own is left.
    assert "data-picker" not in html and "Use a lupa para buscar" not in html
