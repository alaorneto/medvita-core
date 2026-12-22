"""The "Prontuário" tab builds each authorization rule it needs once, and none for an empty list (#372).

Building an authorized queryset of a table of the chart costs more than running its query (the
archive's grants, groups and roles as subqueries): the tab used to build sixteen per page, some to
count the items of no lab order or to read the latest encounters it then discarded.
"""

from collections import Counter

import pytest
from django.db import connection
from django.test import Client
from django.urls import reverse

from .. import common
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare, save, start


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready, full_name="Paciente Do Custo"))


def signed(ready, chart, key, complaint):
    draft = save(ready, start(ready, chart, key=key), "med_records.anamnesis", (("chief_complaint", complaint),))
    with ready.as_user(ready.a.doctor) as doctor:
        return RecordsService().sign_encounter(
            actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )


def tab(ready, chart):
    return reverse("med_records:patient_section", args=(ready.org_a.pk, chart.patient_id))


def built_on_the_tab(monkeypatch, client, path):
    """The tables whose authorization ``common.authorized`` built, and the SQL, while the tab is drawn."""
    builds: Counter = Counter()
    original = common.authorized

    def counting(model, **values):
        builds[model._meta.label_lower] += 1
        return original(model, **values)

    sql = []

    def wrapper(execute, statement, params, many, context):
        sql.append(statement)
        return execute(statement, params, many, context)

    monkeypatch.setattr(common, "authorized", counting)
    with connection.execute_wrapper(wrapper):
        response = client.get(path)
    monkeypatch.setattr(common, "authorized", original)
    assert response.status_code == 200, response.status_code
    return builds, sql, response.content.decode()


def test_the_tab_builds_no_rule_for_an_empty_list(ready, chart, monkeypatch):
    signed(ready, chart, "one", "Tosse seca")
    client = Client()
    client.force_login(ready.a.doctor)
    path = tab(ready, chart)
    assert client.get(path).status_code == 200  # The first visit writes the trail; the next one is measured.
    builds, sql, html = built_on_the_tab(monkeypatch, client, path)
    # No lab order, result set nor addendum: their children are never asked for.
    for table in ("med_records.laborderitem", "med_records.labresult"):
        assert builds[table] == 0, (table, builds)
    assert builds["med_records.labresultset"] == 1, builds
    # One rule per table and service: the encounters only for the drafts and the timeline (page and
    # addenda share it), the documents for the drafts and their list.
    assert builds["med_records.encounter"] == 2, builds
    assert max(builds.values()) <= 2, builds
    assert sum(builds.values()) <= 12, builds
    # The patient's row is read once, for the header, the tabs and the "Exames" tab's rule.
    assert len([item for item in sql if item.startswith('SELECT "med_patients_patient"."sysid"')]) == 1
    assert "Tosse seca" in html


def test_the_alerts_show_what_is_active(ready, chart):
    service = RecordsService()
    with ready.as_user(ready.a.doctor) as doctor:
        service.add_allergy(
            actor=doctor, chart_id=chart.sysid, substance="Dipirona", severity="severe", idempotency_key="a1"
        )
        gone = service.add_allergy(actor=doctor, chart_id=chart.sysid, substance="Penicilina", idempotency_key="a2")
        service.update_allergy(
            actor=doctor, allergy_id=gone.sysid, changes=(("status", "resolved"),), expected_revision=gone.revision
        )
        service.add_medication(actor=doctor, chart_id=chart.sysid, name="Losartana", dose="50 mg", idempotency_key="m1")
        ended = service.add_medication(actor=doctor, chart_id=chart.sysid, name="Amoxicilina", idempotency_key="m2")
        service.update_medication(
            actor=doctor, medication_id=ended.sysid, changes=(("status", "ended"),), expected_revision=ended.revision
        )
    client = Client()
    client.force_login(ready.a.doctor)
    html = client.get(tab(ready, chart)).content.decode()
    alerts = html.split('aria-label="Alertas clínicos"', 1)[1].split("</section>", 1)[0]
    assert "Alergia: Dipirona · grave" in alerts and "Losartana 50 mg" in alerts
    assert "Penicilina" not in alerts and "Amoxicilina" not in alerts


def test_the_drafts_of_a_chart_do_not_depend_on_how_many_others_there_are(ready, chart, monkeypatch, subtests):
    """The chart takes its drafts from the read the menu counts (#460), unless that read may have left some out."""
    other = open_chart(ready, new_patient(ready, full_name="Outra Pessoa"))
    mine = start(ready, chart, key="older")
    newest = start(ready, other, key="newer")
    for limit in (100, 1):
        with subtests.test(limit=limit), ready.as_user(ready.a.doctor) as doctor:
            monkeypatch.setattr("applications.med_records.service_api.MAX_OWN_DRAFTS", limit)
            found = RecordsService().my_drafts(actor=doctor, chart_id=chart.sysid)
            assert [item.sysid for item in found] == [mine.header.sysid]
            assert RecordsService().my_drafts(actor=doctor, limit=1)[0].sysid == newest.header.sysid
