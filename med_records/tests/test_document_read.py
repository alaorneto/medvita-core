"""A document read inside a request, with the request's memo on (#477)."""

import ast
from pathlib import Path

import pytest
from django.apps import apps
from django.db.models import JSONField

from skeleton.service_api import request_memo

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

APP = Path(__file__).resolve().parents[1]


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def test_a_document_with_a_confirmed_allergy_is_read_inside_a_request(ready):
    """``allergy_confirmations`` is a list, which the memo refuses: neither read may go through it."""
    records, chart = RecordsService(), open_chart(ready, new_patient(ready))
    with ready.as_user(ready.a.doctor) as actor:
        allergy = records.add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Dipirona", severity="severe", idempotency_key="a"
        )
        draft = records.draft_document(
            actor=actor, chart_id=chart.sysid, kind="med_records.certificate", body="Usa dipirona.", idempotency_key="d"
        )
        issued = records.issue_document(
            actor=actor,
            document_id=draft.header.sysid,
            expected_revision=draft.header.revision,
            confirmed_allergy_ids=(allergy.sysid,),
        )
    with ready.as_user(ready.a.doctor) as actor:
        loads = []
        for _ in range(2):  # The memo is on: the second call does not load again.
            request_memo("med_records.test_memo", 1, lambda: loads.append(1) or 1)
        assert loads == [1]
        header = records.document_header(actor=actor, document_id=draft.header.sysid)
        read = records.document(actor=actor, document_id=draft.header.sysid)
        again = records.document(actor=actor, document_id=draft.header.sysid)
    assert header == read.header == again.header == issued.header
    assert header.allergy_confirmed and read.body == "Usa dipirona."


def test_no_row_kept_by_the_memo_has_a_json_field():
    kept = {
        argument.id
        for path in APP.glob("*.py")
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(call, ast.Call)
        and getattr(call.func, "attr", getattr(call.func, "id", "")) in ("readable_row", "keep_readable_rows")
        for argument in call.args
        if isinstance(argument, ast.Name) and argument.id[:1].isupper()
    }
    assert {"Encounter", "PatientChart"} <= kept
    for name in kept:
        fields = apps.get_model("med_records", name)._meta.concrete_fields
        assert not [field.name for field in fields if isinstance(field, JSONField)], name
