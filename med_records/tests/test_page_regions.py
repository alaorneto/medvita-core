"""What the editor and the chart read after the page, in deferred regions, and what they stopped reading twice (#464)."""

import io
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare, save, start

CATALOG = Path(__file__).resolve().parents[1] / "refdata" / "lab_catalog_v1.csv"
FRAGMENT = {"X-Skeleton-Fragment": "1"}


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready))


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args, organization=None):
    return reverse(f"med_records:{name}", args=((organization or ready.org_a).pk, *args))


def attach(ready, chart, name="laudo.pdf"):
    with ready.as_user(ready.a.doctor) as doctor:
        return RecordsService().attach_to_chart(
            actor=doctor,
            chart_id=chart.sysid,
            filename=name,
            stream=io.BytesIO(b"%PDF-1.4\n%%EOF\n"),
            content_type="application/pdf",
        )


def test_the_files_of_the_chart_come_in_a_region(ready, chart):
    file = attach(ready, chart)
    doctor = client_for(ready.a.doctor)
    region = url(ready, "chart_attachments", chart.sysid)
    page = doctor.get(url(ready, "patient_section", chart.patient_id)).content.decode()
    assert f'data-deferred-url="{region}"' in page and file.filename not in page
    assert f'href="{region}"' in page  # Without the script, the same files on a page of their own.
    assert "Anexar arquivo" in page
    listed = doctor.get(region, headers=FRAGMENT)
    html = listed.content.decode()
    assert file.filename in html and url(ready, "attachment", file.sysid) in html and "<html" not in html
    assert "no-store" in listed["Cache-Control"]
    alone = doctor.get(region).content.decode()
    assert "<html" in alone and file.filename in alone and url(ready, "patient_section", chart.patient_id) in alone


def test_the_files_region_opens_only_for_who_reads_the_archive(ready, chart):
    attach(ready, chart)
    region = url(ready, "chart_attachments", chart.sysid)
    assert client_for(ready.a.reception).get(region, headers=FRAGMENT).status_code == 404
    other = url(ready, "chart_attachments", chart.sysid, organization=ready.org_b)
    assert client_for(ready.b.doctor).get(other, headers=FRAGMENT).status_code == 404


def test_a_chart_without_files_says_so(ready, chart):
    html = client_for(ready.a.doctor).get(url(ready, "chart_attachments", chart.sysid), headers=FRAGMENT)
    assert "Nenhum anexo no prontuário." in html.content.decode()


def test_the_panels_region_belongs_to_the_draft(ready, chart):
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    draft = save(ready, start(ready, chart), "med_records.anamnesis", (("chief_complaint", "Cansaço"),))
    region = url(ready, "encounter_lab_panels", draft.header.sysid)
    doctor = client_for(ready.a.doctor)
    page = doctor.get(url(ready, "encounter_edit", draft.header.sysid)).content.decode()
    assert "Cansaço" in page, "the text being written is in the page, never in a region"
    html = doctor.get(region, headers=FRAGMENT).content.decode()
    assert 'form="encounter-draft" name="action" value="lab_panel:' in html and "Cansaço" not in html
    # By itself there is no draft to send: the names only.
    assert 'name="action"' not in doctor.get(region).content.decode()
    assert client_for(ready.a.reception).get(region, headers=FRAGMENT).status_code == 404
    other = url(ready, "encounter_lab_panels", draft.header.sysid, organization=ready.org_b)
    assert client_for(ready.b.doctor).get(other, headers=FRAGMENT).status_code == 404
    with ready.as_user(ready.a.doctor) as actor:
        RecordsService().sign_encounter(
            actor=actor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )
    assert doctor.get(region, headers=FRAGMENT).status_code == 404  # Signed: nothing enters its order.


def test_the_menu_and_the_header_share_their_reads(ready, chart):
    """The practice, the professional and the registries the actor changes are read once for the whole page."""
    draft = start(ready, chart)
    doctor = client_for(ready.a.doctor)
    page = url(ready, "encounter_edit", draft.header.sysid)
    doctor.get(page)  # The first reading writes the trail, and a write ends what the request kept.
    with CaptureQueriesContext(connection) as captured:
        assert doctor.get(page).status_code == 200
    for table in ("med_scheduling_practice", "med_scheduling_professional", "med_patients_patientregistry"):
        read = [
            query["sql"] for query in captured.captured_queries if f'FROM "{table}"' in query["sql"].split("WHERE")[0]
        ]
        assert len(read) <= 1, (table, len(read))
