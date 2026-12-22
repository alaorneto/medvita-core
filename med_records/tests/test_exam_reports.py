"""Exam reports (#357-#362): templates, the draft and the seal, the queue, the rectification and the pages."""

import base64
import re
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.events import capture_events

from ..extension import (
    ReportSection,
    ReportTemplate,
    SectionField,
    isolated_registries,
    register_report_template,
)
from ..models import AccessLog, ExamReport
from ..reference_data import TUSS_FILE, TUSS_VERSION
from ..reports import BASIC_TEMPLATE, pdf_markdown
from ..service_api import RecordsService
from .helpers import grant_admin_reading, new_patient, open_chart, prepare

HEMOGRAMA = "40304361"
CREATININA = "40301630"
CONCLUSION = "Hemograma dentro dos limites da normalidade."
PAYLOAD = {"code", "chart", "patient", "status", "replaces", "seal_digest"}

# A one-pixel PNG.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def service():
    return RecordsService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    grant_admin_reading(clinic)
    # The tests turn the load on install off (conftest): the TUSS the templates and the orders use.
    call_command("load_tuss", str(TUSS_FILE), "--version", TUSS_VERSION, "--confirm")
    return clinic


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready, full_name="Maria Laudo"))


def archive_of(clinic, side=None):
    side = side or clinic.a
    with clinic.as_user(side.doctor, side.organization) as doctor:
        (archive,) = service().archives(actor=doctor)
    return archive.sysid


def clinic_template(clinic, *, codes=(HEMOGRAMA,), key="template", **sections):
    sections = sections or {"technique": "Automação hematológica.", "conclusion": ""}
    archive = archive_of(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        return service().add_report_template(
            actor=admin,
            archive_id=archive,
            name="Hemograma",
            sections=sections,
            exam_codes=codes,
            phrases=("Sem alterações.", "Plaquetopenia leve."),
            idempotency_key=key,
        )


def issued_order(clinic, chart, codes=(HEMOGRAMA,), key="order"):
    with clinic.as_user(clinic.a.doctor) as doctor:
        order = service().draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key=key)
        order = service().add_lab_order_items(
            actor=doctor, order_id=order.header.sysid, exam_codes=codes, expected_revision=order.header.revision
        )
        return service().issue_lab_order(
            actor=doctor, order_id=order.header.sysid, expected_revision=order.header.revision
        )


def draft(clinic, chart, template_ref=None, *, user=None, key="report", **values):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().draft_report(
            actor=actor,
            chart_id=chart.sysid,
            template_ref=template_ref or BASIC_TEMPLATE.code,
            idempotency_key=key,
            **values,
        )


def fill(clinic, info, *, user=None, conclusion=CONCLUSION, sections=None, **values):
    values.setdefault("exam_name", info.header.exam_name or "Hemograma completo")
    sections = sections or {"technique": "Automação.", "findings": "Série vermelha normal.", "conclusion": conclusion}
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().update_report(
            actor=actor,
            report_id=info.header.sysid,
            sections=sections,
            expected_revision=info.header.revision,
            **values,
        )


def issue(clinic, info, *, user=None):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().issue_report(actor=actor, report_id=info.header.sysid, expected_revision=info.header.revision)


def issued_report(clinic, chart, key="report", **values):
    return issue(clinic, fill(clinic, draft(clinic, chart, key=key, **values)))


# ----------------------------------------------------------------------------------- #358: the registry


def test_the_registry_refuses_a_malformed_or_repeated_template():
    sections = (ReportSection("conclusion", "Conclusão", required=True),)
    with isolated_registries():
        with pytest.raises(ValueError):
            register_report_template(ReportTemplate("sem_ponto", "Sem ponto", sections))
        with pytest.raises(ValueError):
            register_report_template(ReportTemplate("med_records.vazio", "Sem seções", ()))
        with pytest.raises(ValueError):
            register_report_template(ReportTemplate("med_records.codigo", "Código", sections, exam_codes=("123",)))
        with pytest.raises(ValueError):
            register_report_template(
                ReportTemplate("med_records.repetida", "Repetida", (*sections, ReportSection("conclusion", "De novo")))
            )
        template = ReportTemplate(
            "med_records.eco", "Ecocardiograma", sections, fields=(SectionField("fe", "FE", "decimal"),)
        )
        register_report_template(template)
        register_report_template(template)  # The same template again is idempotent, like a section type.
        with pytest.raises(ValueError):
            register_report_template(replace(template, label="Outro"))
        register_report_template(replace(template, version=2, label="Outro"))


# ----------------------------------------------------------------------------------- #358: clinic templates


def test_a_clinic_template_is_versioned_and_only_whom_administers_the_archive_edits_it(ready):
    first = clinic_template(ready)
    assert first.version == 1 and first.source == "archive" and first.exam_codes == (HEMOGRAMA,)
    assert [name for name, _label, _text in first.sections] == ["technique", "findings", "conclusion"]
    assert clinic_template(ready).ref == first.ref, "the same key gives the same template"
    archive = archive_of(ready)
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(Forbidden):
            service().add_report_template(
                actor=doctor, archive_id=archive, name="X", sections={}, idempotency_key="doctor"
            )
        listed = service().report_templates(actor=doctor, archive_id=archive)
    assert {item.ref for item in listed} >= {first.ref, BASIC_TEMPLATE.code}
    with ready.as_user(ready.a.admin) as admin:
        current = service().report_template(actor=admin, template_id=first.sysid)
        with pytest.raises(InvalidInput):
            service().add_report_template(
                actor=admin, archive_id=archive, name="Y", sections={}, exam_codes=("99999999",), idempotency_key="y"
            )
        second = service().update_report_template(
            actor=admin,
            template_id=first.sysid,
            name="Hemograma completo",
            sections={"conclusion": "Normal."},
            exam_codes=(HEMOGRAMA,),
            expected_revision=current.revision,
        )
        with pytest.raises(Conflict):
            service().update_report_template(
                actor=admin,
                template_id=first.sysid,
                name="Velha",
                sections={},
                expected_revision=current.revision,
            )
    assert second.version == 2 and second.sysid != first.sysid and second.name == "Hemograma completo"
    with ready.as_user(ready.a.doctor) as doctor:
        names = [item.name for item in service().report_templates(actor=doctor, archive_id=archive)]
    assert "Hemograma completo" in names and "Hemograma" not in names, "only the current version is offered"
    with ready.as_user(ready.b.doctor, ready.org_b) as other:
        with pytest.raises(NotFound):
            service().report_template(actor=other, template_id=second.sysid)


def test_a_report_keeps_the_version_it_was_written_with(ready, chart):
    first = clinic_template(ready)
    report = draft(ready, chart, first.ref)
    with ready.as_user(ready.a.admin) as admin:
        current = service().report_template(actor=admin, template_id=first.sysid)
        service().update_report_template(
            actor=admin,
            template_id=first.sysid,
            name="Outro nome",
            sections={"technique": "Outra técnica."},
            exam_codes=(HEMOGRAMA,),
            expected_revision=current.revision,
        )
    with ready.as_user(ready.a.doctor) as doctor:
        again = service().report(actor=doctor, report_id=report.header.sysid)
    assert again.header.template_name == "Hemograma" and again.template_version == 1
    assert dict((name, text) for name, _label, text in again.sections)["technique"] == "Automação hematológica."


# ----------------------------------------------------------------------------------- #359: draft and issue


def test_a_report_from_an_issued_order_is_sealed_and_published_without_health_data(ready, chart):
    template = clinic_template(ready)
    order = issued_order(ready, chart, codes=(HEMOGRAMA, CREATININA))
    report = draft(ready, chart, template.ref, order_id=order.header.sysid)
    assert report.header.code.startswith("L") and len(report.header.code) == 9
    assert report.header.status == "draft" and report.writable
    with ready.as_user(ready.a.doctor):
        assert ExamReport.objects.get(pk=report.header.sysid).exam_code == HEMOGRAMA
    assert "Hemograma" in report.header.exam_name and "Creatinina" not in report.header.exam_name
    assert draft(ready, chart, template.ref, order_id=order.header.sysid).header.sysid == report.header.sysid
    with ready.as_user(ready.a.admin) as colleague:
        with pytest.raises(NotFound):
            service().report(actor=colleague, report_id=report.header.sysid)
    with pytest.raises(Conflict):
        issue(ready, report)  # The conclusion is required.
    filled = fill(ready, report)
    with ready.as_user(ready.a.doctor) as doctor, capture_events() as events:
        issued = service().issue_report(
            actor=doctor, report_id=filled.header.sysid, expected_revision=filled.header.revision
        )
    assert issued.header.status == "issued" and issued.header.seal_digest and not issued.writable
    assert issued.header.author_name == "Dra. Ana" and "123456" in issued.author_council
    (event,) = [item for item in events if item.event_type == "med_records.report_issued"]
    assert set(dict(event.data)) == PAYLOAD and dict(event.data)["replaces"] == ""
    assert CONCLUSION not in repr(event.data) and "Hemograma" not in repr(event.data)
    with pytest.raises(Conflict):
        fill(ready, issued)
    with ready.as_user(ready.a.admin) as colleague:
        assert service().report(actor=colleague, report_id=issued.header.sysid).header.code == issued.header.code
    with ready.as_user(ready.a.doctor):
        for sql in (
            "UPDATE med_records_examreport SET exam_name = 'x', revision = revision + 1 WHERE sysid = %s",
            "UPDATE med_records_examreport SET status = 'draft', revision = revision + 1 WHERE sysid = %s",
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(sql, [issued.header.sysid])
        assert ExamReport.objects.get(pk=issued.header.sysid).status == "issued"


def test_a_draft_refuses_an_order_of_another_chart_or_one_the_template_does_not_report(ready, chart):
    template = clinic_template(ready)
    other = open_chart(ready, new_patient(ready, full_name="Outra Pessoa"))
    order = issued_order(ready, other)
    with pytest.raises(InvalidInput):
        draft(ready, chart, template.ref, order_id=order.header.sysid)
    creatinina = issued_order(ready, chart, codes=(CREATININA,), key="creatinina")
    with pytest.raises(InvalidInput):
        draft(ready, chart, template.ref, order_id=creatinina.header.sysid, key="creatinina")
    with pytest.raises(InvalidInput):
        draft(ready, chart, "med_records.unknown", key="unknown")


def test_the_reception_and_the_other_organization_reach_no_report(ready, chart):
    report = issued_report(ready, chart)
    with ready.as_user(ready.a.reception) as reception:
        with pytest.raises(NotFound):
            service().report(actor=reception, report_id=report.header.sysid)
    with ready.as_user(ready.b.doctor, ready.org_b) as other:
        with pytest.raises(NotFound):
            service().report(actor=other, report_id=report.header.sysid)
    with ready.as_user(ready.a.doctor) as doctor:
        service().report(actor=doctor, report_id=report.header.sysid)
        service().report(actor=doctor, report_id=report.header.sysid, printing=True)
        actions = set(AccessLog.objects.filter(target_id=report.header.sysid).values_list("action", flat=True))
    assert {"view_report", "print_report"} <= actions


def test_an_app_template_carries_typed_values(ready, chart):
    template = ReportTemplate(
        "med_records.eco_teste",
        "Ecocardiograma",
        (ReportSection("findings", "Achados"), ReportSection("conclusion", "Conclusão", required=True)),
        fields=(SectionField("fe", "Fração de ejeção (%)", "decimal"),),
    )
    with isolated_registries():
        register_report_template(template)
        report = draft(ready, chart, template.code)
        assert [field.name for field in report.fields] == ["fe"]
        sections = {"findings": "Função sistólica preservada.", "conclusion": "Normal."}
        with pytest.raises(InvalidInput):
            fill(ready, report, sections=sections, values={"fe": "muito"})
        filled = fill(ready, report, sections=sections, values={"fe": Decimal("62.5")})
        assert dict((name, value) for name, _label, value in filled.data)["fe"] == "62,5"


def test_whom_only_reads_the_archive_reads_the_report_but_writes_none(ready, chart):
    from skeleton.service_api.access import AccessService

    archive = archive_of(ready)
    with ready.as_user(ready.a.admin) as admin:
        AccessService().grant_record_access(
            actor=admin,
            table_key="med_records.archive",
            record_id=archive,
            action="read",
            membership_user_id=ready.a.reception.pk,
        )
    report = issued_report(ready, chart)
    open_draft = draft(ready, chart, key="open")
    with ready.as_user(ready.a.reception) as reader:
        assert service().report(actor=reader, report_id=report.header.sysid).header.status == "issued"
        assert not service().report(actor=reader, report_id=report.header.sysid).can_rectify
        with pytest.raises((Forbidden, NotFound)):
            service().draft_report(
                actor=reader, chart_id=chart.sysid, template_ref=BASIC_TEMPLATE.code, idempotency_key="reader"
            )
        with pytest.raises((Forbidden, NotFound)):  # It reads the archive but writes nothing in it.
            service().issue_report(
                actor=reader, report_id=open_draft.header.sysid, expected_revision=open_draft.header.revision
            )
        with pytest.raises((Forbidden, NotFound)):
            service().rectify_report(
                actor=reader, report_id=report.header.sysid, reason="Leitura", idempotency_key="reader-r"
            )


def test_another_professional_who_does_not_administer_the_archive_does_not_rectify(ready, chart):
    other = ready.shared_person("report-colleague", ("professionals",))
    report = issued_report(ready, chart)
    with ready.as_user(other, ready.org_a) as colleague:
        assert service().report(actor=colleague, report_id=report.header.sysid).header.code == report.header.code
        with pytest.raises(Forbidden):
            service().rectify_report(
                actor=colleague, report_id=report.header.sysid, reason="Outro autor", idempotency_key="other"
            )
    with ready.as_user(ready.a.admin) as admin:  # Who administers the archive rectifies.
        correction = service().rectify_report(
            actor=admin, report_id=report.header.sysid, reason="Correção do arquivo", idempotency_key="admin"
        )
    assert correction.replaces_code == report.header.code


# ----------------------------------------------------------------------------------- #360: the queue


def test_the_queue_shows_an_order_until_its_report_is_issued(ready, chart):
    template = clinic_template(ready)
    order = issued_order(ready, chart)
    issued_order(ready, chart, codes=(CREATININA,), key="creatinina")  # No template reports it.
    with ready.as_user(ready.a.doctor) as doctor:
        (pending,) = service().pending_reports(actor=doctor)
        assert service().pending_report_count(actor=doctor) == 1
    assert pending.kind == "order" and pending.sysid == order.header.sysid and pending.chart_id == chart.sysid
    report = draft(ready, chart, template.ref, order_id=order.header.sysid)
    with ready.as_user(ready.a.doctor) as doctor:
        (pending,) = service().pending_reports(actor=doctor)
        assert pending.kind == "draft" and pending.sysid == report.header.sysid
        assert service().pending_reports(actor=doctor, exam_code=CREATININA) == ()
    issue(ready, fill(ready, report))
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().pending_reports(actor=doctor) == ()
        assert service().pending_report_count(actor=doctor) == 0
    with ready.as_user(ready.a.reception) as reception:
        assert service().pending_reports(actor=reception) == ()
    with ready.as_user(ready.b.doctor, ready.org_b) as other:
        assert service().pending_reports(actor=other) == ()


def test_a_discarded_draft_puts_its_order_back_in_the_queue(ready, chart):
    template = clinic_template(ready)
    order = issued_order(ready, chart)
    report = draft(ready, chart, template.ref, order_id=order.header.sysid)
    with ready.as_user(ready.a.doctor) as doctor:
        service().discard_report(actor=doctor, report_id=report.header.sysid, expected_revision=report.header.revision)
        (pending,) = service().pending_reports(actor=doctor)
        assert service().reports(actor=doctor, chart_id=chart.sysid) == ()
    assert pending.kind == "order"


# ----------------------------------------------------------------------------------- #361: rectification


def test_a_rectification_replaces_the_report_and_keeps_the_original_sealed(ready, chart):
    original = issued_report(ready, chart)
    digest = original.header.seal_digest
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(InvalidInput):
            service().rectify_report(actor=doctor, report_id=original.header.sysid, reason=" ", idempotency_key="r0")
        correction = service().rectify_report(
            actor=doctor, report_id=original.header.sysid, reason="Valor de plaquetas trocado", idempotency_key="r1"
        )
        with pytest.raises(Conflict):
            service().rectify_report(
                actor=doctor, report_id=original.header.sysid, reason="De novo", idempotency_key="r2"
            )
        with pytest.raises(Conflict):
            service().rectify_report(
                actor=doctor, report_id=correction.header.sysid, reason="Rascunho", idempotency_key="r3"
            )
    assert correction.header.status == "draft" and correction.replaces_code == original.header.code
    assert correction.reason == "Valor de plaquetas trocado" and correction.header.code != original.header.code
    with capture_events() as events:
        reissued = issue(ready, fill(ready, correction, conclusion="Plaquetopenia leve."))
    (event,) = [item for item in events if item.event_type == "med_records.report_issued"]
    assert dict(event.data)["replaces"] == str(original.header.sysid)
    with ready.as_user(ready.a.doctor) as doctor:
        old = service().report(actor=doctor, report_id=original.header.sysid)
        with pytest.raises(Conflict):
            service().rectify_report(
                actor=doctor, report_id=original.header.sysid, reason="Outra", idempotency_key="r4"
            )
        headers = service().reports(actor=doctor, chart_id=chart.sysid)
    assert old.header.status == "replaced" and old.header.replaced_by_code == reissued.header.code
    assert old.header.seal_digest == digest
    assert [item.code for item in headers] == [reissued.header.code, original.header.code]


# ----------------------------------------------------------------------------------- #359: the PDF


def test_the_pdf_body_escapes_the_report_text():
    from types import SimpleNamespace

    info = SimpleNamespace(
        header=SimpleNamespace(
            exam_name="Exame {x}",
            template_name="Modelo",
            code="L00000001",
            issued_at=None,
            author_name="Dra. Ana",
            seal_digest="abc",
        ),
        sections=(("conclusion", "Conclusão", "**negrito** {nome} # título"),),
        data=(),
        reason="",
        replaces_code="",
        author_council="CRM 1/SP",
    )
    body = pdf_markdown(info, "Maria {Laudo}")
    # The sections keep their Markdown; the braces of every text are literal for the core's placeholders.
    assert "{{nome}}" in body and "{{Laudo}}" in body and "{{x}}" in body and "**negrito**" in body


def test_the_pdf_of_an_issued_report_is_queued_rendered_and_downloaded(ready, chart):
    from skeleton.testing.jobs import run_pending_jobs

    report = issued_report(ready, chart)
    other = issued_report(ready, chart, key="other")
    open_draft = draft(ready, chart, key="open")
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(Conflict):
            service().issue_report_pdf(actor=doctor, report_id=open_draft.header.sysid, idempotency_key="draft-pdf")
        queued = service().issue_report_pdf(actor=doctor, report_id=report.header.sysid, idempotency_key="pdf")
        again = service().issue_report_pdf(actor=doctor, report_id=report.header.sysid, idempotency_key="pdf")
        assert again.sysid == queued.sysid, "the same key gives the same document"
    run_pending_jobs()
    with ready.as_user(ready.a.doctor) as doctor:
        (listed,) = service().report_pdfs(actor=doctor, report_id=report.header.sysid)
        assert listed.sysid == queued.sysid
        # The core renders with WeasyPrint; without it (a machine or a runner without the engine) the job
        # fails the document with ``renderer_unavailable`` and there is nothing to download.
        assert listed.state in ("available", "failed")
        if listed.state == "available":
            assert listed.page_count >= 1
            url = service().report_pdf_url(actor=doctor, report_id=report.header.sysid, pdf_id=listed.sysid)
            assert url and str(chart.patient_id) not in url and "Maria" not in url
        else:
            with pytest.raises(NotFound):
                service().report_pdf_url(actor=doctor, report_id=report.header.sysid, pdf_id=listed.sysid)
        with pytest.raises(NotFound):  # A PDF of another report.
            service().report_pdf_url(actor=doctor, report_id=other.header.sysid, pdf_id=listed.sysid)
    with ready.as_user(ready.a.reception) as reception:
        with pytest.raises(NotFound):
            service().report_pdfs(actor=reception, report_id=report.header.sysid)
    with ready.as_user(ready.b.doctor, ready.org_b) as stranger:
        with pytest.raises(NotFound):
            service().issue_report_pdf(actor=stranger, report_id=report.header.sysid, idempotency_key="b")


# ----------------------------------------------------------------------------------- #362: the pages


def client_of(user):
    client = Client()
    client.force_login(user)
    return client


def test_the_pages_of_a_report_and_the_exams_tab(ready, chart):
    template = clinic_template(ready)
    order = issued_order(ready, chart)
    organization = ready.org_a.pk
    doctor = client_of(ready.a.doctor)
    new = reverse("med_records:report_new", args=(organization, chart.sysid))
    assert doctor.get(f"{new}?order={order.header.sysid}").status_code == 200
    response = doctor.post(
        new, {"template": template.ref, "order": str(order.header.sysid), "idempotency_key": str(uuid4())}
    )
    assert response.status_code == 302
    (header,) = [item for item in service_reports(ready, chart)]
    edit = reverse("med_records:report_edit", args=(organization, header.sysid))
    html = doctor.get(edit).content.decode()
    assert "Frases prontas" in html and "Plaquetopenia leve." in html
    response = doctor.post(
        edit,
        {
            "revision": header.revision,
            "action": "issue",
            "exam_name": "Hemograma completo",
            "s_technique": "Automação.",
            "s_findings": "Normal.",
            "s_conclusion": CONCLUSION,
        },
    )
    assert response.status_code == 302 and response["Location"].endswith("/issue/")
    review = doctor.get(response["Location"])
    assert review.status_code == 200 and CONCLUSION in review.content.decode()
    (header,) = service_reports(ready, chart)
    assert doctor.post(response["Location"], {"revision": header.revision}).status_code == 302
    (header,) = service_reports(ready, chart)
    assert header.status == "issued"
    page = reverse("med_records:report", args=(organization, header.sysid))
    html = doctor.get(page).content.decode()
    assert CONCLUSION in html and header.code in html and "Retificar" in html
    printed = doctor.get(reverse("med_records:report_print", args=(organization, header.sysid))).content.decode()
    assert "Maria Laudo" in printed and header.seal_digest in printed
    address = reverse("med_records:patient_labs", args=(organization, chart.patient_id))
    labs = doctor.get(address, {"view": "reports"}).content.decode()
    assert "Laudos" in labs and header.code in labs and CONCLUSION not in labs
    assert doctor.get(reverse("med_records:reports_pending", args=(organization,))).status_code == 200
    reception = client_of(ready.a.reception)
    assert reception.get(page).status_code == 404
    other = client_of(ready.b.doctor)
    assert other.get(reverse("med_records:report", args=(ready.org_b.pk, header.sysid))).status_code == 404


def test_the_patient_timeline_says_only_that_a_report_was_issued(ready, chart):
    from applications.med_records.integration import timeline_provider

    issued_report(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        entries = timeline_provider(actor=doctor, patient_id=chart.patient_id, limit=10, before=None)
    (entry,) = [item for item in entries if item.kind == "report"]
    assert entry.title == "Laudo emitido"


def test_the_settings_pages_of_the_templates(ready):
    organization = ready.org_a.pk
    admin = client_of(ready.a.admin)
    listing = reverse("med_records:settings_report_templates", args=(organization,))
    assert admin.get(listing).status_code == 200
    new = reverse("med_records:settings_report_template_new", args=(organization,))
    archive = archive_of(ready)
    assert admin.get(f"{new}?archive={archive}").status_code == 200
    response = admin.post(
        new,
        {
            "archive": str(archive),
            "idempotency_key": str(uuid4()),
            "name": "Hemograma",
            "exam_codes": HEMOGRAMA,
            "technique": "",
            "findings": "",
            "conclusion": "",
            "phrases": "Sem alterações.",
        },
    )
    assert response.status_code == 302
    assert "Hemograma" in admin.get(listing).content.decode()


def service_reports(clinic, chart):
    with clinic.as_user(clinic.a.doctor) as doctor:
        return service().reports(actor=doctor, chart_id=chart.sysid)


def test_an_image_goes_in_and_out_of_the_report_from_its_row(ready, chart):
    """#464: "Incluir" and "Retirar" on the row, each saving what was typed."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    info = draft(ready, chart)
    doctor = client_of(ready.a.doctor)
    attach = reverse("med_records:chart_attach", args=(ready.org_a.pk, chart.sysid))
    sent = {"file": SimpleUploadedFile("exame.png", PNG, "image/png"), "idempotency_key": "image"}
    assert doctor.post(attach, sent).status_code == 302
    edit = reverse("med_records:report_edit", args=(ready.org_a.pk, info.header.sysid))
    html = doctor.get(edit).content.decode()
    image = re.search(r'value="image_add:([0-9a-f-]{36})"', html).group(1)
    typed = {"exam_name": "Hemograma completo", "s_findings": "Digitado.", "action": f"image_add:{image}"}
    done = doctor.post(edit, {**typed, "revision": info.header.revision}, follow=True)
    html = done.content.decode()
    assert "Imagens do laudo atualizadas." in html and "Digitado." in html and f"image_remove:{image}" in html
    with ready.as_user(ready.a.doctor) as actor:
        current = RecordsService().report(actor=actor, report_id=info.header.sysid)
    assert [str(item.sysid) for item in current.attachments] == [image]
    stale = doctor.post(edit, {**typed, "attachments": image, "revision": info.header.revision})
    assert stale.status_code in (400, 409), "another tab does not take the image out silently"
    out = {**typed, "action": f"image_remove:{image}", "attachments": image, "revision": current.header.revision}
    assert f"image_add:{image}" in doctor.post(edit, out, follow=True).content.decode()
