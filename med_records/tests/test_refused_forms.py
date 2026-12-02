"""A refused form of the records pages comes back with what was typed and the error on its field (#158)."""

import re

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import InvalidInput

from ..forms import SetupForm, apply_service_errors
from .helpers import new_patient, open_chart, prepare
from .test_access_log import signed

LINK = re.compile(r'<a href="#([^"]*)">')


def links_lead_somewhere(html):
    for summary in html.split("data-error-summary")[1:]:
        for target in LINK.findall(summary.split("</div>", 1)[0]):
            assert target and f'id="{target}"' in html, target


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready))


def doctor(ready):
    client = Client()
    client.force_login(ready.a.doctor)
    return client


def test_an_empty_addendum_stays_on_the_encounter(ready, chart):
    encounter = signed(ready, chart)
    response = doctor(ready).post(
        reverse("med_records:addendum", args=(ready.org_a.pk, encounter.header.sysid)),
        {"text": "", "idempotency_key": "a"},
    )
    assert response.status_code == 400
    html = response.content.decode()
    assert "Escreva o texto do adendo." in html and 'href="#id_text"' in html
    links_lead_somewhere(html)


def test_an_attachment_without_a_file_stays_on_the_chart(ready, chart):
    response = doctor(ready).post(reverse("med_records:chart_attach", args=(ready.org_a.pk, chart.sysid)), {})
    assert response.status_code == 400
    html = response.content.decode()
    assert "Escolha um arquivo." in html and 'href="#file"' in html and 'aria-invalid="true"' in html
    links_lead_somewhere(html)


def test_an_attachment_goes_to_the_chart_with_its_extension_and_never_its_name(ready, chart):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from ..service_api import RecordsService
    from .test_access_log import PDF

    upload = SimpleUploadedFile("laudo-joana.PDF", PDF, content_type="application/pdf")
    response = doctor(ready).post(
        reverse("med_records:chart_attach", args=(ready.org_a.pk, chart.sysid)), {"file": upload}
    )
    assert response.status_code == 302  # #194: a name without the extension was always refused by the core.
    with ready.as_user(ready.a.doctor) as actor:
        (attached,) = RecordsService().attachments(actor=actor, chart_id=chart.sysid)
    assert attached.filename == "exame.pdf"


def test_the_member_groups_of_the_service_go_to_the_field():
    form = SetupForm({"mode": "shared", "name": "Prontuário"})
    assert form.is_valid()
    apply_service_errors(form, InvalidInput({"member_group_ids": ["Grupo inexistente."]}))
    assert form.errors == {"member_groups": ["Grupo inexistente."]}
