"""The line an app adds to a clinical document when it is issued (#445): inside the seal, never blocking the issue."""

from contextlib import contextmanager, nullcontext

import pytest

from ..extension import isolated_registries
from ..service_api import RecordsService, register_document_note
from .helpers import new_patient, open_chart, prepare

BODY = "Paciente com quadro gripal, afastamento de 2 dias."
NOTE = "Documento emitido por telemedicina (Resolução CFM 2.314/2022)."


@pytest.fixture
def chart(clinic):
    prepare(clinic)
    return open_chart(clinic, new_patient(clinic, full_name="Maria Nota"))


def issued(clinic, chart, key="doc", *, issuing=nullcontext):
    records = RecordsService()
    with clinic.as_user(clinic.a.doctor) as doctor:
        draft = records.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key=key
        )
        draft = records.update_document(
            actor=doctor,
            document_id=draft.header.sysid,
            title="Atestado médico",
            body=BODY,
            expected_revision=draft.header.revision,
        )
        with issuing():
            info = records.issue_document(
                actor=doctor, document_id=draft.header.sysid, expected_revision=draft.header.revision
            )
        check = records.verify_document(actor=doctor, document_id=info.header.sysid)
    return info, check


def test_the_note_of_an_active_app_closes_the_sealed_text(clinic, chart):
    seen = []

    def note(*, actor, patient_id, kind, encounter_id, issued_at):
        seen.append((patient_id, kind, encounter_id, issued_at is not None))
        return NOTE

    with isolated_registries():
        register_document_note("med_records.test_note", note)
        register_document_note("med_records.test_again", lambda **_: NOTE)  # The same line once.
        info, check = issued(clinic, chart)
    assert info.body == f"{BODY}\n\n{NOTE}" and check.valid
    assert seen == [(chart.patient_id, "med_records.certificate", None, True)]


def test_a_failing_invalid_or_silent_note_changes_nothing(clinic, chart):
    def broken(**_):
        raise RuntimeError("down")

    with isolated_registries():
        register_document_note("med_records.test_broken", broken)
        register_document_note("med_records.test_long", lambda **_: "x" * 301)
        register_document_note("med_records.test_lines", lambda **_: "uma\nduas")
        register_document_note("med_records.test_none", lambda **_: None)
        info, check = issued(clinic, chart)
    assert info.body == BODY and check.valid


def test_the_note_of_an_inactive_app_and_another_apps_code_are_left_out(clinic, chart, monkeypatch):
    from skeleton.service_api.applications import ApplicationService

    @contextmanager
    def inactive():
        """The app of the note off while the document is issued."""
        with monkeypatch.context() as patch:
            patch.setattr(ApplicationService, "is_enabled", lambda self, *, actor, app_id: app_id != "med_records")
            yield

    with isolated_registries():
        register_document_note("med_records.test_note", lambda **_: NOTE)
        info, _check = issued(clinic, chart, issuing=inactive)
    assert info.body == BODY
    with pytest.raises(ValueError):
        register_document_note("med_patients.not_mine", lambda **_: NOTE)
    with pytest.raises(TypeError):
        register_document_note("med_records.test_note", "not callable")
