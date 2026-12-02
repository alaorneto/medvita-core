"""The hours of the records pages and prints are the clinic's (#217); the stored instant stays in UTC.

The instance runs in UTC and the practice of A in São Paulo (UTC−3): a prescription signed at 10:59
UTC says 07:59, on the page, on the print and in the seal. B's practice is in Manaus (UTC−4) and
never takes A's zone.
"""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from applications.med_scheduling.service_api import SchedulingService

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

APP_DIR = Path(__file__).resolve().parents[1]
CATALOG = APP_DIR / "refdata" / "lab_catalog_v1.csv"
SIGNED = datetime.now(UTC).replace(hour=10, minute=59, second=0, microsecond=0)
CONFIRMED = SIGNED.replace(hour=11, minute=5)


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    with clinic.as_user(clinic.b.admin, clinic.org_b) as admin:
        practice = SchedulingService().practice(actor=admin)
        SchedulingService().update_practice(
            actor=admin, changes=(("timezone", "America/Manaus"),), expected_revision=practice.revision
        )
    return clinic


def at(monkeypatch, moment):
    monkeypatch.setattr("django.utils.timezone.now", lambda: moment)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def page(ready, user, name, *args, organization=None):
    response = client_for(user).get(reverse(f"med_records:{name}", args=((organization or ready.org_a).pk, *args)))
    assert response.status_code == 200, response.status_code
    return response.content.decode()


def visible(html):
    """The text of the page: the ``datetime`` of each ``<time>`` keeps the UTC instant, by design."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def shown_at(html, moment):
    """The text of the ``<time>`` elements of an instant (their ``datetime`` is the stored UTC one)."""
    return re.findall(rf'<time datetime="{re.escape(moment.isoformat())}">([^<]*)</time>', html)


def signed_prescription(ready, side, monkeypatch):
    chart = open_chart(ready, new_patient(ready, side, full_name="Maria Relógio"), side)
    with ready.as_user(side.doctor, side.organization) as doctor:
        draft = RecordsService().draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.simple_prescription", idempotency_key="rx"
        )
        at(monkeypatch, SIGNED)
        return RecordsService().issue_document(
            actor=doctor, document_id=draft.header.sysid, expected_revision=draft.header.revision
        )


def stored_issue(ready, side, document_id):
    with ready.as_user(side.doctor, side.organization) as doctor:
        return RecordsService().document(actor=doctor, document_id=document_id).header.issued_at


def test_every_page_runs_on_the_clinic_clock():
    source = (APP_DIR / "views.py").read_text(encoding="utf-8")
    assert "@tenant_page" not in source and source.count("@clinic_page()") >= 40


def test_the_prescription_shows_the_hour_of_the_clinic_on_the_page_and_the_print(ready, monkeypatch, subtests):
    issued = signed_prescription(ready, ready.a, monkeypatch)
    document_id = issued.header.sysid
    before = stored_issue(ready, ready.a, document_id)
    assert before == SIGNED and before.utcoffset().total_seconds() == 0
    day = f"{SIGNED:%d/%m/%Y}"
    with subtests.test("the document page: the seal in the clinic's hour, with its zone"):
        html = page(ready, ready.a.doctor, "document", document_id)
        assert shown_at(html, SIGNED) and all(text.endswith("07:59") for text in shown_at(html, SIGNED))
        text = visible(html)
        assert f"Registro assinado em {day} 07:59 (America/Sao_Paulo, UTC−3)" in text
        assert "10:59" not in text
    with subtests.test("the print says the hour of the signature"):
        text = visible(page(ready, ready.a.doctor, "document_print", document_id))
        assert f"Assinado em {day} 07:59 (America/Sao_Paulo, UTC−3)" in text and "10:59" not in text
    with subtests.test("the patient's records tab"):
        html = page(ready, ready.a.doctor, "patient_section", issued.header.patient_id)
        assert all(text.endswith("07:59") for text in shown_at(html, SIGNED)) and "10:59" not in visible(html)
    with subtests.test("the REST API keeps the instant in UTC"):
        url = reverse("med_records_api:document", args=(ready.org_a.pk, document_id))
        body = client_for(ready.a.doctor).get(url).json()
        assert datetime.fromisoformat(body["header"]["issued_at"]) == SIGNED
        assert body["header"]["issued_at"].startswith(SIGNED.strftime("%Y-%m-%dT10:59"))
    with subtests.test("negative: rendering changes no stored value"):
        assert stored_issue(ready, ready.a, document_id) == before


def test_organization_b_keeps_its_own_clock(ready, monkeypatch):
    issued = signed_prescription(ready, ready.b, monkeypatch)
    text = visible(page(ready, ready.b.doctor, "document", issued.header.sysid, organization=ready.org_b))
    assert f"Registro assinado em {SIGNED:%d/%m/%Y} 06:59 (America/Manaus, UTC−4)" in text
    assert "07:59" not in text and "10:59" not in text


def test_the_confirmed_results_say_the_hour_of_the_clinic(ready, monkeypatch):
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    chart = open_chart(ready, new_patient(ready, full_name="Maria Resultado", sex="female"))
    service = RecordsService()
    today = ready.today()  # The clinic's day (#217): the last a collection takes.
    with ready.as_user(ready.a.doctor) as doctor:
        (archive,) = service.archives(actor=doctor)
        (marker,) = [
            item
            for item in service.lab_markers(actor=doctor, archive_id=archive.sysid, query="ferritin")
            if item.code == "ferritin"
        ]
        info = service.draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=today, idempotency_key="results"
        )
        info = service.set_lab_result(
            actor=doctor,
            result_set_id=info.header.sysid,
            marker_ref=marker.ref,
            value="14",
            expected_revision=info.header.revision,
        )
        at(monkeypatch, CONFIRMED)
        confirmed = service.confirm_lab_results(
            actor=doctor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        )
    assert confirmed.header.confirmed_at == CONFIRMED
    text = visible(page(ready, ready.a.doctor, "lab_results", confirmed.header.sysid))
    assert f"Resultados confirmados em {CONFIRMED:%d/%m/%Y} 08:05 (America/Sao_Paulo, UTC−3)" in text
    assert "11:05" not in text
