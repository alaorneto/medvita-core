"""A patient page reads its chart, and checks its read trail, once per request (#364)."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from skeleton.service_api import NotFound

from ..models import AccessLog
from ..service_api import RecordsService
from ..trail import write_access
from .helpers import new_patient, open_chart, prepare


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def statements(captured, table):
    """The queries that read table itself, not the ones that only join it to filter by archive."""
    return [query["sql"] for query in captured.captured_queries if f'FROM "{table}"' in query["sql"]]


def test_the_lists_of_a_chart_read_it_once_per_request(ready):
    """``charts_for_patient`` keeps each chart it read; the lists of the tab ask for it again by its id.

    The attachments are left out: the core's ``FileService`` authorizes the record it lists by itself.
    The first visit writes the trail lines; the core checks the chart for each write, and after a
    write nothing is kept. The page measured is the next one, as a person who comes back sees it.
    """
    patient = new_patient(ready)
    chart = open_chart(ready, patient)
    service = RecordsService()

    def visit(doctor):
        assert service.charts_for_patient(actor=doctor, patient_id=patient.sysid) == (listed,)
        found = service.chart(actor=doctor, chart_id=chart.sysid)
        service.documents(actor=doctor, chart_id=chart.sysid)
        service.lab_orders(actor=doctor, chart_id=chart.sysid)
        service.chart_summary(actor=doctor, chart_id=chart.sysid)
        return found

    with ready.as_user(ready.a.doctor) as doctor:
        (listed,) = service.charts_for_patient(actor=doctor, patient_id=patient.sysid)
        visit(doctor)
    with ready.as_user(ready.a.doctor) as doctor:
        (listed,) = service.charts_for_patient(actor=doctor, patient_id=patient.sysid)
        with CaptureQueriesContext(connection) as captured:
            again = visit(doctor)
    assert again == listed
    assert statements(captured, "med_records_patientchart") == []


def test_a_chart_the_actor_cannot_read_is_never_kept(ready):
    patient = new_patient(ready)
    chart = open_chart(ready, patient)
    service = RecordsService()
    with ready.as_user(ready.a.doctor) as doctor:
        service.chart(actor=doctor, chart_id=chart.sysid)
    with ready.as_user(ready.a.reception) as reception:
        for _ in range(2):  # A refusal is not kept: the second call is refused again, by a query of its own.
            with pytest.raises(NotFound):
                service.chart(actor=reception, chart_id=chart.sysid)


def test_the_trail_is_checked_once_per_request_and_never_loses_a_line(ready):
    patient = new_patient(ready)
    chart = open_chart(ready, patient)
    targets = ("med_records.encounter", "med_records.clinicaldocument", "med_records.laborder")
    with ready.as_user(ready.a.doctor) as doctor:
        row = RecordsService().chart(actor=doctor, chart_id=chart.sysid)
        from ..models import PatientChart

        model = PatientChart.objects.get(pk=row.sysid)
        # The first visit writes: after a record write nothing is kept, and each check reads again.
        for table in targets:
            write_access(doctor, model, AccessLog.Action.VIEW_CHART, target_table=table)
        write_access(doctor, model, AccessLog.Action.VIEW_CHART, target_table=targets[0])
    with ready.as_user(ready.a.doctor) as doctor:
        with CaptureQueriesContext(connection) as captured:
            for table in targets:  # The enum member and its text are the same target.
                write_access(doctor, model, AccessLog.Action.VIEW_CHART, target_table=table)
                write_access(doctor, model, "view_chart", target_table=table)
    with ready.as_user(ready.a.doctor):
        lines = AccessLog.objects.filter(chart_id=chart.sysid, action="view_chart", target_table__in=targets)
        assert sorted(lines.values_list("target_table", flat=True)) == sorted(targets)
    assert len(statements(captured, "med_records_accesslog")) == 1
