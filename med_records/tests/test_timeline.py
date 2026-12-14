"""The "Prontuário" tab as a timeline (#354): every record by month, the newest encounter open, the rest in one line."""

from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from ..models import AccessLog
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare, save, start

NAME = "Paciente Da Linha"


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


def tab(ready, chart, organization=None, **query):
    organization = organization or ready.org_a
    path = reverse("med_records:patient_section", args=(organization.pk, chart.patient_id))
    return path, query


def signed(ready, chart, *, key, days_ago, complaint="", diagnosis=None):
    when = timezone.now() - timedelta(days=days_ago)
    draft = start(ready, chart, key=key, occurred_at=when)
    if complaint:
        draft = save(ready, draft, "med_records.anamnesis", (("chief_complaint", complaint),))
    if diagnosis:
        draft = save(ready, draft, "med_records.assessment", (("diagnoses", diagnosis),))
    with ready.as_user(ready.a.doctor) as doctor:
        return RecordsService().sign_encounter(
            actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )


def get(client, ready, chart, **query):
    path, query = tab(ready, chart, **query)
    response = client.get(path, query)
    assert response.status_code == 200, response.status_code
    return response.content.decode()


def test_the_records_come_by_month_with_the_newest_encounter_open(ready, chart):
    asthma = [{"code": "J45.0", "description": "Asma predominantemente alérgica", "primary": True}]
    old = signed(ready, chart, key="old", days_ago=70, complaint="Falta de ar ao subir escada", diagnosis=asthma)
    new = signed(ready, chart, key="new", days_ago=1, complaint="Tosse seca há três dias")
    html = get(client_for(ready.a.doctor), ready, chart)
    assert 'id="timeline-heading"' in html and html.count('class="records-month"') == 2
    newest, older = html.split(new.header.code, 1)[1].split(old.header.code, 1)
    # The newest encounter is open with what was registered; the older one is a line that opens in place.
    assert "Tosse seca há três dias" in newest and "<details" not in newest.split("</li>", 1)[0]
    line = older.split("</summary>", 1)[0]
    assert "Falta de ar ao subir escada" in line and "J45.0 Asma predominantemente alérgica" in line
    assert "Queixa principal" in older.split("</details>", 1)[0]
    # Nothing of the patient in the title, nor in the links of the filter and the cursor.
    assert NAME not in html.split("<title>", 1)[1].split("</title>", 1)[0]


def test_the_filter_shows_one_kind(ready, chart):
    encounter = signed(ready, chart, key="one", days_ago=2, complaint="Cefaleia")
    with ready.as_user(ready.a.doctor) as doctor:
        order = RecordsService().draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key="lab")
    doctor = client_for(ready.a.doctor)
    everything = get(doctor, ready, chart)
    assert encounter.header.code in everything and order.header.code in everything
    labs = get(doctor, ready, chart, show="labs")
    assert order.header.code in labs and encounter.header.code not in labs
    assert 'aria-current="true"' in labs.split("filter-chips", 1)[1].split("Exames", 1)[0] + "Exames"
    encounters = get(doctor, ready, chart, show="encounters")
    assert encounter.header.code in encounters and order.header.code not in encounters
    assert "Nenhum documento." in get(doctor, ready, chart, show="documents")
    assert encounter.header.code in get(doctor, ready, chart, show="nonsense")  # An unknown filter is "Tudo".


def test_reading_the_timeline_records_each_encounter(ready, chart):
    first = signed(ready, chart, key="a", days_ago=3, complaint="Dor lombar")
    second = signed(ready, chart, key="b", days_ago=2, complaint="Dor lombar melhor")
    get(client_for(ready.a.doctor), ready, chart)
    with ready.as_user(ready.a.doctor):
        rows = AccessLog.objects.filter(chart_id=chart.sysid, actor_id=ready.a.doctor.pk)
        read = {row.target_id for row in rows if row.action == "view_encounter"}
        assert {first.header.sysid, second.header.sysid} <= read
        assert rows.filter(action="view_chart").exists()


def test_who_does_not_read_the_archive_sees_nothing(ready, chart):
    signed(ready, chart, key="x", days_ago=1, complaint="Conteúdo clínico reservado")
    path, _query = tab(ready, chart, organization=ready.org_b)
    outsider = client_for(ready.b.doctor).get(path)
    assert outsider.status_code == 404
    reception = client_for(ready.a.reception).get(tab(ready, chart)[0])
    assert reception.status_code == 404 or "Conteúdo clínico reservado" not in reception.content.decode()


def test_the_cursor_pages_every_record_once(ready, chart):
    codes = [
        signed(ready, chart, key=f"e{day}", days_ago=day, complaint=f"Visita {day}").header.code for day in range(1, 24)
    ]
    with ready.as_user(ready.a.doctor) as doctor:
        order = RecordsService().draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key="lab")
    doctor = client_for(ready.a.doctor)
    first = get(doctor, ready, chart)
    assert "Registros mais antigos" in first and sum(code in first for code in codes) == 20
    token = first.split("cursor=", 1)[1].split("#", 1)[0].split('"', 1)[0].replace("&amp;", "&")
    assert NAME not in token
    path, _query = tab(ready, chart)
    second = doctor.get(f"{path}?cursor={token}").content.decode()
    assert sum(code in second for code in codes) == 3 and "Voltar aos mais recentes" in second
    assert (order.header.code in first) != (order.header.code in second)
    # A hand-made cursor is refused, never widened.
    assert doctor.get(path, {"cursor": "forjado"}).status_code == 404


def test_the_timeline_service_validates_and_reads_in_one_go(ready, chart):
    signed(ready, chart, key="s", days_ago=1, complaint="Resfriado")
    with ready.as_user(ready.a.doctor) as doctor:
        page = RecordsService().encounter_timeline(actor=doctor, chart_id=chart.sysid)
        assert page.items[0].sections and not page.items[0].writable
        from skeleton.service_api import InvalidInput

        with pytest.raises(InvalidInput):
            RecordsService().encounter_timeline(actor=doctor, chart_id=chart.sysid, page_size=21)
