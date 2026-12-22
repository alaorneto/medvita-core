"""A document kind with the editor of its own app (#477): no common page writes, issues or replaces it.

``med_example.protocol`` has an editor (``med_example:protocol``) and ``med_example.letter`` has none.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_records.extension import isolated_registries
from applications.med_records.models import AccessLog, ClinicalDocument, EntryTemplate, PatientChart
from applications.med_records.service_api import DocumentKind, RecordsService, register_document_kind
from skeleton.service_api import Conflict, NotFound
from skeleton.service_api.records import RecordSealService
from skeleton.testing.applications import activate_app, open_app
from tests.journey import new_patient, set_up

PROTOCOL, LETTER = "med_example.protocol", "med_example.letter"
CHANGED = {"title": "Outro título", "body": "Texto que burla a regra.", "action": "issue"}


@pytest.fixture
def ready(clinic):
    set_up(clinic, clinic.a)
    set_up(clinic, clinic.b)
    open_app("med_example")
    for organization in (clinic.org_a, clinic.org_b):
        activate_app("med_example", organization.pk)
    patient = new_patient(clinic, clinic.a, full_name="Paciente do Protocolo")
    with clinic.as_user(clinic.a.doctor) as doctor:
        RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
    return clinic


def chart_of(clinic):
    with clinic.as_user(clinic.a.doctor):
        return PatientChart.objects.get()


def drafted(clinic, kind=PROTOCOL, *, key="draft", issue=False, **values):
    records, chart = RecordsService(), chart_of(clinic)
    with clinic.as_user(clinic.a.doctor) as doctor:
        info = records.draft_document(
            actor=doctor,
            chart_id=chart.sysid,
            kind=kind,
            body="Protocolo inicial.",
            idempotency_key=key,
            **values,
        )
        if issue:
            info = records.issue_document(
                actor=doctor, document_id=info.header.sysid, expected_revision=info.header.revision
            )
    return info.header


def client_of(user):
    client = Client()
    client.force_login(user)
    return client


def common(clinic, name, *args, side=None):
    return reverse(f"med_records:{name}", args=((side or clinic.a).organization.pk, *args))


def editor(clinic, header):
    return reverse("med_example:protocol", args=(clinic.org_a.pk, header.sysid))


def stored(clinic):
    """Every document of the chart, as the database has it."""
    with clinic.as_user(clinic.a.doctor):
        return sorted(ClinicalDocument.objects.values_list("pk", "revision", "title", "body", "sealed_at"))


def payload(header, **values):
    return {"revision": header.revision, "idempotency_key": "again", **values}


# ------------------------------------------------------------------------------------ the contract


@pytest.mark.parametrize("route", ["protocol", "Med_Example:protocol", "med_example:", "/o/x/", "med_example:a:b", 7])
def test_the_editor_is_a_route_of_the_app_of_the_kind(route):
    with pytest.raises(ValueError, match="<app>:<route>"):
        DocumentKind(PROTOCOL, "Protocolo", editor=route)


def test_the_editor_of_another_app_is_refused():
    with pytest.raises(ValueError, match="med_example"):
        DocumentKind(PROTOCOL, "Protocolo", editor="med_records:document_edit")
    assert DocumentKind(PROTOCOL, "Protocolo").editor == ""


# ------------------------------------------------------------------------------------ creation


def test_the_kind_leaves_the_new_document_and_the_templates(ready):
    """Absent from the three forms, and refused when sent anyway; the kind without an editor stays."""
    clinic, client = ready, client_of(ready.a.doctor)
    with clinic.as_user(clinic.a.doctor) as doctor:
        for kind in (PROTOCOL, LETTER):  # A template of the kind may be older than its editor.
            RecordsService().create_template(
                actor=doctor, name=f"Modelo {kind}", kind="document", document_kind=kind, body="x", idempotency_key=kind
            )
    new = common(clinic, "document_new", chart_of(clinic).sysid)
    for url, field in (
        (new, "document-kind"),
        (common(clinic, "template_new"), "document_kind"),
    ):
        html = client.get(url).content.decode()
        assert f'value="{LETTER}"' in html and PROTOCOL not in html, url
        values = {field: PROTOCOL, "name": "N", "body": "b", "idempotency_key": "new"}
        assert client.post(url, values).status_code == 400
    assert stored(clinic) == []
    with clinic.as_user(clinic.a.doctor):
        assert EntryTemplate.objects.filter(document_kind=PROTOCOL).count() == 1
    assert client.post(new, {"document-kind": LETTER, "idempotency_key": "letter"}).status_code == 302
    assert len(stored(clinic)) == 1


def test_the_encounter_does_not_offer_the_kind(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    chart = chart_of(clinic)
    with clinic.as_user(clinic.a.doctor) as doctor:
        draft = RecordsService().start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="e")
    url = common(clinic, "encounter_edit", draft.header.sysid)
    html = client.get(url).content.decode()
    assert f"document:{LETTER}" in html and f"document:{PROTOCOL}" not in html
    revision = re.search(r'name="revision" value="(\d+)"', html).group(1)
    sent = client.post(url, {"revision": revision, "idempotency_key": "k", "action": f"document:{PROTOCOL}"})
    assert sent.status_code == 404 and stored(clinic) == []


# ------------------------------------------------------------------------------------ the common pages


def test_a_draft_is_changed_and_issued_only_in_its_editor(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    header = drafted(clinic)
    before = stored(clinic)
    for name in ("document_edit", "document_issue"):
        url = common(clinic, name, header.sysid)
        opened = client.get(url)
        assert (opened.status_code, opened["Location"]) == (302, editor(clinic, header)), name
        refused = client.post(url, payload(header, **CHANGED))
        html = refused.content.decode()
        assert refused.status_code == 409 and "Nada foi gravado" in html and editor(clinic, header) in html, name
        # A reason in the POST makes the confirmation run before the view: refused all the same.
        assert client.post(url, payload(header, reason="x", **CHANGED)).status_code == 409
        assert stored(clinic) == before
    # A draft is not replaced: its page, without writing.
    replace = common(clinic, "document_replace", header.sysid)
    assert client.get(replace)["Location"] == common(clinic, "document", header.sysid)
    assert client.post(replace, payload(header)).status_code == 409 and stored(clinic) == before
    # The app's own rule decides, and its code goes on using the same service.
    assert client.post(editor(clinic, header), {"body": "Sem a regra"}).status_code == 400
    assert stored(clinic) == before
    assert client.post(editor(clinic, header), {"body": "Protocolo final."}).status_code == 302
    assert stored(clinic)[0][3:4] == ("Protocolo final.",) and stored(clinic)[0][4] is not None


def test_an_issued_document_is_replaced_only_in_its_editor(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    header = drafted(clinic, issue=True)
    before = stored(clinic)
    page = client.get(common(clinic, "document", header.sysid)).content.decode()
    assert editor(clinic, header) in page and common(clinic, "document_replace", header.sysid) not in page
    url = common(clinic, "document_replace", header.sysid)
    assert client.get(url)["Location"] == editor(clinic, header)
    assert client.post(url, payload(header)).status_code == 409 and stored(clinic) == before
    for name in ("document_edit", "document_issue"):  # Issued: nothing to go on with.
        url = common(clinic, name, header.sysid)
        assert client.get(url)["Location"] == common(clinic, "document", header.sysid)
        assert client.post(url, payload(header, **CHANGED)).status_code == 409 and stored(clinic) == before
    moved = client.post(editor(clinic, header), {"idempotency_key": "new"})
    assert moved.status_code == 302 and len(stored(clinic)) == 2


def test_the_lists_lead_to_the_editor(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    chart = chart_of(clinic)
    with clinic.as_user(clinic.a.doctor) as doctor:
        draft = RecordsService().start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="e")
    header = drafted(clinic, encounter_id=draft.header.sysid)
    patient = chart.patient_id
    pages = (
        common(clinic, "drafts"),
        common(clinic, "patient_section", patient),
        common(clinic, "patient_section", patient) + "?show=documents",
        common(clinic, "encounter_edit", draft.header.sysid),
        common(clinic, "document", header.sysid),
    )
    for url in pages:
        html = client.get(url).content.decode()
        assert editor(clinic, header) in html, url
        assert common(clinic, "document_edit", header.sysid) not in html, url


def test_a_kind_without_an_editor_is_written_as_before(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    header = drafted(clinic, LETTER)
    edit, issue = (common(clinic, name, header.sysid) for name in ("document_edit", "document_issue"))
    assert client.get(edit).status_code == client.get(issue).status_code == 200
    assert client.post(edit, payload(header, title="Carta", body="Nova.", action="issue"))["Location"] == issue
    with clinic.as_user(clinic.a.doctor) as doctor:
        header = RecordsService().document_header(actor=doctor, document_id=header.sysid)
    assert client.post(issue, payload(header)).status_code == 302
    replace = common(clinic, "document_replace", header.sysid)
    assert client.get(replace).status_code == 200
    assert client.post(replace, {"idempotency_key": "again"}).status_code == 302
    assert len(stored(clinic)) == 2


# ------------------------------------------------------------------------------------ the app off, and who may


def test_with_the_app_off_the_draft_is_only_read(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    header = drafted(clinic)
    before = stored(clinic)
    page = common(clinic, "document", header.sysid)
    with clinic.app_disabled("med_example"):
        html = client.get(page).content.decode()
        assert "Protocolo inicial." in html and "está desativado" in html and "Protocolo de exemplo" in html
        assert "Continuar o rascunho" not in html
        for name in ("document_edit", "document_issue", "document_replace"):
            url = common(clinic, name, header.sysid)
            assert client.get(url)["Location"] == page, name
            assert client.post(url, payload(header, **CHANGED)).status_code == 409, name
        assert page in client.get(common(clinic, "drafts")).content.decode()
        with clinic.as_user(clinic.a.doctor) as doctor:
            records, key = RecordsService(), {"document_id": header.sysid, "expected_revision": header.revision}
            with pytest.raises(Conflict) as changed:
                records.update_document(actor=doctor, title="T", body="B", **key)
            with pytest.raises(Conflict) as issued:
                records.issue_document(actor=doctor, **key)
        assert changed.value.code == issued.value.code == "app_inactive"
    assert stored(clinic) == before
    assert client.get(common(clinic, "document_edit", header.sysid))["Location"] == editor(clinic, header)


def test_with_the_app_off_an_issued_document_is_read_printed_and_verified(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    header = drafted(clinic, issue=True)
    with clinic.app_disabled("med_example"):
        html = client.get(common(clinic, "document", header.sysid)).content.decode()
        assert "Protocolo inicial." in html and "Substituir documento" not in html and "está desativado" not in html
        assert client.get(common(clinic, "document_print", header.sysid)).status_code == 200
        with clinic.as_user(clinic.a.doctor) as doctor:
            assert RecordsService().verify_document(actor=doctor, document_id=header.sysid).valid
            status = RecordSealService().status(
                actor=doctor, table_key="med_records.clinicaldocument", record_id=header.sysid
            )
            assert status.digest == header.seal_digest
            with pytest.raises(Conflict) as refused:
                RecordsService().replace_document(actor=doctor, document_id=header.sysid, idempotency_key="r")
        assert refused.value.code == "app_inactive"
        assert client.post(common(clinic, "document_replace", header.sysid), payload(header)).status_code == 409
    assert len(stored(clinic)) == 1


def test_a_kind_no_app_registers_any_more_is_only_read(ready):
    clinic, client = ready, client_of(ready.a.doctor)
    header = drafted(clinic)
    before = stored(clinic)
    with isolated_registries(empty=True):
        assert client.post(common(clinic, "document_issue", header.sysid), payload(header)).status_code == 409
        assert "está desativado" in client.get(common(clinic, "document", header.sysid)).content.decode()
    assert stored(clinic) == before


def test_an_editor_that_does_not_answer_leaves_the_draft_to_be_read(ready, caplog):
    clinic, client = ready, client_of(ready.a.doctor)
    with isolated_registries():
        register_document_kind(DocumentKind("med_example.lost", "Perdido", editor="med_example:nowhere"))
        header = drafted(clinic, "med_example.lost")
        url = common(clinic, "document_edit", header.sysid)
        assert client.get(url)["Location"] == common(clinic, "document", header.sysid)
        assert client.post(url, payload(header, **CHANGED)).status_code == 409
    told = [row for row in caplog.records if row.getMessage() == "med_records.document_editor_unresolved"]
    assert told and all(str(header.sysid) not in repr(row.__dict__) for row in told)


def test_who_may_not_read_the_document_gets_404_everywhere(ready):
    """Another organization, by its own address or by the document's, and who has no clinical grant."""
    clinic = ready
    header = drafted(clinic)
    before = stored(clinic)
    for user, side in ((clinic.b.doctor, clinic.b), (clinic.b.doctor, clinic.a), (clinic.a.reception, clinic.a)):
        client = client_of(user)
        for name in ("document_edit", "document_issue", "document_replace"):
            url = common(clinic, name, header.sysid, side=side)
            assert client.get(url).status_code == client.post(url, payload(header)).status_code == 404, (name, url)
    with clinic.as_user(clinic.b.doctor, clinic.org_b) as other, pytest.raises(NotFound):
        RecordsService().document_header(actor=other, document_id=header.sysid)
    assert stored(clinic) == before


def test_the_header_leaves_no_reading_in_the_trail(ready):
    clinic = ready
    header = drafted(clinic)
    with clinic.as_user(clinic.a.doctor) as doctor:
        before = AccessLog.objects.count()
        found = RecordsService().document_header(actor=doctor, document_id=header.sysid)
        assert found == header and AccessLog.objects.count() == before
