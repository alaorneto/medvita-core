"""The slots of the patient page (#175), filled by an app that changes none of the four.

The example app puts a highlight in the patient header and a notice below it; here it also adds,
for one test at a time, a panel of the "Resumo" tab, a tab and contributions that fail.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_patients.service_api import PatientService
from skeleton.system.slots import Highlight, Notice, SlotContribution, contribute
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.slots import isolated_slots
from tests.journey import new_patient, set_up

from ..service_api import ExampleService

NAME = "Paciente dos Encaixes"
HIGHLIGHT = '<dt class="stat-label">Notas de exemplo</dt>'
NOTICE = "Nota de exemplo marcada para guardar"
HEADER = re.compile(r'<div class="page-header">.*?<nav class="link-tabs"', re.S)
ICON = re.compile(r"<svg\b[^>]*>.*?</svg>", re.S)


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
        ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Guardar", keep=True)
    return clinic, patient


def page(user, address):
    client = Client()
    client.force_login(user)
    return client.get(address)


def header(response):
    assert response.status_code == 200
    return HEADER.search(response.content.decode()).group(0)


def tab_pages(clinic, patient):
    org, sysid = clinic.org_a.pk, patient.sysid
    names = ("detail", "registration", "guardians", "coverages", "consents", "timeline")
    pages = {name: (clinic.a.reception, reverse(f"med_patients:{name}", args=(org, sysid))) for name in names}
    pages["privacy"] = (clinic.a.admin, reverse("med_patients:privacy", args=(org, sysid)))
    pages["scheduling"] = (clinic.a.reception, reverse("med_scheduling:patient_section", args=(org, sysid)))
    pages["records"] = (clinic.a.doctor, reverse("med_records:patient_section", args=(org, sysid)))
    pages["finance"] = (clinic.a.reception, reverse("med_finance:patient_section", args=(org, sysid)))
    return pages


def test_the_highlight_and_the_notice_show_on_every_tab_of_the_patient(ready, subtests):
    clinic, patient = ready
    link = reverse("med_example:notes", args=(clinic.org_a.pk, patient.sysid))
    for name, (user, address) in tab_pages(clinic, patient).items():
        with subtests.test(page=name):
            response = page(user, address)
            top = header(response)
            assert HIGHLIGHT in top and f'<a href="{link}">1</a>' in top
            # Read as a label/value pair, the tone in text for screen readers, never colour alone.
            assert '<section class="patient-highlights" aria-label="Destaques do paciente">' in top
            assert '<span class="sr-only">Informação:</span>' in top
            assert NOTICE in top and '<span class="sr-only">Atenção:</span>' in top
            # The highlight inside the header, the notice right after it, before the tabs.
            assert top.index(HIGHLIGHT) < top.index('</div>\n<div class="mb-6 space-y-3">') < top.index(NOTICE)
            html = response.content.decode()
            title = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
            assert patient.code in title and NAME not in title


def test_only_who_reads_the_notes_sees_them_and_a_disabled_app_takes_them_away(ready, subtests):
    clinic, patient = ready
    summary = reverse("med_patients:detail", args=(clinic.org_a.pk, patient.sysid))
    with subtests.test("finance reads the patient, not the board"):
        top = header(page(clinic.a.finance, summary))
        assert HIGHLIGHT not in top and NOTICE not in top and "patient-highlights" not in top
    with subtests.test("no note to keep: no notice"):
        other = new_patient(clinic, clinic.a, full_name="Sem Nota")
        top = header(page(clinic.a.reception, reverse("med_patients:detail", args=(clinic.org_a.pk, other.sysid))))
        assert '<a href="' in top and HIGHLIGHT in top and NOTICE not in top
    with subtests.test("example app disabled"), clinic.app_disabled("med_example"):
        for name, (user, address) in tab_pages(clinic, patient).items():
            top = header(page(user, address))
            assert HIGHLIGHT not in top and NOTICE not in top and "patient-highlights" not in top, name
    with subtests.test("enabled again"):
        assert HIGHLIGHT in header(page(clinic.a.reception, summary))


def test_organization_b_sees_nothing_of_a(ready, subtests):
    clinic, patient = ready
    with subtests.test("A's patient from B"):
        assert (
            page(clinic.b.reception, reverse("med_patients:detail", args=(clinic.org_b.pk, patient.sysid))).status_code
            == 404
        )
    with subtests.test("B's own patient, the app active in B without a board"):
        other = new_patient(clinic, clinic.b, full_name="Paciente de B")
        top = header(page(clinic.b.reception, reverse("med_patients:detail", args=(clinic.org_b.pk, other.sysid))))
        assert HIGHLIGHT not in top and NOTICE not in top


def _panel(*, request, actor, patient_id):
    return {"note_count": len(ExampleService().notes(actor=actor, patient_id=patient_id)), "patient_id": patient_id}


def _reads_notes(*, actor, patient_id):
    return bool(ExampleService().notes(actor=actor, patient_id=patient_id))


def test_a_panel_and_a_tab_of_the_slots_take_their_place_by_order(ready, subtests):
    clinic, patient = ready
    org = clinic.org_a.pk
    summary = reverse("med_patients:detail", args=(org, patient.sysid))
    with isolated_slots():
        contribute(
            SlotContribution(
                slot="med_patients.summary",
                name="med_example.slot_notes_panel",
                owner_app="med_example",
                label="Notas no encaixe",
                order=35,
                context=_panel,
                template="med_example/summary_panel.html",
            )
        )
        contribute(
            SlotContribution(
                slot="med_patients.tabs",
                name="med_example.slot_notes_tab",
                owner_app="med_example",
                label="Notas no encaixe",
                order=45,
                visible=_reads_notes,
                url_name="med_example:notes",
            )
        )
        with subtests.test("reception: the panel between Financeiro and Convênio, the tab before Cadastro"):
            html = page(clinic.a.reception, summary).content.decode()
            assert re.findall(r'data-panel="([a-z_.]+)"', html) == [
                "med_scheduling.appointments",
                "med_patients.contact",
                "med_scheduling.history",
                "med_finance.balance",
                "med_example.slot_notes",
                "med_patients.coverage",
                "med_example.notes",
            ]
            assert '<p class="example-panel">Notas: 1</p>' in html
            nav = re.search(r'<nav class="link-tabs" aria-label="Seções do paciente">(.*?)</nav>', html, re.S).group(1)
            labels = re.findall(r">([^<>]+)</a>", ICON.sub("", nav))
            assert labels[labels.index("Financeiro") + 1 : labels.index("Cadastro") + 1] == [
                "Notas no encaixe",
                "Cadastro",
            ]
            assert reverse("med_example:notes", args=(org, patient.sysid)) in nav
        with subtests.test("the service lists them with the page codes"), clinic.as_user(clinic.a.reception) as actor:
            tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=patient.sysid)]
            panels = [row.code for row in PatientService().summary_panels(actor=actor, patient_id=patient.sysid)]
            assert tabs.index("med_example.slot_notes") == tabs.index("registration") - 1
            assert "med_example.slot_notes" in panels
        with subtests.test("finance does not read the notes: neither shows"):
            html = page(clinic.a.finance, summary).content.decode()
            assert "Notas no encaixe" not in html and "med_example.slot_notes" not in html
        with subtests.test("app disabled"), clinic.app_disabled("med_example"):
            html = page(clinic.a.reception, summary).content.decode()
            assert "Notas no encaixe" not in html and "med_example" not in html


def _explode(**kwargs):
    raise RuntimeError("Nome Que Não Vai Ao Log")


def test_a_contribution_that_fails_is_hidden_and_the_page_stands(ready, subtests, caplog):
    clinic, patient = ready
    summary = reverse("med_patients:detail", args=(clinic.org_a.pk, patient.sysid))
    failing = (
        SlotContribution(
            slot="med_patients.header_highlights",
            name="med_example.broken_highlight",
            owner_app="med_example",
            label="Quebrado",
            context=_explode,
        ),
        SlotContribution(
            slot="med_patients.header_highlights",
            name="med_example.wrong_highlight",
            owner_app="med_example",
            label="Errado",
            context=lambda **kwargs: Notice(tone="info", title="Destaque errado"),
        ),
        SlotContribution(
            slot="med_patients.notices",
            name="med_example.blind_notice",
            owner_app="med_example",
            label="Cego",
            context=lambda **kwargs: Notice(tone="danger", title="Aviso cego"),
            visible=_explode,
        ),
        SlotContribution(
            slot="med_patients.summary",
            name="med_example.broken_panel",
            owner_app="med_example",
            label="Painel quebrado",
            context=_explode,
            template="med_example/summary_panel.html",
        ),
        SlotContribution(
            slot="med_patients.summary",
            name="med_example.missing_panel",
            owner_app="med_example",
            label="Painel sem template",
            context=lambda **kwargs: {"x": 1},
            template="med_example/does_not_exist.html",
        ),
        SlotContribution(
            slot="med_patients.tabs",
            name="med_example.blind_tab",
            owner_app="med_example",
            label="Aba cega",
            visible=_explode,
            url_name="med_example:notes",
        ),
    )
    with isolated_slots():
        for contribution in failing:
            contribute(contribution)
        with subtests.test("the page answers and shows only what works"):
            response = page(clinic.a.reception, summary)
            html = response.content.decode()
            assert response.status_code == 200
            for text in (
                "Quebrado",
                "Destaque errado",
                "Aviso cego",
                "Painel quebrado",
                "Painel sem template",
                "Aba cega",
            ):
                assert text not in html
            assert HIGHLIGHT in html and NOTICE in html and 'data-panel="med_patients.coverage"' in html
            assert "Este conteúdo não está disponível agora." not in html
        with subtests.test("another tab of the patient"):
            response = page(
                clinic.a.reception, reverse("med_scheduling:patient_section", args=(clinic.org_a.pk, patient.sysid))
            )
            assert response.status_code == 200 and "Aba cega" not in response.content.decode()
    # Logged by contribution name and error class; the traceback object stays in the process (the
    # core's formatter writes only the class and the sanitized stack), never in the fields.
    fields = [
        {key: value for key, value in record.__dict__.items() if key not in ("exc_info", "exc_text")}
        for record in caplog.records
    ]
    logged = " ".join(f"{record.getMessage()} {values}" for record, values in zip(caplog.records, fields, strict=True))
    assert "med_example.broken_highlight" in logged and "med_example.blind_tab" in logged
    assert NAME not in logged and "Nome Que" not in logged


def test_the_links_of_the_slots_carry_only_the_organization_and_the_sysid(ready):
    clinic, patient = ready
    with isolated_slots():
        contribute(
            SlotContribution(
                slot="med_patients.notices",
                name="med_example.linked_notice",
                owner_app="med_example",
                label="Aviso com link",
                context=lambda **kwargs: Notice(
                    tone="info", title="Ver as notas", href_name="med_example:notes", href_args=("patient_id",)
                ),
            )
        )
        contribute(
            SlotContribution(
                slot="med_patients.header_highlights",
                name="med_example.plain_highlight",
                owner_app="med_example",
                label="Sem link",
                context=lambda **kwargs: Highlight(label="Sem link", value="ok"),
            )
        )
        top = header(page(clinic.a.reception, reverse("med_patients:detail", args=(clinic.org_a.pk, patient.sysid))))
    expected = reverse("med_example:notes", args=(clinic.org_a.pk, patient.sysid))
    slots_html = top[top.index("patient-highlights") :]
    links = [href for href in re.findall(r'href="([^"]+)"', slots_html) if "med_example" in href]
    assert links and set(links) == {expected}
    assert patient.code not in "".join(links) and "Paciente" not in "".join(links)
    assert '<dt class="stat-label">Sem link</dt>' in top
