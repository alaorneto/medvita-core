"""The anthropometry of the encounter (#200): weight, height and circumferences, the BMI computed on saving.

The section is a basic section type of the records: its values are the encounter's sections (clinical
content, derived from the encounter, sealed when it is signed), so who does not read the archive reads
none of them.
"""

import json

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Forbidden, InvalidInput, NotFound

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare, save, start

KIND = "med_records.anthropometry"


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def draft(ready):
    chart = open_chart(ready, new_patient(ready))
    encounter = start(ready, chart)
    save(ready, encounter, "med_records.free_text", text="avaliação nutricional")
    return encounter.header.sysid


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def page(ready, name, encounter_id, organization=None):
    return reverse(f"med_records:{name}", args=((organization or ready.org_a).pk, encounter_id))


def info(ready, encounter_id):
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().encounter(actor=actor, encounter_id=encounter_id)


def stored(ready, encounter_id):
    sections = {section.section_type: section for section in info(ready, encounter_id).sections}
    return json.loads(sections[KIND].data_json) if KIND in sections else None


def save_measures(ready, encounter_id, data):
    revision = info(ready, encounter_id).header.revision
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().save_section(
            actor=actor,
            encounter_id=encounter_id,
            section_type=KIND,
            data=tuple(data.items()),
            expected_revision=revision,
        )


def write_through_the_editor(ready, encounter_id, typed, *, extra=None):
    """Add the section by the rendered editor and press "Salvar rascunho" with ``typed`` in its card."""
    from .browser import payload, submit

    client = client_for(ready.a.doctor)
    added = submit(client, page(ready, "encounter_edit", encounter_id), "Acrescentar", {"add_type": KIND})
    assert added.status_code == 302
    form = client.get(added["Location"]).content.decode()
    action, data = payload(form, "Salvar rascunho", {f"s1-{name}": value for name, value in typed.items()})
    data.update(extra or {})  # What a forged request adds beyond the rendered form.
    return client, client.post(action or added["Location"], data)


def test_the_measures_give_the_bmi_in_the_editor_the_signed_encounter_and_the_print(ready, draft):
    from .browser import submit

    client, saved = write_through_the_editor(ready, draft, {"weight": "96", "height": "1,75", "abdominal": "108"})
    assert saved.status_code == 302
    assert stored(ready, draft) == {"weight": "96", "height": "175", "abdominal": "108", "bmi": "31.3"}
    editor = client.get(page(ready, "encounter_edit", draft)).content.decode()
    assert "IMC (calculado): <strong>31,3 kg/m²</strong>. Faixa de adulto: obesidade grau I." in editor
    review = submit(client, page(ready, "encounter_edit", draft), "Revisar e assinar")
    assert submit(client, review["Location"], "Assinar o atendimento").status_code == 302
    assert info(ready, draft).header.signed
    for name in ("encounter", "encounter_print"):
        html = client.get(page(ready, name, draft)).content.decode()
        assert "Antropometria" in html
        assert '<dt>Peso</dt><dd class="clinical-text">96 kg</dd>' in html
        assert '<dt>Altura</dt><dd class="clinical-text">175 cm</dd>' in html
        assert '<dt>Circunferência abdominal</dt><dd class="clinical-text">108 cm</dd>' in html
        assert "<dt>Circunferência da cintura</dt>" not in html  # #349: only what was registered.
        assert "31,3 kg/m²" in html and "Faixa de adulto: obesidade grau I." in html


def test_the_height_in_centimetres_gives_the_same_bmi(ready, draft):
    save_measures(ready, draft, {"weight": "96", "height": "175"})
    assert stored(ready, draft)["bmi"] == "31.3"
    save_measures(ready, draft, {"weight": "96,0", "height": 1.75})
    assert stored(ready, draft) == {"weight": "96", "height": "175", "bmi": "31.3"}


def test_the_seal_covers_the_bmi(ready, draft):
    save_measures(ready, draft, {"weight": "70", "height": "1,75"})
    revision = info(ready, draft).header.revision
    with ready.as_user(ready.a.doctor) as actor:
        signed = RecordsService().sign_encounter(actor=actor, encounter_id=draft, expected_revision=revision)
        assert signed.header.signed
        assert RecordsService().verify_encounter(actor=actor, encounter_id=draft).valid
    assert stored(ready, draft)["bmi"] == "22.9"


@pytest.mark.parametrize(
    ("typed", "field", "message"),
    [
        ({"weight": "0", "height": "1,75"}, "weight", "Use um valor entre 0,3 e 500 kg."),
        ({"weight": "96", "height": "3,5"}, "height", "Use um valor entre 20 e 260 cm."),
        ({"weight": "96", "height": "abc"}, "height", "Use só números, com vírgula para decimais"),
    ],
)
def test_a_value_out_of_range_is_refused_on_its_field_and_nothing_is_saved(ready, draft, typed, field, message):
    before = info(ready, draft).header.revision
    _client, response = write_through_the_editor(ready, draft, typed)
    assert response.status_code == 400
    html = response.content.decode()
    assert "Nada foi salvo" in html and f'id="id_s1-{field}"' in html and message in html
    assert info(ready, draft).header.revision == before and stored(ready, draft) is None
    with pytest.raises(InvalidInput) as refused:
        save_measures(ready, draft, typed)
    assert f"data.{field}" in refused.value.errors
    assert stored(ready, draft) is None


def test_a_bmi_sent_with_the_measures_is_ignored(ready, draft):
    _client, saved = write_through_the_editor(
        ready, draft, {"weight": "96", "height": "175"}, extra={"s1-bmi": "18.0", "bmi": "18.0"}
    )
    assert saved.status_code == 302
    assert stored(ready, draft)["bmi"] == "31.3"
    # The service drops a BMI it did not compute, also without the measures.
    save_measures(ready, draft, {"waist": "90", "bmi": "18.0"})
    assert stored(ready, draft) == {"waist": "90"}


def test_who_does_not_read_the_archive_does_not_read_the_section(ready, draft):
    save_measures(ready, draft, {"weight": "96", "height": "175"})
    for user in (ready.a.reception, ready.a.finance):
        with ready.as_user(user) as actor, pytest.raises((NotFound, Forbidden)):
            RecordsService().encounter(actor=actor, encounter_id=draft)
        for name in ("encounter", "encounter_print", "encounter_edit"):
            assert client_for(user).get(page(ready, name, draft)).status_code == 404
    # Organization B does not read it either, by its own pages.
    other = client_for(ready.b.doctor)
    for name in ("encounter", "encounter_print"):
        assert other.get(page(ready, name, draft, organization=ready.org_b)).status_code == 404


def test_the_section_is_offered_to_who_writes_the_encounter(ready, draft):
    html = client_for(ready.a.doctor).get(page(ready, "encounter_edit", draft)).content.decode()
    assert f'<option value="{KIND}">Antropometria</option>' in html
