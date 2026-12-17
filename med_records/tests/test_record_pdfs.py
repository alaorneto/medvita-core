"""The PDFs of the signed encounter and of the issued document (#402): the body, the core's document and the pages."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, NotFound
from skeleton.service_api.documents import DocumentService
from skeleton.testing.documents import pdf_engine_double
from skeleton.testing.jobs import run_pending_jobs

from ..clinical_pdfs import document_markdown, encounter_markdown
from ..models import AccessLog
from ..service_api import RecordsService, SectionInfo
from .helpers import grant_admin_reading, new_patient, open_chart, prepare, save, start

COMPLAINT = "Dor lombar há {três} dias"
HISTORY = "**Piora** ao sentar.\n\n- sem febre"
BODY = "Atesto que a paciente esteve em consulta; afastamento de 2 dias."


def service():
    return RecordsService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    grant_admin_reading(clinic)
    return clinic


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready, full_name="Maria Arquivo"))


def signed(ready, chart, key="enc"):
    draft = save(
        ready,
        start(ready, chart, key=key),
        "med_records.anamnesis",
        (("chief_complaint", COMPLAINT), ("history", HISTORY)),
        "Retorno em 7 dias.",
    )
    with ready.as_user(ready.a.doctor) as doctor:
        return service().sign_encounter(
            actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )


def document_draft(ready, chart, key="doc"):
    with ready.as_user(ready.a.doctor) as doctor:
        info = service().draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key=key
        )
        return service().update_document(
            actor=doctor,
            document_id=info.header.sysid,
            title="Atestado médico",
            body=BODY,
            expected_revision=info.header.revision,
        )


def issued(ready, chart, key="doc"):
    info = document_draft(ready, chart, key)
    with ready.as_user(ready.a.doctor) as doctor:
        return service().issue_document(
            actor=doctor, document_id=info.header.sysid, expected_revision=info.header.revision
        )


# ----------------------------------------------------------------------------------- the body (unit)


def test_the_encounter_body_has_the_filled_sections_with_literal_braces():
    data = {"chief_complaint": "Dor {x}", "history": "**Piora** ao sentar."}
    sections = (
        SectionInfo(uuid4(), "med_records.anamnesis", 1, 0, json.dumps(data), "Retorno {y}."),
        SectionInfo(uuid4(), "med_records.anamnesis", 1, 1, "{}", ""),  # nothing registered: left out
    )
    header = SimpleNamespace(
        occurred_at=None, author_name="Dra. Ana", author_council="CRM 1/SP", signed_at=None, seal_digest="a" * 64
    )
    body = encounter_markdown(SimpleNamespace(header=header, sections=sections), "Maria {Arquivo}", "Consulta")
    assert body.startswith("# {titulo}\n"), "only the title is a placeholder of the core"
    assert "{{x}}" in body and "{{y}}" in body and "{{Arquivo}}" in body
    assert "**Piora** ao sentar." in body, "a long text keeps its Markdown"
    assert body.count("## Anamnese") == 1, "an empty section is left out"
    assert "Queixa principal" in body and "Observações" in body and r"CRM 1\/SP" in body and "a" * 16 in body
    assert "a" * 17 not in body
    assert "---" not in body, "the core's Markdown has no thematic break: it would print as text"


def test_the_document_body_has_the_text_the_place_and_the_seal():
    header = SimpleNamespace(issued_at=None, author_name="Dr. {Rui}", author_council="", seal_digest="b" * 64)
    info = SimpleNamespace(header=header, body="Atesto **repouso** {z}.", notice="")
    body = document_markdown(info, "Maria", "Brasília")
    assert body.startswith("# {titulo}\n") and "Atesto **repouso** {{z}}." in body
    assert "Brasília" in body and r"Dr\. {{Rui}}" in body and "b" * 16 in body


# ----------------------------------------------------------------------------------- the service (integration)


def test_the_pdf_of_a_signed_encounter_is_rendered_sealed_and_downloaded(ready, chart):
    encounter = signed(ready, chart)
    other = signed(ready, chart, key="other")
    draft = start(ready, chart, key="open")
    with pdf_engine_double() as engine:
        with ready.as_user(ready.a.doctor) as doctor:
            assert service().encounter_pdfs(actor=doctor, encounter_id=draft.header.sysid) == ()
            with pytest.raises(Conflict) as refused:
                service().issue_encounter_pdf(actor=doctor, encounter_id=draft.header.sysid, idempotency_key="d")
            assert refused.value.code == "not_signed"
            queued = service().issue_encounter_pdf(
                actor=doctor, encounter_id=encounter.header.sysid, idempotency_key="pdf"
            )
            again = service().issue_encounter_pdf(
                actor=doctor, encounter_id=encounter.header.sysid, idempotency_key="pdf"
            )
            assert again.sysid == queued.sysid, "the same key gives the same document"
        run_pending_jobs()
    (html,) = engine.rendered
    assert "Dor lombar há {três} dias" in html and "Registro de atendimento" in html and encounter.header.code in html
    with ready.as_user(ready.a.doctor) as doctor:
        (listed,) = service().encounter_pdfs(actor=doctor, encounter_id=encounter.header.sysid)
        assert listed.sysid == queued.sysid and listed.state == "available" and listed.page_count == 1
        document = DocumentService().get(actor=doctor, document_id=listed.sysid)
        assert document.table_key == "med_records.encounter" and document.record_id == encounter.header.sysid
        assert document.sealed and document.template_code == "io.medvita.records.atendimento"
        assert DocumentService().content(actor=doctor, document_id=listed.sysid).startswith(b"%PDF")
        url = service().encounter_pdf_url(actor=doctor, encounter_id=encounter.header.sysid, pdf_id=listed.sysid)
        assert url and str(chart.patient_id) not in url and "Maria" not in url
        with pytest.raises(NotFound):  # A PDF of another encounter.
            service().encounter_pdf_url(actor=doctor, encounter_id=other.header.sysid, pdf_id=listed.sysid)
    with ready.as_user(ready.a.doctor):
        prints = AccessLog.objects.filter(action="print", target_id=encounter.header.sysid).count()
    assert prints >= 1, "the print is in the chart's trail"


def test_the_pdf_of_an_issued_document_is_rendered_sealed_and_downloaded(ready, chart):
    document = issued(ready, chart)
    draft = document_draft(ready, chart, key="open")
    with pdf_engine_double() as engine:
        with ready.as_user(ready.a.doctor) as doctor:
            assert service().document_pdfs(actor=doctor, document_id=draft.header.sysid) == ()
            with pytest.raises(Conflict) as refused:
                service().issue_document_pdf(actor=doctor, document_id=draft.header.sysid, idempotency_key="d")
            assert refused.value.code == "not_issued"
            queued = service().issue_document_pdf(
                actor=doctor, document_id=document.header.sysid, idempotency_key="pdf"
            )
        run_pending_jobs()
    (html,) = engine.rendered
    assert "afastamento de 2 dias" in html and "Atestado médico" in html and document.header.code in html
    with ready.as_user(ready.a.doctor) as doctor:
        (listed,) = service().document_pdfs(actor=doctor, document_id=document.header.sysid)
        assert listed.sysid == queued.sysid and listed.state == "available"
        found = DocumentService().get(actor=doctor, document_id=listed.sysid)
        assert found.table_key == "med_records.clinicaldocument" and found.record_id == document.header.sysid
        assert found.sealed and found.template_code == "io.medvita.records.documento"
        assert DocumentService().content(actor=doctor, document_id=listed.sysid).startswith(b"%PDF")
        url = service().document_pdf_url(actor=doctor, document_id=document.header.sysid, pdf_id=listed.sysid)
        assert url and "Maria" not in url
        with pytest.raises(NotFound):  # A PDF of another document.
            service().document_pdf_url(actor=doctor, document_id=draft.header.sysid, pdf_id=listed.sysid)
        assert AccessLog.objects.filter(action="print_document", target_id=document.header.sysid).exists()


def test_the_reception_and_another_organization_neither_generate_nor_download(ready, chart):
    encounter = signed(ready, chart)
    document = issued(ready, chart)
    with pdf_engine_double():
        with ready.as_user(ready.a.doctor) as doctor:
            pdf = service().issue_encounter_pdf(actor=doctor, encounter_id=encounter.header.sysid, idempotency_key="e")
            doc_pdf = service().issue_document_pdf(actor=doctor, document_id=document.header.sysid, idempotency_key="f")
        run_pending_jobs()
    for user, organization in ((ready.a.reception, ready.org_a), (ready.b.doctor, ready.org_b)):
        with ready.as_user(user, organization) as actor:
            calls = (
                lambda: service().issue_encounter_pdf(
                    actor=actor, encounter_id=encounter.header.sysid, idempotency_key="x"
                ),
                lambda: service().encounter_pdfs(actor=actor, encounter_id=encounter.header.sysid),
                lambda: service().encounter_pdf_url(actor=actor, encounter_id=encounter.header.sysid, pdf_id=pdf.sysid),
                lambda: service().issue_document_pdf(
                    actor=actor, document_id=document.header.sysid, idempotency_key="y"
                ),
                lambda: service().document_pdfs(actor=actor, document_id=document.header.sysid),
                lambda: service().document_pdf_url(
                    actor=actor, document_id=document.header.sysid, pdf_id=doc_pdf.sysid
                ),
            )
            for call in calls:
                with pytest.raises(NotFound):
                    call()


# ----------------------------------------------------------------------------------- the pages


def client_of(user):
    client = Client()
    client.force_login(user)
    return client


def test_the_pages_generate_and_download_the_pdf_and_the_draft_has_no_button(ready, chart):
    encounter = signed(ready, chart)
    document = issued(ready, chart)
    draft = start(ready, chart, key="open")
    organization = ready.org_a.pk
    doctor = client_of(ready.a.doctor)
    reception = client_of(ready.a.reception)
    pages = (
        ("encounter", encounter.header.sysid, "encounter_pdf", "encounter_pdf_download"),
        ("document", document.header.sysid, "document_pdf", "document_pdf_download"),
    )
    assert (
        "Gerar PDF"
        not in doctor.get(reverse("med_records:encounter", args=(organization, draft.header.sysid))).content.decode()
    )
    for page, record_id, generate, download in pages:
        url = reverse(f"med_records:{page}", args=(organization, record_id))
        assert "Gerar PDF" in doctor.get(url).content.decode()
        target = reverse(f"med_records:{generate}", args=(organization, record_id))
        assert reception.post(target, {"idempotency_key": "r"}).status_code == 404
        with pdf_engine_double():
            response = doctor.post(target, {"idempotency_key": f"page-{page}"})
            assert response.status_code == 302 and response["Location"] == url
            run_pending_jobs()
        html = doctor.get(url).content.decode()
        assert "PDF para o paciente" in html
        with ready.as_user(ready.a.doctor) as actor:
            listing = service().encounter_pdfs if page == "encounter" else service().document_pdfs
            (pdf,) = listing(actor=actor, **{f"{page}_id": record_id})
        link = reverse(f"med_records:{download}", args=(organization, record_id, pdf.sysid))
        assert link in html
        assert doctor.get(link).status_code == 302
        assert reception.get(link).status_code == 404
    draft_post = reverse("med_records:encounter_pdf", args=(organization, draft.header.sysid))
    assert doctor.post(draft_post, {"idempotency_key": "draft"}).status_code == 302
