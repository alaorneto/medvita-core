"""The read trail, attachments of the chart and encounter, and the patient page contributions."""

import io

import pytest
from django.db import DatabaseError, connection, transaction
from django.test import Client

from applications.med_patients.service_api import PatientService
from skeleton.service_api import Conflict, Forbidden, NotFound
from skeleton.service_api.access import AccessService

from ..models import AccessLog, PatientChart
from ..service_api import RecordsService
from ..trail import write_access
from .helpers import grant_admin_reading, new_patient, open_chart, prepare, save, start

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready))


def service():
    return RecordsService()


def signed(ready, chart):
    draft = save(ready, start(ready, chart), "med_records.free_text", text="x")
    with ready.as_user(ready.a.doctor) as doctor:
        return service().sign_encounter(
            actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )


def test_reads_are_recorded_once_per_person_and_window(ready, chart):
    encounter = signed(ready, chart)
    grant_admin_reading(ready)  # #218: the administrator reads the archive, and its trail, once granted.
    for _ in range(2):
        with ready.as_user(ready.a.doctor) as doctor:
            service().encounter(actor=doctor, encounter_id=encounter.header.sysid)
    with ready.as_user(ready.a.admin) as admin:
        service().encounter(actor=admin, encounter_id=encounter.header.sysid)
        entries = service().access_log(actor=admin, chart_id=chart.sysid).items
    readers = [(entry.actor_id, entry.action) for entry in entries if entry.action == "view_encounter"]
    assert sorted(readers) == sorted([(ready.a.doctor.pk, "view_encounter"), (ready.a.admin.pk, "view_encounter")])
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises(Forbidden):
        service().access_log(actor=doctor, chart_id=chart.sysid)
    with ready.as_user(ready.a.admin):
        row = AccessLog.objects.filter(chart_id=chart.sysid).first()
        row.action = "export"
        with pytest.raises(Exception, match="(?i)cannot be changed|immutable"):
            row.save()


def test_record_read_refuses_a_call_from_the_records_app(ready, chart):
    """``target_app`` is the app of the calling code: this module belongs to the records app (#183)."""
    with ready.as_user(ready.a.doctor) as doctor:
        for app, table in (("med_example", "med_example.examplenote"), ("med_records", "med_records.encounter")):
            with pytest.raises(Forbidden) as error:
                service().record_read(
                    actor=doctor, chart_id=chart.sysid, target_app=app, target_table=table, target_id=chart.sysid
                )
            assert error.value.code == "foreign_app"
    with ready.as_user(ready.a.admin):
        assert not AccessLog.objects.filter(chart_id=chart.sysid).exclude(target_app="").exists()


def test_a_trail_line_never_changes_nor_goes_away(ready, chart):
    """No path changes or removes a line, internal or of another app (#183): model, bulk update, SQL."""
    via = "slot:med_patients.summary_panels"
    with ready.as_user(ready.a.doctor) as doctor:
        write_access(
            doctor,
            PatientChart.objects.get(pk=chart.sysid),
            "read",
            target_app="med_example",
            target_table="med_example.examplenote",
            target_id=chart.sysid,
            via=via,
        )
    with ready.as_user(ready.a.admin):
        row = AccessLog.objects.get(chart_id=chart.sysid, target_app="med_example")
        row.via = "slot:med_example.other"
        with pytest.raises(Exception, match="(?i)cannot be changed|immutable"):
            row.save()
        row = AccessLog.objects.get(pk=row.pk)
        with pytest.raises(Exception, match="(?i)cannot be changed|immutable"):
            row.delete()
        with pytest.raises(Exception):  # noqa: B017, PT011 - the core refuses bulk writes with its own error
            AccessLog.objects.filter(pk=row.pk).update(target_app="med_patients")
        table = connection.ops.quote_name(AccessLog._meta.db_table)
        for statement in (
            f"UPDATE skeleton.{table} SET via = 'x', revision = revision + 1 WHERE sysid = %s",  # noqa: S608
            f"UPDATE skeleton.{table} SET deleted_at = now(), revision = revision + 1 WHERE sysid = %s",  # noqa: S608
            f"DELETE FROM skeleton.{table} WHERE sysid = %s",  # noqa: S608
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement, [row.pk])
        row = AccessLog.objects.get(pk=row.pk)
        assert (row.via, row.target_app, row.deleted_at) == (via, "med_example", None)


def test_attachments_of_chart_and_encounter(ready, chart):
    with ready.as_user(ready.a.doctor) as doctor:
        exam = service().attach_to_chart(
            actor=doctor,
            chart_id=chart.sysid,
            filename="exame.pdf",
            stream=io.BytesIO(PDF),
            content_type="application/pdf",
        )
        assert [item.sysid for item in service().attachments(actor=doctor, chart_id=chart.sysid)] == [exam.sysid]
        url = service().attachment_url(actor=doctor, attachment_id=exam.sysid, chart_id=chart.sysid)
    client = Client()
    client.force_login(ready.a.doctor)
    assert client.get(url).status_code == 200
    with ready.as_user(ready.a.admin) as admin:
        (archive,) = service().managed_archives(actor=admin)
        for action in ("read", "update"):
            AccessService().revoke_record_access(
                actor=admin,
                table_key="med_records.archive",
                record_id=archive.sysid,
                action=action,
                group_id=ready.a.groups["professionals"],
            )
    assert client.get(url).status_code == 404
    outsider = Client()
    outsider.force_login(ready.b.doctor)
    assert outsider.get(url).status_code == 404


def test_signed_encounter_takes_no_attachment(ready, chart):
    encounter = signed(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(Conflict):
            service().attach_to_encounter(
                actor=doctor,
                encounter_id=encounter.header.sysid,
                filename="x.pdf",
                stream=io.BytesIO(PDF),
                content_type="application/pdf",
            )
    draft = start(ready, chart, key="second")
    with ready.as_user(ready.a.doctor) as doctor:
        attached = service().attach_to_encounter(
            actor=doctor,
            encounter_id=draft.header.sysid,
            filename="x.pdf",
            stream=io.BytesIO(PDF),
            content_type="application/pdf",
        )
        assert service().attachments(actor=doctor, encounter_id=draft.header.sysid)[0].sysid == attached.sysid
    with ready.as_user(ready.a.reception) as actor, pytest.raises(NotFound):
        service().attachments(actor=actor, chart_id=chart.sysid)


def test_patient_page_contributions(ready, chart):
    signed(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        tabs = [tab.code for tab in PatientService().page_tabs(actor=doctor, patient_id=chart.patient_id)]
        timeline = PatientService().timeline(actor=doctor, patient_id=chart.patient_id).items
        report = PatientService().patient_sections(actor=doctor)
    assert "med_records.chart" in tabs and "med_records.chart" in [row.code for row in report]
    assert "Atendimento registrado" in [entry.title for entry in timeline]
    with ready.as_user(ready.a.reception) as actor:
        tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=chart.patient_id)]
        timeline = PatientService().timeline(actor=actor, patient_id=chart.patient_id).items
    assert "med_records.chart" not in tabs
    assert not [entry for entry in timeline if entry.source == "med_records.records"]
