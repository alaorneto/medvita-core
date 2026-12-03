"""The allergy form never records a severity or a category nobody chose (#155)."""

import pytest
from django.test import Client
from django.urls import reverse

from ..forms import AllergyForm
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

REQUIRED = "Escolha a gravidade. Se não souber, marque Não informada."


def test_the_form_without_a_severity_is_refused_with_what_to_do():
    form = AllergyForm({"substance": "Dipirona", "category": "drug"})
    assert not form.is_valid()
    assert form.errors["severity"] == [REQUIRED]


def test_no_option_is_checked_when_the_form_opens():
    html = str(AllergyForm()["severity"]) + str(AllergyForm()["category"])
    assert "checked" not in html
    assert 'value="unknown"' in html


@pytest.fixture
def chart(clinic):
    ready = prepare(clinic)
    return ready, open_chart(ready, new_patient(ready))


def test_the_page_draws_the_choices_as_named_groups_and_keeps_what_was_typed(chart):
    ready, chart = chart
    client = Client()
    client.force_login(ready.a.doctor)
    url = reverse("med_records:list_add", args=(ready.org_a.pk, chart.sysid, "allergy"))
    page = client.get(url).content.decode()
    assert "<legend>Gravidade</legend>" in page  # required: no mark, as the core since v0.11.0
    assert 'for=""' not in page

    response = client.post(
        url,
        {"idempotency_key": "k", "allergy-substance": "Dipirona", "allergy-category": "drug"},
    )
    assert response.status_code == 400
    html = response.content.decode()
    assert REQUIRED in html
    assert 'href="#id_allergy-severity_0"' in html
    assert 'value="Dipirona"' in html
    with ready.as_user(ready.a.doctor) as actor:
        assert RecordsService().allergies(actor=actor, chart_id=chart.sysid) == ()

    response = client.post(
        url,
        {
            "idempotency_key": "k2",
            "allergy-substance": "Dipirona",
            "allergy-category": "drug",
            "allergy-severity": "unknown",
        },
    )
    assert response.status_code == 302
    assert response["Location"] == reverse("med_records:lists", args=(ready.org_a.pk, chart.sysid))
    with ready.as_user(ready.a.doctor) as actor:
        (allergy,) = RecordsService().allergies(actor=actor, chart_id=chart.sysid)
    assert allergy.severity == "unknown"
