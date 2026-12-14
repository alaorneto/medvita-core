"""The ICD-10 inside the diagnoses card (#352): several codes at once, the principal marked, the term never in a URL."""

import json
import re

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from ..forms import DiagnosesInput, diagnosis_lines
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare, save, start

ICD_SAMPLE = "J45;Asma\nJ45.0;Asma predominantemente alérgica\nJ45.1;Asma não-alérgica\n"
ASSESSMENT = "med_records.assessment"


@pytest.fixture
def ready(clinic, tmp_path):
    sample = tmp_path / "cid10.csv"
    sample.write_text(ICD_SAMPLE, encoding="utf-8")
    call_command("load_icd10", str(sample), "--confirm")
    return prepare(clinic)


@pytest.fixture
def draft(ready):
    chart = open_chart(ready, new_patient(ready))
    encounter = start(ready, chart)
    save(ready, encounter, "med_records.free_text", text="queixa inicial")
    return encounter.header.sysid


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def edit_url(ready, encounter_id):
    return reverse("med_records:encounter_edit", args=(ready.org_a.pk, encounter_id))


def current(ready, encounter_id):
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().encounter(actor=actor, encounter_id=encounter_id)


def posted(ready, encounter_id, action, **fields):
    """The stored free text (card 0) and a new assessment (card 1), as the editor posts them."""
    info = current(ready, encounter_id)
    (stored, *rest) = info.sections
    data = {
        "action": action,
        "revision": info.header.revision,
        "cards": 2,
        "s0-section": stored.sysid,
        "s0-text": "queixa inicial",
    }
    assessment = next((section for section in rest if section.section_type == ASSESSMENT), None)
    if assessment is not None:
        data["s1-section"] = assessment.sysid
    else:
        data.update({"s1-type": ASSESSMENT, "s1-position": 0})
    data.update(fields)
    return data


def stored_diagnoses(ready, encounter_id):
    section = next(s for s in current(ready, encounter_id).sections if s.section_type == ASSESSMENT)
    return json.loads(section.data_json)["diagnoses"]


def test_the_widget_sends_a_line_per_row_with_the_principal_first():
    widget = DiagnosesInput()
    data = {"d": ["J45.0 Asma alérgica", "J45.1 Asma não-alérgica", "J45.0 repetido"], "d_primary": "J45.1"}

    class Post(dict):
        def getlist(self, key):
            value = self.get(key, [])
            return value if isinstance(value, list) else [value]

    assert widget.value_from_datadict(Post(data), None, "d") == "J45.1 Asma não-alérgica\nJ45.0 Asma alérgica"
    typed = Post({"d": [], "d_typed": "a00 Cólera"})
    assert widget.value_from_datadict(typed, None, "d") == "A00 Cólera"
    assert diagnosis_lines("J45 Asma\n\n j45 outra") == [("J45", "Asma")]


def test_the_search_button_answers_on_the_card_and_saves_first(ready, draft):
    client = client_for(ready.a.doctor)
    response = client.post(
        edit_url(ready, draft),
        posted(ready, draft, "icd_search:s1-diagnoses", **{"s1-diagnoses_search": "asma", "s1-diagnoses_typed": ""}),
    )
    assert response.status_code == 200
    html = response.content.decode()
    assert 'name="s1-diagnoses_pick" value="J45.0"' in html and 'name="s1-diagnoses_pick" value="J45.1"' in html
    assert 'value="asma"' in html  # The term stays in its field, sent by POST.


def test_several_ticked_codes_are_added_at_once_with_the_catalog_description(ready, draft):
    client = client_for(ready.a.doctor)
    response = client.post(
        edit_url(ready, draft),
        posted(
            ready,
            draft,
            "icd_add:s1-diagnoses",
            **{"s1-diagnoses_search": "asma", "s1-diagnoses_pick": ["J45.0", "J45.1"]},
        ),
    )
    assert response.status_code == 200
    assert stored_diagnoses(ready, draft) == [
        {"code": "J45.0", "description": "Asma predominantemente alérgica", "primary": True},
        {"code": "J45.1", "description": "Asma não-alérgica", "primary": False},
    ]
    html = response.content.decode()
    assert 'value="J45.0" checked' in html  # The results again, the chosen ones ticked.
    # After the save the editor draws the stored sections in their order: the assessment may be another card.
    assert re.search(r'name="s\d-diagnoses_primary" value="J45\.0" checked', html)


def test_the_principal_and_a_removal_are_saved(ready, draft):
    client = client_for(ready.a.doctor)
    lines = {"s1-diagnoses": ["J45.0 Asma predominantemente alérgica", "J45.1 Asma não-alérgica"]}
    client.post(edit_url(ready, draft), posted(ready, draft, "save", **lines, **{"s1-diagnoses_primary": "J45.1"}))
    assert [row["code"] for row in stored_diagnoses(ready, draft) if row["primary"]] == ["J45.1"]
    client.post(
        edit_url(ready, draft),
        posted(ready, draft, "icd_remove:s1-diagnoses:J45.1", **lines, **{"s1-diagnoses_primary": "J45.1"}),
    )
    assert stored_diagnoses(ready, draft) == [
        {"code": "J45.0", "description": "Asma predominantemente alérgica", "primary": True}
    ]


def test_a_typed_diagnosis_is_checked_like_any_other(ready, draft):
    response = client_for(ready.a.doctor).post(
        edit_url(ready, draft), posted(ready, draft, "save", **{"s1-diagnoses_typed": "45 sem letra"})
    )
    assert response.status_code == 400 and "Confira o código da linha 1" in response.content.decode()


def test_an_action_on_a_field_that_is_not_there_is_refused(ready, draft):
    response = client_for(ready.a.doctor).post(edit_url(ready, draft), posted(ready, draft, "icd_add:s9-diagnoses"))
    assert response.status_code == 404


def test_the_search_route_answers_boxes_by_post_only(ready):
    url = reverse("med_records:icd_search", args=(ready.org_a.pk,))
    client = client_for(ready.a.doctor)
    assert client.get(url, {"q": "asma", "field": "s1-diagnoses"}).status_code == 405
    response = client.post(url, {"q": "asma", "field": "s1-diagnoses", "chosen": ["J45.1"]})
    html = response.content.decode()
    assert response.status_code == 200 and "<html" not in html
    assert (
        'name="s1-diagnoses_pick" value="J45.1"' in html
        and 'data-code="J45.1" data-description="Asma não-alérgica" checked' in html
    )
    assert (
        'value="J45.0" data-picker-option data-code="J45.0" data-description="Asma predominantemente alérgica">' in html
    )
    assert client.post(url, {"q": "asma", "field": "<script>"}).status_code == 404
    nothing = client.post(url, {"q": "zzzz", "field": "s1-diagnoses"}).content.decode()
    assert "Nenhum código encontrado" in nothing
    other_clinic = client_for(ready.b.doctor).post(
        reverse("med_records:icd_search", args=(ready.org_a.pk,)), {"q": "asma", "field": "s1-diagnoses"}
    )
    assert other_clinic.status_code in (403, 404)


def test_the_editor_draws_the_picker_with_its_route(ready, draft):
    html = client_for(ready.a.doctor).get(edit_url(ready, draft) + f"?add={ASSESSMENT}").content.decode()
    route = reverse("med_records:icd_search", args=(ready.org_a.pk,))
    assert f'data-picker-url="{route}"' in html
    assert 'id="id_s1-diagnoses" name="s1-diagnoses_search" type="search"' in html
    assert 'value="icd_search:s1-diagnoses" class="search-field-submit"' in html
    assert 'name="cid"' not in html  # The old search beside "Acrescentar seção" is gone.
