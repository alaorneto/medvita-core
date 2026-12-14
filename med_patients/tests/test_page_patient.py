"""A patient page reads the patient's row once per request (#372).

The header, the summary and the reference behind the tabs (``page_tabs``) each used to read the row
of the patient: three queries, and three authorized querysets built, on every tab of the patient.
"""

import pytest
from django.db import connection

from skeleton.service_api import NotFound

from ..service_api import PatientService
from .helpers import new_patient, setup_registry

FULL_ROW = 'SELECT "med_patients_patient"."sysid"'


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    return clinic


class Statements:
    """The SQL run while it is the connection's execute wrapper."""

    def __init__(self):
        self.sql = []

    def __call__(self, execute, sql, params, many, context):
        self.sql.append(sql)
        return execute(sql, params, many, context)

    def reading(self, prefix):
        return [sql for sql in self.sql if sql.startswith(prefix)]


def visit(actor, patient_id):
    service = PatientService()
    header = service.header(actor=actor, patient_id=patient_id)
    summary = service.summary(actor=actor, patient_id=patient_id)
    service.page_tabs(actor=actor, patient_id=patient_id)
    return header, summary


def test_the_header_the_summary_and_the_tabs_read_the_patient_once(ready):
    patient = new_patient(ready, full_name="Maria Da Pagina", social_name="Maria", birth_date=None)
    with ready.as_user(ready.a.doctor) as doctor:
        statements = Statements()
        with connection.execute_wrapper(statements):
            header, summary = visit(doctor, patient.sysid)
            visit(doctor, patient.sysid)
    assert len(statements.reading(FULL_ROW)) == 1
    # What each of them shows comes from that one read, as before.
    assert (header.code, header.display_name, header.full_name, header.social_name) == (
        patient.code,
        "Maria",
        "Maria Da Pagina",
        "Maria",
    )
    assert (summary.sysid, summary.code, summary.display_name, summary.revision) == (
        patient.sysid,
        patient.code,
        "Maria",
        patient.revision,
    )
    assert header.revision == patient.revision and header.anonymized is False


def test_after_a_write_the_patient_is_read_again(ready):
    patient = new_patient(ready, full_name="Maria Antes")
    with ready.as_user(ready.a.reception) as reception:
        service = PatientService()
        before = service.header(actor=reception, patient_id=patient.sysid)
        service.update(
            actor=reception,
            patient_id=patient.sysid,
            changes=(("full_name", "Maria Depois"),),
            expected_revision=patient.revision,
        )
        after = service.header(actor=reception, patient_id=patient.sysid)
        summary = service.summary(actor=reception, patient_id=patient.sysid)
    assert before.full_name == "Maria Antes"
    assert (after.full_name, after.revision) == ("Maria Depois", patient.revision + 1)
    assert summary.revision == patient.revision + 1


def test_a_patient_the_actor_does_not_read_is_never_kept(ready):
    setup_registry(ready, ready.b)
    other = new_patient(ready, ready.b)
    with ready.as_user(ready.a.doctor) as doctor:
        for _ in range(2):  # A refusal is not kept: the second call is refused again by a query of its own.
            with pytest.raises(NotFound):
                PatientService().header(actor=doctor, patient_id=other.sysid)
            with pytest.raises(NotFound):
                PatientService().page_tabs(actor=doctor, patient_id=other.sysid)
