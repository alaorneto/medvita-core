"""The ICD-10 of the diagnoses (#352, #378): the core's live field, the principal marked, codes only from the catalog."""

import json
import logging
import re

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from ..pickers import DiagnosesSelect, diagnosis_lines
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare, save, start

ICD_SAMPLE = "J45;Asma\nJ45.0;Asma predominantemente alérgica\nJ45.1;Asma não-alérgica\n"
ASSESSMENT = "med_records.assessment"


@pytest.fixture
def bare(clinic):
    return prepare(clinic)


@pytest.fixture
def ready(bare, tmp_path):
    sample = tmp_path / "cid10.csv"
    sample.write_text(ICD_SAMPLE, encoding="utf-8")
    call_command("load_icd10", str(sample), "--confirm")
    return bare


def new_draft(clinic):
    chart = open_chart(clinic, new_patient(clinic))
    encounter = start(clinic, chart)
    save(clinic, encounter, "med_records.free_text", text="queixa inicial")
    return encounter.header.sysid


@pytest.fixture
def draft(ready):
    return new_draft(ready)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def edit_url(ready, encounter_id):
    return reverse("med_records:encounter_edit", args=(ready.org_a.pk, encounter_id))


def live(ready, organization=None):
    return reverse("med_records:live_icd10", args=((organization or ready.org_a).pk,))


def current(ready, encounter_id):
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().encounter(actor=actor, encounter_id=encounter_id)


def posted(ready, encounter_id, action, **fields):
    """The stored free text (card 0) and the assessment (card 1), as the editor posts them."""
    info = current(ready, encounter_id)
    stored = next(section for section in info.sections if section.section_type == "med_records.free_text")
    rest = [section for section in info.sections if section is not stored]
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


class Post(dict):
    def getlist(self, key):
        value = self.get(key, [])
        return value if isinstance(value, list) else [value]


def test_the_widget_sends_the_codes_in_order_with_the_principal_first():
    widget = DiagnosesSelect()
    data = Post({"d": ["J45.0", "j45.1", "J45.0"], "d_primary": "J45.1"})
    assert widget.value_from_datadict(data, None, "d") == ["J45.1", "J45.0"]
    assert widget.value_from_datadict(Post({"d": ["J45.0", "J45.1"], "d_primary": "X99"}), None, "d") == [
        "J45.0",
        "J45.1",
    ]
    assert diagnosis_lines("J45 Asma\n\n j45 outra") == [("J45", "Asma")]


def test_the_route_answers_only_post_and_never_logs_the_term(ready, caplog):
    client = client_for(ready.a.doctor)
    assert client.get(live(ready), {"q": "asma"}).status_code == 405
    with caplog.at_level(logging.DEBUG):
        response = client.post(live(ready), {"q": "alérgica"})
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    results = json.loads(response.content)["results"]
    assert {"value": "J45.0", "label": "Asma predominantemente alérgica", "detail": "J45.0"} in results
    assert "alérgica" not in caplog.text and "al%C3%A9rgica" not in caplog.text
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(ready.a.doctor)
    assert strict.post(live(ready), {"q": "asma"}).status_code == 403
    assert client_for(ready.b.doctor).post(live(ready), {"q": "asma"}).status_code in (403, 404)


def test_the_editor_draws_the_live_field_and_the_principal(ready, draft):
    html = client_for(ready.a.doctor).get(edit_url(ready, draft) + f"?add={ASSESSMENT}").content.decode()
    assert re.search(rf'<select name="s1-diagnoses"[^>]*multiple[^>]*data-combobox-source="{live(ready)}"', html) or (
        f'data-combobox-source="{live(ready)}"' in html and 'name="s1-diagnoses"' in html
    )
    assert re.search(r'<fieldset class="[^"]*diagnoses-primary" id="id_s1-diagnoses_primary" hidden>', html)
    assert "Diagnóstico principal" in html
    assert "data-picker" not in html and "_search" not in re.sub(r"<script.*?</script>", "", html, flags=re.S)


def test_several_codes_are_saved_with_the_catalog_description_and_the_principal(ready, draft):
    client = client_for(ready.a.doctor)
    response = client.post(edit_url(ready, draft), posted(ready, draft, "save", **{"s1-diagnoses": ["J45.0", "J45.1"]}))
    assert response.status_code == 302
    assert stored_diagnoses(ready, draft) == [
        {"code": "J45.0", "description": "Asma predominantemente alérgica", "primary": True},
        {"code": "J45.1", "description": "Asma não-alérgica", "primary": False},
    ]
    client.post(
        edit_url(ready, draft),
        posted(ready, draft, "save", **{"s1-diagnoses": ["J45.0", "J45.1"], "s1-diagnoses_primary": "J45.1"}),
    )
    assert [row["code"] for row in stored_diagnoses(ready, draft)] == ["J45.1", "J45.0"]
    html = client.get(edit_url(ready, draft)).content.decode()
    assert re.search(r'<option value="J45\.1" selected[^>]*>Asma não-alérgica</option>', html)
    assert re.search(r'name="s\d-diagnoses_primary" value="J45\.1" id="[^"]+" checked>', html)
    # Taking one out leaves the other as the principal.
    client.post(edit_url(ready, draft), posted(ready, draft, "save", **{"s1-diagnoses": ["J45.0"]}))
    assert stored_diagnoses(ready, draft) == [
        {"code": "J45.0", "description": "Asma predominantemente alérgica", "primary": True}
    ]


def test_a_code_typed_outside_the_catalog_is_refused(ready, draft):
    response = client_for(ready.a.doctor).post(
        edit_url(ready, draft), posted(ready, draft, "save", **{"s1-diagnoses": ["J45.0", "Z99.9"]})
    )
    assert response.status_code == 400 and "Escolha uma opção da lista." in response.content.decode()
    assert all(section.section_type != ASSESSMENT for section in current(ready, draft).sections)


def test_a_diagnosis_saved_before_the_catalog_is_kept(bare, tmp_path):
    draft = new_draft(bare)
    typed = [{"code": "A00", "description": "Cólera", "primary": True}]
    save(bare, current(bare, draft), ASSESSMENT, (("diagnoses", typed),))
    sample = tmp_path / "cid10.csv"
    sample.write_text(ICD_SAMPLE, encoding="utf-8")
    call_command("load_icd10", str(sample), "--confirm")
    client = client_for(bare.a.doctor)
    html = client.get(edit_url(bare, draft)).content.decode()
    assert re.search(r'<option value="A00" selected[^>]*>Cólera</option>', html)
    response = client.post(edit_url(bare, draft), posted(bare, draft, "save", **{"s1-diagnoses": ["A00", "J45"]}))
    assert response.status_code == 302
    assert stored_diagnoses(bare, draft) == [
        {"code": "A00", "description": "Cólera", "primary": True},
        {"code": "J45", "description": "Asma", "primary": False},
    ]


def test_without_the_catalog_the_lines_are_typed_and_checked(bare):
    draft = new_draft(bare)
    client = client_for(bare.a.doctor)
    html = client.get(edit_url(bare, draft) + f"?add={ASSESSMENT}").content.decode()
    assert (
        re.search(r'<textarea name="s1-diagnoses"', html)
        and "data-combobox-source" not in html.split("s1-diagnoses")[1][:300]
    )
    wrong = client.post(edit_url(bare, draft), posted(bare, draft, "save", **{"s1-diagnoses": "45 sem letra"}))
    assert wrong.status_code == 400 and "Confira o código da linha 1" in wrong.content.decode()
    right = client.post(
        edit_url(bare, draft), posted(bare, draft, "save", **{"s1-diagnoses": "a00 Cólera\nI10 Hipertensão"})
    )
    assert right.status_code == 302
    assert [row["code"] for row in stored_diagnoses(bare, draft)] == ["A00", "I10"]
