"""The slots of the records screens (#176), filled by an app that changes none of the four.

The example app puts a highlight in the clinical strip and an action in the draft editor; here it
also adds, for one test at a time, a panel of the chart tab, panels of the signed encounter and of
the issued document, and contributions that fail.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_records.service_api import RecordsService
from skeleton.system.slots import Highlight, SlotContribution, contribute
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.slots import isolated_slots
from tests.journey import new_patient, set_up

from ..service_api import ExampleService

NAME = "Paciente dos Encaixes do Prontuário"
HIGHLIGHT = '<dt class="stat-label">Notas clínicas de exemplo</dt>'
ACTION = "Avaliação de exemplo desta consulta"
STRIP = re.compile(r'<section class="clinical-strip[^"]*"[^>]*data-clinical-strip>.*?\n</section>', re.S)


@pytest.fixture
def ready(clinic):
    set_up(clinic, clinic.a)
    set_up(clinic, clinic.b)
    open_app("med_example")
    for organization in (clinic.org_a, clinic.org_b):
        activate_app("med_example", organization.pk)
    with clinic.as_user(clinic.a.admin) as admin:
        ExampleService().setup(
            actor=admin,
            writer_group_ids=(clinic.a.groups["reception"], clinic.a.groups["professionals"]),
            idempotency_key="board",
        )
    patient = new_patient(clinic, clinic.a, full_name=NAME)
    with clinic.as_user(clinic.a.reception) as actor:
        ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Primeira nota")
    records = RecordsService()
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = records.open_chart(actor=doctor, patient_id=patient.sysid)
        records.add_allergy(
            actor=doctor, chart_id=chart.sysid, substance="Penicilina", severity="severe", idempotency_key="allergy"
        )
        draft = records.start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="draft")
        signed = records.start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="signed")
        signed = records.save_section(
            actor=doctor,
            encounter_id=signed.header.sysid,
            section_type="med_records.free_text",
            text="Consulta de rotina.",
            expected_revision=signed.header.revision,
        )
        signed = records.sign_encounter(
            actor=doctor, encounter_id=signed.header.sysid, expected_revision=signed.header.revision
        )
        document = records.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="document"
        )
        issued = records.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="issued"
        )
        issued = records.issue_document(
            actor=doctor, document_id=issued.header.sysid, expected_revision=issued.header.revision
        )
    org = clinic.org_a.pk
    urls = {
        "encounter_edit": reverse("med_records:encounter_edit", args=(org, draft.header.sysid)),
        "encounter": reverse("med_records:encounter", args=(org, signed.header.sysid)),
        "encounter_draft": reverse("med_records:encounter", args=(org, draft.header.sysid)),
        "document_edit": reverse("med_records:document_edit", args=(org, document.header.sysid)),
        "lists": reverse("med_records:lists", args=(org, chart.sysid)),
        "chart": reverse("med_records:patient_section", args=(org, patient.sysid)),
        "document": reverse("med_records:document", args=(org, issued.header.sysid)),
        "document_draft": reverse("med_records:document", args=(org, document.header.sysid)),
        "encounter_print": reverse("med_records:encounter_print", args=(org, signed.header.sysid)),
        "document_print": reverse("med_records:document_print", args=(org, issued.header.sysid)),
    }
    return clinic, patient, chart, draft, signed, issued, urls


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def html_of(response):
    assert response.status_code == 200, response.status_code
    return response.content.decode()


STRIP_PAGES = ("encounter_edit", "encounter", "encounter_draft", "document_edit", "lists")


def test_the_highlight_is_in_the_strip_of_the_four_screens_after_the_allergies(ready, subtests):
    clinic, _patient, _chart, _draft, _signed, _issued, urls = ready
    doctor = client_for(clinic.a.doctor)
    for name in STRIP_PAGES:
        with subtests.test(page=name):
            response = doctor.get(urls[name])
            html = html_of(response)
            assert "no-store" in response["Cache-Control"]
            (strip,) = STRIP.findall(html)  # One region: the highlights inside it, not a second one.
            assert HIGHLIGHT in strip and '<dd class="stat-value">' in strip
            assert strip.index("Penicilina") < strip.index("GRAVE") < strip.index(HIGHLIGHT)
            assert '<div class="clinical-strip-highlights" role="group" aria-label="Destaques clínicos">' in strip
            assert '<span class="sr-only">Informação:</span>' in strip
            assert NAME not in re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    for name in ("encounter_print", "document_print"):
        with subtests.test(page=name):
            html = html_of(doctor.get(urls[name]))
            assert HIGHLIGHT not in html and "clinical-strip" not in html


def test_the_draft_action_is_only_for_its_author(ready, subtests):
    clinic, patient, chart, draft, _signed, _issued, urls = ready
    expected = reverse("med_example:draft_look", args=(clinic.org_a.pk, patient.sysid, chart.sysid, draft.header.sysid))
    with subtests.test("the author, in the editor: a link in the header's toolbar, only with sysid"):
        html = html_of(client_for(clinic.a.doctor).get(urls["encounter_edit"]))
        top = html[html.index('<div class="page-header">') : html.index("data-clinical-strip")]
        assert f'<a class="btn btn-secondary" href="{expected}">{ACTION}</a>' in top
        assert '<div class="toolbar">' in top
    with subtests.test("another reader of the archive is taken to the draft's page, without the action"):
        admin = client_for(clinic.a.admin)
        response = admin.get(urls["encounter_edit"])
        assert response.status_code == 302 and response["Location"] == urls["encounter_draft"]
        html = html_of(admin.get(urls["encounter_draft"]))
        assert ACTION not in html and HIGHLIGHT in html
    with subtests.test("the author on the draft's reading page and on a signed encounter: no action"):
        doctor = client_for(clinic.a.doctor)
        for name in ("encounter_draft", "encounter", "document_edit", "lists", "chart"):
            assert ACTION not in html_of(doctor.get(urls[name])), name


def test_the_reception_and_organization_b_reach_none_of_the_screens(ready, subtests):
    clinic, _patient, _chart, _draft, _signed, _issued, urls = ready
    reception = client_for(clinic.a.reception)
    outsider = client_for(clinic.b.doctor)
    for name, address in urls.items():
        with subtests.test(role="reception", page=name):
            assert reception.get(address).status_code == 404
        with subtests.test(role="doctor of B", page=name):
            foreign = address.replace(str(clinic.org_a.pk), str(clinic.org_b.pk))
            assert outsider.get(foreign).status_code == 404
    with subtests.test("B's own chart, the app active in B without a board: nothing of the example app"):
        other = new_patient(clinic, clinic.b, full_name="Paciente de B")
        with clinic.as_user(clinic.b.doctor, clinic.org_b) as doctor:
            chart = RecordsService().open_chart(actor=doctor, patient_id=other.sysid)
            draft = RecordsService().start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="b")
        html = html_of(outsider.get(reverse("med_records:encounter_edit", args=(clinic.org_b.pk, draft.header.sysid))))
        assert "Sem alergias registradas" in html and HIGHLIGHT not in html and ACTION not in html


def test_a_disabled_app_takes_its_contributions_away(ready, subtests):
    clinic, _patient, _chart, _draft, _signed, _issued, urls = ready
    doctor = client_for(clinic.a.doctor)
    with clinic.app_disabled("med_example"):
        for name in STRIP_PAGES:
            with subtests.test(page=name):
                html = html_of(doctor.get(urls[name]))
                assert HIGHLIGHT not in html and ACTION not in html and "clinical-strip-highlights" not in html
                assert "Penicilina" in html
    with subtests.test("enabled again"):
        html = html_of(doctor.get(urls["encounter_edit"]))
        assert HIGHLIGHT in html and ACTION in html


def _overview(*, request, actor, patient_id, chart_id):
    return {"note_count": len(ExampleService().notes(actor=actor, patient_id=patient_id))}


def _record_panel(*, request, actor, **target):
    """A panel of a signed record: the page hands the record's sysid to the template (the gate is the board's table)."""
    return {}


def _document_panel(*, request, actor, document_id):
    return {"note_count": 7}


def test_the_panels_take_their_place_by_order_with_the_registered_ones(ready, subtests):
    clinic, _patient, _chart, _draft, signed, _issued, urls = ready
    with isolated_slots():
        contribute(
            SlotContribution(
                slot="med_records.chart_overview",
                name="med_example.chart_overview",
                owner_app="med_example",
                label="Visão de exemplo",
                context=_overview,
                template="med_example/summary_panel.html",
            )
        )
        for slot, name, order, context, template in (
            ("med_records.encounter_panels", "med_example.early_encounter", 10, _record_panel, "encounter_panel"),
            ("med_records.encounter_panels", "med_example.late_encounter", 200, _record_panel, "encounter_panel"),
            ("med_records.document_panels", "med_example.early_document", 10, _document_panel, "summary_panel"),
        ):
            contribute(
                SlotContribution(
                    slot=slot,
                    name=name,
                    owner_app="med_example",
                    label=f"Painel {name}",
                    order=order,
                    context=context,
                    template=f"med_example/{template}.html",
                    table_key="med_example.exampleboard",
                )
            )
        doctor = client_for(clinic.a.doctor)
        with subtests.test("chart tab: the overview above the encounters"):
            html = html_of(doctor.get(urls["chart"]))
            assert "Visão de exemplo" in html and '<p class="example-panel">Notas: 1</p>' in html
            assert html.index("Visão de exemplo") < html.index('id="encounters-heading"')
        with subtests.test("signed encounter: the slot's panels around the registered one, by order"):
            html = html_of(doctor.get(urls["encounter"]))
            assert re.findall(r'data-panel="([a-z_.]+)"', html) == [
                "med_example.early_encounter",
                "med_example.signature",
                "med_example.late_encounter",
            ]
            assert html.count(f"Assinar o atendimento {signed.header.sysid}") == 3  # The sysid reaches each template.
        with subtests.test("issued document: the slot's panel before the registered link"):
            html = html_of(doctor.get(urls["document"]))
            assert re.findall(r'data-panel="([a-z_.]+)"', html) == [
                "med_example.early_document",
                "med_example.document",
            ]
            assert '<p class="example-panel">Notas: 7</p>' in html
        with subtests.test("a draft has no panel"):
            for name in ("encounter_draft", "document_draft"):
                html = html_of(doctor.get(urls[name]))
                assert "data-panel=" not in html and "Painel med_example" not in html, name
        with subtests.test("app disabled"), clinic.app_disabled("med_example"):
            for name in ("chart", "encounter", "document"):
                html = html_of(doctor.get(urls[name]))
                assert "Visão de exemplo" not in html and "med_example" not in html, name


def _explode(**kwargs):
    raise RuntimeError("Nome Que Não Vai Ao Log")


def test_a_contribution_that_fails_is_hidden_and_the_editor_stands(ready, subtests, caplog):
    clinic, _patient, _chart, draft, _signed, _issued, urls = ready
    failing = (
        SlotContribution(
            slot="med_records.clinical_highlights",
            name="med_example.broken_highlight",
            owner_app="med_example",
            label="Quebrado",
            context=_explode,
        ),
        SlotContribution(
            slot="med_records.clinical_highlights",
            name="med_example.plain_highlight",
            owner_app="med_example",
            label="Sem link",
            context=lambda **kwargs: Highlight(label="Destaque que funciona", value="ok"),
        ),
        SlotContribution(
            slot="med_records.encounter_draft_actions",
            name="med_example.broken_action",
            owner_app="med_example",
            label="Ação quebrada",
            context=_explode,
            url_name="med_example:draft_look",
        ),
        SlotContribution(
            slot="med_records.encounter_panels",
            name="med_example.broken_panel",
            owner_app="med_example",
            label="Painel quebrado",
            context=_explode,
            template="med_example/encounter_panel.html",
        ),
    )
    doctor = client_for(clinic.a.doctor)
    with isolated_slots():
        for contribution in failing:
            contribute(contribution)
        with subtests.test("the editor answers and shows only what works"):
            html = html_of(doctor.get(urls["encounter_edit"]))
            for text in ("Quebrado", "Ação quebrada"):
                assert text not in html
            assert "Destaque que funciona" in html and HIGHLIGHT in html and ACTION in html
        with subtests.test("the signed encounter keeps its registered panel"):
            html = html_of(doctor.get(urls["encounter"]))
            assert "Painel quebrado" not in html and 'data-panel="med_example.signature"' in html
        with subtests.test("the editor's form still saves without JavaScript, a plain POST"):
            response = doctor.post(
                urls["encounter_edit"],
                {
                    "revision": draft.header.revision,
                    "cards": "1",
                    "s0-type": "med_records.free_text",
                    "s0-position": "0",
                    "s0-text": "Anotado sem script.",
                    "action": "save",
                },
            )
            assert response.status_code in (200, 302), response.status_code
            with clinic.as_user(clinic.a.doctor) as actor:
                saved = RecordsService().encounter(actor=actor, encounter_id=draft.header.sysid)
            assert [section.section_type for section in saved.sections] == ["med_records.free_text"]
    fields = [
        {key: value for key, value in record.__dict__.items() if key not in ("exc_info", "exc_text")}
        for record in caplog.records
    ]
    logged = " ".join(f"{record.getMessage()} {values}" for record, values in zip(caplog.records, fields, strict=True))
    assert "med_example.broken_highlight" in logged and "med_example.broken_action" in logged
    assert NAME not in logged and "Nome Que" not in logged
