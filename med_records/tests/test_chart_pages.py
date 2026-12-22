"""The patient's chart without form cards (#240): each action of the header opens a page of one form."""

import pytest
from django.test import Client
from django.urls import reverse

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

NAME = "Paciente Das Paginas"


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready, full_name=NAME))


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args):
    return reverse(f"med_records:{name}", args=(ready.org_a.pk, *args))


NEW_PAGES = ("encounter_new", "document_new", "lab_order_new", "lab_results_new", "chart_attach")


def one_form(response):
    assert response.status_code == 200, response.status_code
    html = response.content.decode()
    assert html.count('enctype="multipart/form-data"') + html.count('name="idempotency_key"') >= 1
    assert NAME not in html.split("<title>", 1)[1].split("</title>", 1)[0]
    assert "no-store" in response["Cache-Control"]
    return html


def test_the_chart_tab_has_the_actions_in_the_header_and_no_form(ready, chart):
    doctor = client_for(ready.a.doctor)
    html = doctor.get(url(ready, "patient_section", chart.patient_id)).content.decode()
    header = html.split('<nav class="toolbar" aria-label="Ações">', 1)[1].split("</nav>", 1)[0]
    for name in NEW_PAGES:
        assert f'href="{url(ready, name, chart.sysid)}"' in header, name
    for label in ("Novo atendimento", "Novo documento", "Pedir exames", "Lançar resultados", "Anexar arquivo"):
        assert label in header, label
    assert 'name="idempotency_key"' not in html and 'type="file"' not in html
    labs = doctor.get(url(ready, "patient_labs", chart.patient_id)).content.decode()
    assert f'href="{url(ready, "lab_order_new", chart.sysid)}"' in labs and 'name="idempotency_key"' not in labs


def test_a_new_encounter_has_its_own_page(ready, chart):
    doctor = client_for(ready.a.doctor)
    page = url(ready, "encounter_new", chart.sysid)
    html = one_form(doctor.get(page))
    assert url(ready, "patient_section", chart.patient_id) in html  # "Cancelar" and the eyebrow lead back.
    refused = doctor.post(page, {"idempotency_key": "e", "encounter-kind": "nope"})
    assert refused.status_code == 400 and 'aria-invalid="true"' in refused.content.decode()
    started = doctor.post(page, {"idempotency_key": "e", "encounter-kind": "consultation", "encounter-template": ""})
    assert started.status_code == 302 and "/edit/" in started["Location"]


def test_a_new_document_has_its_own_page(ready, chart):
    doctor = client_for(ready.a.doctor)
    page = url(ready, "document_new", chart.sysid)
    one_form(doctor.get(page))
    refused = doctor.post(page, {"idempotency_key": "d", "document-kind": "nope"})
    assert refused.status_code == 400 and 'aria-invalid="true"' in refused.content.decode()
    drafted = doctor.post(page, {"idempotency_key": "d", "document-kind": "med_records.certificate"})
    assert drafted.status_code == 302 and "/edit/" in drafted["Location"]


def test_a_lab_order_and_an_attachment_have_their_own_pages(ready, chart):
    doctor = client_for(ready.a.doctor)
    order = url(ready, "lab_order_new", chart.sysid)
    assert "Começar o pedido" in one_form(doctor.get(order))
    created = doctor.post(order, {"idempotency_key": "o"})
    assert created.status_code == 302 and "/lab-orders/" in created["Location"]
    attach = url(ready, "chart_attach", chart.sysid)
    html = one_form(doctor.get(attach))
    assert 'type="file"' in html and html.count('enctype="multipart/form-data"') == 1


def test_allergies_and_medications_are_added_in_their_own_pages(ready, chart):
    doctor = client_for(ready.a.doctor)
    lists = doctor.get(url(ready, "lists", chart.sysid)).content.decode()
    allergy, medication = (url(ready, "list_add", chart.sysid, kind) for kind in ("allergy", "medication"))
    assert allergy in lists and medication in lists and 'name="idempotency_key"' not in lists
    one_form(doctor.get(medication))
    refused = doctor.post(medication, {"idempotency_key": "m", "medication-name": ""})
    assert refused.status_code == 400 and 'aria-invalid="true"' in refused.content.decode()
    saved = doctor.post(
        medication, {"idempotency_key": "m", "medication-name": "Losartana", "medication-dose": "50 mg"}
    )
    assert saved.status_code == 302 and saved["Location"] == url(ready, "lists", chart.sysid)
    with ready.as_user(ready.a.doctor) as actor:
        (stored,) = RecordsService().medications(actor=actor, chart_id=chart.sysid)
    assert stored.name == "Losartana"
    assert doctor.get(url(ready, "list_add", chart.sysid, "other")).status_code == 404


def test_the_reception_opens_none_of_the_new_pages(ready, chart):
    reception, outsider = client_for(ready.a.reception), client_for(ready.b.doctor)
    pages = [url(ready, name, chart.sysid) for name in NEW_PAGES]
    pages += [url(ready, "list_add", chart.sysid, kind) for kind in ("allergy", "medication")]
    for address in pages:
        assert reception.get(address).status_code == 404, address
        assert reception.post(address, {"idempotency_key": "x"}).status_code == 404, address
        assert outsider.get(address).status_code in (403, 404), address
    with ready.as_user(ready.a.doctor) as actor:
        assert RecordsService().medications(actor=actor, chart_id=chart.sysid) == ()
