"""The clinical strip (#137): who the patient is and what they are allergic to, on the four screens where the doctor
decides, and nowhere for who does not read the chart."""

import re
from datetime import date
from types import SimpleNamespace
from unittest import mock

import pytest
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse

from skeleton.service_api import NotFound

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

NAME = "Maria Faixa Clínica"
STRIP = re.compile(r"<section class=\"clinical-strip[^\"]*\"[^>]*data-clinical-strip>(.*?)</section>", re.S)


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    patient = new_patient(ready, full_name=NAME, birth_date=date(1980, 1, 15), sex="female")
    return open_chart(ready, patient)


def drafts(ready, chart):
    with ready.as_user(ready.a.doctor) as actor:
        encounter = RecordsService().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key="e")
        document = RecordsService().draft_document(
            actor=actor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="d"
        )
    return encounter.header.sysid, document.header.sysid


def pages(ready, chart):
    encounter, document = drafts(ready, chart)
    org = ready.org_a.pk
    return {
        "encounter_edit": reverse("med_records:encounter_edit", args=(org, encounter)),
        "encounter": reverse("med_records:encounter", args=(org, encounter)),
        "document_edit": reverse("med_records:document_edit", args=(org, document)),
        "lists": reverse("med_records:lists", args=(org, chart.sysid)),
    }


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def strip_of(response):
    assert response.status_code == 200, response.status_code
    html = response.content.decode()
    found = STRIP.findall(html)
    assert len(found) == 1, "one strip per page"
    return html, found[0]


def test_the_strip_is_on_the_four_screens_with_name_age_sex_and_allergies(ready, chart, subtests):
    with ready.as_user(ready.a.doctor) as actor:
        RecordsService().add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Penicilina", severity="severe", idempotency_key="a1"
        )
        RecordsService().add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Látex", severity="moderate", idempotency_key="a2"
        )
        resolved = RecordsService().add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Amendoim", severity="mild", idempotency_key="a3"
        )
        RecordsService().update_allergy(
            actor=actor,
            allergy_id=resolved.sysid,
            changes=(("status", "resolved"),),
            expected_revision=resolved.revision,
        )
    doctor = client_for(ready.a.doctor)
    for name, address in pages(ready, chart).items():
        with subtests.test(name):
            html, strip = strip_of(doctor.get(address))
            assert NAME in strip and "anos" in strip and "Feminino" in strip
            assert "clinical-strip-alert" in html  # The danger tokens of the app CSS.
            # Severe is written, not only painted: "GRAVE" next to the substance, the others by their severity.
            assert re.search(r'<li class="clinical-strip-severe">Penicilina · <strong>GRAVE</strong></li>', strip)
            assert "Látex · moderada" in strip
            assert "Amendoim" not in strip  # A resolved allergy leaves the strip.
            assert strip.index("Penicilina") < strip.index("Látex")
            # Read once: one labelled region, no live region, and the name is not the page heading too.
            assert re.search(r'<section class="clinical-strip[^"]*" aria-labelledby="clinical-strip-title"', html)
            assert "aria-live" not in strip and 'role="alert"' not in strip and 'role="status"' not in strip
            assert f"<h1>{NAME}</h1>" not in html


def test_without_allergies_the_strip_says_so(ready, chart, subtests):
    doctor = client_for(ready.a.doctor)
    for name, address in pages(ready, chart).items():
        with subtests.test(name):
            html, strip = strip_of(doctor.get(address))
            assert "Sem alergias registradas" in strip and NAME in strip
            assert "clinical-strip-alert" not in html


def test_who_does_not_read_the_chart_reaches_none_of_the_screens(ready, chart, subtests):
    addresses = pages(ready, chart)
    for role in ("reception", "finance"):
        client = client_for(getattr(ready.a, role))
        for name, address in addresses.items():
            with subtests.test(role=role, page=name):
                assert client.get(address).status_code == 404
    outsider = client_for(ready.b.doctor)
    for name, address in addresses.items():
        with subtests.test(role="doctor of B", page=name):
            foreign = address.replace(str(ready.org_a.pk), str(ready.org_b.pk))
            assert outsider.get(foreign).status_code == 404


def _chart_highlight(*, request, actor, patient_id, chart_id):
    """A highlight that reads the chart through the records service: who does not read it gets NotFound (hidden)."""
    from skeleton.system.slots import Highlight

    RecordsService().chart(actor=actor, chart_id=chart_id)
    return Highlight(label="Destaque de teste", value="ok", tone="warning")


def test_the_highlights_of_the_slot_come_after_the_allergies_in_the_same_region(ready, chart, subtests):
    from skeleton.system.slots import SlotContribution, contribute
    from skeleton.testing.slots import isolated_slots

    with ready.as_user(ready.a.doctor) as actor:
        RecordsService().add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Penicilina", severity="severe", idempotency_key="a1"
        )
    addresses = pages(ready, chart)
    encounter = addresses["encounter"].rstrip("/").rsplit("/", 1)[-1]
    printed = reverse("med_records:encounter_print", args=(ready.org_a.pk, encounter))
    doctor = client_for(ready.a.doctor)
    with isolated_slots():
        contribute(
            SlotContribution(
                slot="med_records.clinical_highlights",
                name="med_records.test_highlight",
                owner_app="med_records",
                label="Destaque de teste",
                context=_chart_highlight,
            )
        )
        for name, address in addresses.items():
            with subtests.test(name):
                html, strip = strip_of(doctor.get(address))
                assert '<dt class="stat-label">Destaque de teste</dt>' in html
                assert (
                    html.index("Penicilina")
                    < html.index("Destaque de teste")
                    < html.index("</section>", html.index("data-clinical-strip"))
                )
                assert '<span class="sr-only">Atenção:</span>' in html
                assert "aria-live" not in strip and 'role="alert"' not in strip
        with subtests.test("the printout takes neither the strip nor the highlights"):
            response = doctor.get(printed)
            assert response.status_code == 200
            assert "Destaque de teste" not in response.content.decode()
    with subtests.test("without contributions the strip is as before"):
        html, _strip = strip_of(doctor.get(addresses["lists"]))
        assert "clinical-strip-highlights" not in html


def drawn(ready, **context):
    values = {"organization_id": ready.org_a.pk, "patient": None, **context}
    return render_to_string("med_records/_clinical_strip.html", values)


def test_only_an_empty_tuple_says_there_is_no_allergy(ready, chart):
    """#464: a page that forgets ``strip_allergies`` warns; it never tells a patient has none."""
    record = reverse("med_records:patient_section", args=(ready.org_a.pk, chart.patient_id))
    for missing in ({}, {"strip_allergies": None}):
        html = drawn(ready, strip_patient_id=chart.patient_id, **missing)
        assert "As alergias não foram carregadas" in html and "clinical-strip-unknown" in html
        assert f'href="{record}"' in html and "Sem alergias" not in html and "clinical-strip-alert" not in html
        html = drawn(ready, **missing)
        assert "As alergias não foram carregadas" in html and "<a " not in html
    html = drawn(ready, strip_patient_id=chart.patient_id, strip_allergies=())
    assert "Sem alergias registradas" in html and "não foram carregadas" not in html and "unknown" not in html
    allergy = SimpleNamespace(substance="Penicilina", severity="severe")
    html = drawn(ready, strip_patient_id=chart.patient_id, strip_allergies=(allergy,))
    assert "Penicilina" in html and "clinical-strip-alert" in html
    assert "Sem alergias" not in html and "não foram carregadas" not in html


def test_allergies_that_cannot_be_read_are_not_told_as_none(ready, chart):
    address = pages(ready, chart)["document_edit"]
    with mock.patch.object(RecordsService, "allergies", side_effect=NotFound()):
        _html, strip = strip_of(client_for(ready.a.doctor).get(address))
    assert "data-allergies-missing" in strip and "Sem alergias registradas" not in strip
