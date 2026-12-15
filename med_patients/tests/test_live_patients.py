"""The patient searched on the server (#378): the route of the patients app and its field for the suite."""

import json
import logging
import re

import pytest
from django.test import Client
from django.urls import reverse

from ..extension import isolated_registries
from ..pickers import PatientChoiceField
from .helpers import new_patient, setup_registry
from .test_views import client_for


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    with isolated_registries():
        yield clinic


def live(clinic, organization=None):
    return reverse("med_patients:live-patients", args=((organization or clinic.org_a).pk,))


def found(response):
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    return json.loads(response.content)


def test_the_route_answers_only_post_with_the_csrf_token(ready):
    client = client_for(ready.a.reception)
    assert client.get(live(ready), {"q": "Maria"}).status_code == 405
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(ready.a.reception)
    assert strict.post(live(ready), {"q": "Maria"}).status_code == 403


def test_it_finds_by_name_and_code_and_tells_namesakes_apart(ready):
    from datetime import date

    new_patient(ready, full_name="Maria Rota Viva", birth_date=date(1980, 5, 17))
    new_patient(ready, full_name="Maria Rota Outra")
    answer = found(client_for(ready.a.reception).post(live(ready), {"q": "Rota"}))
    labels = sorted(item["label"] for item in answer["results"])
    assert labels == ["Maria Rota Outra", "Maria Rota Viva"]
    viva = next(item for item in answer["results"] if item["label"] == "Maria Rota Viva")
    assert re.fullmatch(r"P\d+ · nascimento 17/05/1980", viva["detail"])
    assert (
        found(client_for(ready.a.reception).post(live(ready), {"q": viva["detail"].split(" · ")[0]}))["results"][0]
        == viva
    )
    # One letter says nothing; too long a term is refused.
    assert found(client_for(ready.a.reception).post(live(ready), {"q": "M"}))["results"] == []
    assert client_for(ready.a.reception).post(live(ready), {"q": "M" * 101}).status_code == 400


def test_the_route_is_of_its_organization_and_of_who_reads_the_registry(ready):
    new_patient(ready, full_name="Maria Clinica A")
    new_patient(ready, ready.b, full_name="Maria Clinica B")
    labels = {
        item["label"] for item in found(client_for(ready.a.reception).post(live(ready), {"q": "Clinica"}))["results"]
    }
    assert labels == {"Maria Clinica A"}
    # Someone of clinic A asking on the route of clinic B is not answered.
    assert client_for(ready.a.reception).post(live(ready, ready.org_b), {"q": "Clinica"}).status_code in (403, 404)


def test_the_term_never_goes_in_a_log(ready, caplog):
    new_patient(ready, full_name="Maria Sigilo Log")
    with caplog.at_level(logging.DEBUG):
        found(client_for(ready.a.reception).post(live(ready), {"q": "Sigilo"}))
    assert "Sigilo" not in caplog.text


def test_the_field_accepts_only_a_patient_the_actor_reads(ready):
    mine = new_patient(ready, full_name="Maria Campo A")
    theirs = new_patient(ready, ready.b, full_name="Maria Campo B")
    with ready.as_user(ready.a.reception) as actor:
        field = PatientChoiceField(organization_id=ready.org_a.pk, actor=actor)
        assert field.clean(str(mine.sysid)) == str(mine.sysid)
        for value in (str(theirs.sysid), "not-a-uuid"):
            with pytest.raises(Exception, match="Escolha"):
                field.clean(value)
        from django import forms

        form = forms.Form(initial={"patient": str(mine.sysid)})
        form.fields["patient"] = field
        html = str(form["patient"])
    assert 'data-combobox-source="' + live(ready) + '"' in html
    assert "Maria Campo A" in html and "Maria Campo B" not in html
