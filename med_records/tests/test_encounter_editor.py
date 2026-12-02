"""The draft editor is one form: no typed text is lost, and signing seals exactly what was sent (#117)."""

import re
from collections import Counter

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from skeleton.service_api import NotFound

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare, save, start

ICD_SAMPLE = "J45;Asma\nJ45.0;Asma predominantemente alérgica\n"


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def draft(ready):
    chart = open_chart(ready, new_patient(ready))
    encounter = start(ready, chart)
    save(ready, encounter, "med_records.free_text", text="queixa inicial")
    return encounter.header.sysid


def doctor_client(ready, user=None):
    client = Client()
    client.force_login(user or ready.a.doctor)
    return client


def edit_url(ready, encounter_id, name="encounter_edit"):
    return reverse(f"med_records:{name}", args=(ready.org_a.pk, encounter_id))


def info(ready, encounter_id):
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().encounter(actor=actor, encounter_id=encounter_id)


def two_cards(ready, encounter_id, *, first_text, systolic, action):
    """The stored free text (card 0) and a new vitals card (card 1), as the editor posts them."""
    current = info(ready, encounter_id)
    (stored,) = current.sections
    return {
        "action": action,
        "revision": current.header.revision,
        "cards": 2,
        "s0-section": stored.sysid,
        "s0-text": first_text,
        "s1-type": "med_records.vitals",
        "s1-position": 0,
        "s1-systolic": systolic,
    }


def test_signing_seals_the_text_that_was_never_saved_on_its_own(ready, draft):
    client = doctor_client(ready)
    response = client.post(
        edit_url(ready, draft), two_cards(ready, draft, first_text="texto novo", systolic="130", action="sign")
    )
    assert response.status_code == 302 and response["Location"] == edit_url(ready, draft, "encounter_sign")
    signed = client.post(response["Location"], {"revision": info(ready, draft).header.revision})
    assert signed.status_code == 302
    sealed = info(ready, draft)
    assert sealed.header.signed
    texts = {section.section_type: section for section in sealed.sections}
    assert texts["med_records.free_text"].text == "texto novo"
    assert '"systolic":130' in texts["med_records.vitals"].data_json.replace(" ", "")


def test_an_invalid_field_keeps_everything_typed_and_saves_nothing(ready, draft):
    before = info(ready, draft).header.revision
    response = doctor_client(ready).post(
        edit_url(ready, draft), two_cards(ready, draft, first_text="não se perde", systolic="abc", action="sign")
    )
    assert response.status_code == 400
    html = response.content.decode()
    assert "não se perde" in html and 'value="abc"' in html
    assert "Nada foi salvo" in html and 'id="id_s1-systolic"' in html and "errorlist" in html
    after = info(ready, draft)
    assert after.header.revision == before and not after.header.signed
    assert [section.text for section in after.sections] == ["queixa inicial"]


@pytest.mark.parametrize("action", ["add", "search", "template", "save"])
def test_every_button_saves_what_was_typed(ready, draft, action):
    data = two_cards(ready, draft, first_text=f"digitado antes de {action}", systolic="", action=action)
    data.update({"add_type": "med_records.plan", "cid": "asma", "template_name": "Meu modelo"})
    response = doctor_client(ready).post(edit_url(ready, draft), data)
    assert response.status_code in (200, 302), response.status_code
    assert [section.text for section in info(ready, draft).sections] == [f"digitado antes de {action}"]


def test_the_editor_repeats_no_id(ready, draft):
    html = doctor_client(ready).get(edit_url(ready, draft) + "?add=med_records.vitals").content.decode()
    repeated = [name for name, count in Counter(re.findall(r'\bid="([^"]+)"', html)).items() if count > 1]
    assert repeated == []
    chart_tab = reverse("med_records:patient_section", args=(ready.org_a.pk, info(ready, draft).header.patient_id))
    page = doctor_client(ready).get(chart_tab).content.decode()
    assert [name for name, count in Counter(re.findall(r'\bid="([^"]+)"', page)).items() if count > 1] == []


def test_a_found_code_goes_into_the_diagnoses(ready, draft, tmp_path):
    sample = tmp_path / "cid10.csv"
    sample.write_text(ICD_SAMPLE, encoding="utf-8")
    call_command("load_icd10", str(sample), "--confirm")
    current = info(ready, draft)
    (stored,) = current.sections
    data = {
        "revision": current.header.revision,
        "cards": 2,
        "s0-section": stored.sysid,
        "s0-text": "queixa inicial",
        "s1-type": "med_records.assessment",
        "s1-position": 0,
        "s1-diagnoses": "",
        "cid": "asma",
    }
    client = doctor_client(ready)
    found = client.post(edit_url(ready, draft), {**data, "action": "search"})
    assert found.status_code == 200 and 'value="use_icd:J45.0"' in found.content.decode()
    data["revision"] = info(ready, draft).header.revision
    used = client.post(edit_url(ready, draft), {**data, "action": "use_icd:J45.0"})
    assert used.status_code == 200
    diagnoses = next(s for s in info(ready, draft).sections if s.section_type == "med_records.assessment")
    assert '"code":"J45.0"' in diagnoses.data_json.replace(" ", "")


def test_discarding_asks_first_and_only_the_author_discards(ready, draft):
    address = edit_url(ready, draft, "encounter_discard")
    client = doctor_client(ready)
    page = client.get(address)
    assert page.status_code == 200 and "Isso não se desfaz" in page.content.decode()
    assert doctor_client(ready, ready.a.reception).get(address).status_code == 404
    assert doctor_client(ready, ready.b.doctor).get(address).status_code == 404
    assert info(ready, draft).header.signed is False  # The GET changed nothing.
    response = client.post(address, {"revision": info(ready, draft).header.revision})
    assert response.status_code == 302
    with ready.as_user(ready.a.doctor) as actor, pytest.raises(NotFound):
        RecordsService().encounter(actor=actor, encounter_id=draft)


def test_a_stale_revision_signs_nothing(ready, draft):
    client = doctor_client(ready)
    stale = info(ready, draft).header.revision
    save(ready, info(ready, draft), "med_records.free_text", text="mudou em outra aba")
    response = client.post(edit_url(ready, draft, "encounter_sign"), {"revision": stale})
    assert response.status_code == 409 and "mudou desde que a página abriu" in response.content.decode()
    assert not info(ready, draft).header.signed


# ------------------------------------------------------------------ #194: the page as the browser sends it

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def editor_html(ready, encounter_id, query=""):
    response = doctor_client(ready).get(edit_url(ready, encounter_id) + query)
    assert response.status_code == 200
    return response.content.decode()


def test_the_editor_form_holds_no_required_field_of_another_form(ready, draft):
    from .browser import forms

    pages = {
        "rascunho": editor_html(ready, draft, "?add=med_records.vitals"),
        "erro": doctor_client(ready)
        .post(edit_url(ready, draft, "encounter_attach"), {})
        .content.decode(),  # The page that comes back from a refused file still keeps the file apart.
    }
    for name, html in pages.items():
        page = forms(html)
        (editor,) = [form for form in page if "encounter-editor" in form.attrs.get("class", "")]
        assert [control.name for control in editor.controls if control.required] == [], name
        assert "file" not in {control.name for control in editor.controls}, name
        assert "enctype" not in editor.attrs, name
        (attach,) = [form for form in page if form.attrs.get("action", "").endswith("/attach/")]
        assert [
            (control.name, control.required) for control in attach.controls if control.name != "csrfmiddlewaretoken"
        ] == [("file", True)], name


@pytest.mark.parametrize("button", ["Acrescentar", "Buscar", "Salvar rascunho", "Revisar e assinar"])
def test_every_button_of_the_rendered_editor_sends_with_the_file_empty(ready, draft, button):
    from .browser import submit

    response = submit(doctor_client(ready), edit_url(ready, draft), button, {"s0-text": f"escrito antes de {button}"})
    assert response.status_code in (200, 302), response.status_code
    assert [section.text for section in info(ready, draft).sections] == [f"escrito antes de {button}"]


def test_written_signed_and_amended_through_the_rendered_pages(ready, draft):
    from .browser import submit

    client = doctor_client(ready)
    added = submit(client, edit_url(ready, draft), "Acrescentar", {"add_type": "med_records.vitals"})
    assert added.status_code == 302
    saved = submit(client, added["Location"], "Salvar rascunho", {"s0-text": "queixa escrita", "s1-systolic": "120"})
    assert saved.status_code == 302
    review = submit(client, edit_url(ready, draft), "Revisar e assinar")
    assert review.status_code == 302 and review["Location"] == edit_url(ready, draft, "encounter_sign")
    signed = submit(client, review["Location"], "Assinar o atendimento")
    assert signed.status_code == 302
    sealed = info(ready, draft)
    assert sealed.header.signed
    assert {section.section_type for section in sealed.sections} == {"med_records.free_text", "med_records.vitals"}
    encounter_page = reverse("med_records:encounter", args=(ready.org_a.pk, draft))
    amended = submit(client, encounter_page, "Criar adendo", {"text": "correção da queixa"})
    assert amended.status_code == 302
    addendum_id = amended["Location"].rstrip("/").split("/")[-2]
    review = submit(client, amended["Location"], "Revisar e assinar")
    assert review.status_code == 302
    assert submit(client, review["Location"], "Assinar o atendimento").status_code == 302
    addendum = info(ready, addendum_id)
    assert addendum.header.kind == "addendum" and addendum.header.signed
    assert "correção da queixa" in [section.text for section in addendum.sections]


def test_the_file_goes_by_its_own_form_and_shows_in_the_list(ready, draft):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from .browser import submit

    before = info(ready, draft).header.revision
    upload = SimpleUploadedFile("exame-joana.pdf", PDF, content_type="application/pdf")
    response = submit(doctor_client(ready), edit_url(ready, draft), "Anexar", {"file": upload})
    assert response.status_code == 302 and response["Location"] == edit_url(ready, draft)
    with ready.as_user(ready.a.doctor) as actor:
        (attached,) = RecordsService().attachments(actor=actor, encounter_id=draft)
    # The name may carry the patient's: only the extension is kept, which the core checks against the content.
    assert attached.filename == "anexo.pdf"
    html = editor_html(ready, draft)
    assert f"attachments/{attached.sysid}/?encounter={draft}" in html
    assert info(ready, draft).header.revision == before  # The draft itself did not change.


def test_a_file_left_empty_is_refused_on_the_field_and_the_draft_does_not_change(ready, draft):
    from .browser import BlockedByTheBrowser, submit

    before = info(ready, draft)
    with pytest.raises(BlockedByTheBrowser):
        submit(doctor_client(ready), edit_url(ready, draft), "Anexar")
    response = doctor_client(ready).post(edit_url(ready, draft, "encounter_attach"), {})
    assert response.status_code == 400
    html = response.content.decode()
    assert "Escolha um arquivo." in html and 'href="#file"' in html and 'aria-invalid="true"' in html
    after = info(ready, draft)
    assert after.header.revision == before.header.revision
    assert [section.text for section in after.sections] == ["queixa inicial"]
    with ready.as_user(ready.a.doctor) as actor:
        assert RecordsService().attachments(actor=actor, encounter_id=draft) == ()


def test_only_the_author_attaches_to_the_draft(ready, draft):
    from django.core.files.uploadedfile import SimpleUploadedFile

    address = edit_url(ready, draft, "encounter_attach")
    for user in (ready.a.reception, ready.b.doctor):
        upload = SimpleUploadedFile("x.pdf", PDF, content_type="application/pdf")
        assert doctor_client(ready, user).post(address, {"file": upload}).status_code == 404
    with ready.as_user(ready.a.doctor) as actor:
        assert RecordsService().attachments(actor=actor, encounter_id=draft) == ()
