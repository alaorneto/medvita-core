"""Every extension point of the four apps, used by an app that changes none of them."""

import logging
import re
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import FinanceService
from applications.med_patients.service_api import PatientService, summary_panel_context
from applications.med_records.service_api import ConsumptionInput, RecordsService
from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api import Conflict, NotFound
from skeleton.service_api.records import RecordSealService
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.jobs import run_pending_jobs
from skeleton.testing.slots import SLOT_CONTRACT_STEPS, assert_slot_contract, isolated_slots
from tests.journey import monday_at, new_patient, set_up

from ..service_api import ExampleService


@pytest.fixture
def ready(clinic):
    prepared = set_up(clinic, clinic.a)
    open_app("med_example")
    activate_app("med_example", clinic.org_a.pk)
    with clinic.as_user(clinic.a.admin) as admin:
        ExampleService().setup(
            actor=admin,
            writer_group_ids=(clinic.a.groups["reception"], clinic.a.groups["professionals"]),
            idempotency_key="board",
        )
    patient = new_patient(clinic, clinic.a, full_name="Paciente do Exemplo")
    with clinic.as_user(clinic.a.reception) as actor:
        booked = SchedulingService().book(
            actor=actor,
            schedule_id=prepared.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=prepared.kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="book",
        )
        with mock.patch(
            "django.utils.timezone.now", return_value=monday_at(8, 55)
        ):  # The arrival is of the day of the appointment (#205).
            arrived = SchedulingService().check_in(
                actor=actor, appointment_id=booked.sysid, expected_revision=booked.revision
            )
    return clinic, patient, arrived


def test_patient_page_registries(ready):
    clinic, patient, _appointment = ready
    with clinic.as_user(clinic.a.reception) as actor:
        tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=patient.sysid)]
        purposes = [item.code for item in PatientService().consent_purposes(actor=actor)]
        ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Primeira nota")
        timeline = [entry.source for entry in PatientService().timeline(actor=actor, patient_id=patient.sysid).items]
    assert "med_example.notes" in tabs and "med_example.reminders" in purposes
    assert "med_example.notes" in timeline
    with clinic.as_user(clinic.a.reception) as actor:
        panels = [row.code for row in PatientService().summary_panels(actor=actor, patient_id=patient.sysid)]
        shown = summary_panel_context(actor=actor, patient_id=patient.sysid, code="med_example.notes")
    assert "med_example.notes" in panels and shown == {"note_count": 1}
    with clinic.as_user(clinic.a.admin) as admin:
        steps = [step.code for step in PatientService().setup_steps(actor=admin)]
        report = PatientService().data_report(actor=admin, patient_id=patient.sysid)
    assert "med_example.board" in steps and "Notas de exemplo" in repr(report)
    with clinic.app_disabled("med_example"), clinic.as_user(clinic.a.reception) as actor:
        tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=patient.sysid)]
        assert "med_example.notes" not in tabs
        panels = [row.code for row in PatientService().summary_panels(actor=actor, patient_id=patient.sysid)]
        assert "med_example.notes" not in panels


def test_retention_guard(ready):
    clinic, patient, _appointment = ready
    with clinic.as_user(clinic.a.reception) as actor:
        ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Guardar", keep=True)
    with clinic.as_user(clinic.a.admin) as admin:
        current = PatientService().get(actor=admin, patient_id=patient.sysid)
        with pytest.raises(Conflict) as error:
            PatientService().anonymize(actor=admin, patient_id=patient.sysid, expected_revision=current.revision)
    assert "Nota de exemplo" in str(error.value.detail)


def test_agenda_records_and_finance(ready):
    clinic, patient, appointment = ready
    with clinic.as_user(clinic.a.reception) as actor:
        actions = [
            item.code for item in SchedulingService().appointment_actions(actor=actor, appointment_id=appointment.sysid)
        ]
    assert "med_example.look" in actions
    records = RecordsService()
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = records.open_chart(actor=doctor, patient_id=patient.sysid)
        draft = records.start_encounter(
            actor=doctor, chart_id=chart.sysid, appointment_id=appointment.sysid, idempotency_key="e"
        )
        draft = records.save_section(
            actor=doctor,
            encounter_id=draft.header.sysid,
            section_type="med_example.eye_exam",
            data=(("visual_acuity", "20/20"),),
            expected_revision=draft.header.revision,
        )
        signed = records.sign_encounter(
            actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )
        letter = records.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_example.letter", idempotency_key="letter"
        )
        assert letter.body == "Para Paciente do Exemplo."
        assert records.verify_encounter(actor=doctor, encounter_id=signed.header.sysid).valid
        status = RecordSealService().status(
            actor=doctor, table_key="med_records.encounter", record_id=signed.header.sysid
        )
        assert status.digest == signed.header.seal_digest
    run_pending_jobs()
    with clinic.as_user(clinic.a.reception) as actor:
        sources = {note.source for note in ExampleService().notes(actor=actor, patient_id=patient.sysid)}
        charge_id = ExampleService().bill(
            actor=actor, patient_id=patient.sysid, amount=8000, key="laudo-1", idempotency_key="bill"
        )
        assert (
            ExampleService().bill(
                actor=actor, patient_id=patient.sysid, amount=8000, key="laudo-1", idempotency_key="again"
            )
            == charge_id
        )
        charge = FinanceService().charge(actor=actor, charge_id=charge_id).charge
    assert sources == {"med_scheduling.appointment_completed", "med_records.encounter_signed"}
    assert (charge.origin_app, charge.total) == ("med_example", 8000)


def _paid_charge(clinic, patient):
    """A charge of the example app, confirmed and paid in cash with its receipt."""
    finance = FinanceService()
    with clinic.as_user(clinic.a.reception) as actor:
        charge_id = ExampleService().bill(
            actor=actor, patient_id=patient.sysid, amount=8000, key="painel-1", idempotency_key="bill-panel"
        )
        charge = finance.charge(actor=actor, charge_id=charge_id).charge
        if charge.status == "draft":
            charge = finance.confirm_charge(actor=actor, charge_id=charge_id, expected_revision=charge.revision).charge
        if finance.current_session(actor=actor) is None:
            finance.open_session(actor=actor, idempotency_key="session-panel")
        payment = finance.register_payment(
            actor=actor,
            charge_id=charge_id,
            method="cash",
            amount=8000,
            expected_revision=charge.revision,
            idempotency_key="pay-panel",
        )
        receipt = finance.receipts(actor=actor, charge_id=charge_id).items[0]
    return charge_id, payment, receipt


def test_finance_panels(ready):
    clinic, patient, _appointment = ready
    charge_id, _payment, receipt = _paid_charge(clinic, patient)
    org = clinic.org_a.pk
    reception = Client()
    reception.force_login(clinic.a.reception)
    page = reception.get(reverse("med_finance:charge", args=(org, charge_id))).content.decode()
    assert "Nota de exemplo" in page and f"Situação de exemplo: Pendente · {charge_id}" in page
    page = reception.get(reverse("med_finance:receipt", args=(org, receipt.sysid))).content.decode()
    assert "Recibo de exemplo" in page and reverse("med_example:receipt_look", args=(org, receipt.sysid)) in page
    with clinic.as_user(clinic.a.reception) as actor:
        codes = [panel.code for panel in FinanceService().charge_panels(actor=actor, charge_id=charge_id)]
    assert codes == ["med_example.fiscal"]
    doctor = Client()
    doctor.force_login(clinic.a.doctor)
    assert doctor.get(reverse("med_finance:charge", args=(org, charge_id))).status_code == 404
    assert doctor.get(reverse("med_finance:receipt", args=(org, receipt.sysid))).status_code == 404
    with clinic.app_disabled("med_example"):
        page = reception.get(reverse("med_finance:charge", args=(org, charge_id))).content.decode()
        assert "Nota de exemplo" not in page
        page = reception.get(reverse("med_finance:receipt", args=(org, receipt.sysid))).content.decode()
        assert "Recibo de exemplo" not in page


def test_records_panels_and_the_kind_of_an_issued_document(ready):
    from skeleton.testing.events import capture_events

    clinic, patient, appointment = ready
    records = RecordsService()
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = records.open_chart(actor=doctor, patient_id=patient.sysid)
        draft = records.start_encounter(
            actor=doctor, chart_id=chart.sysid, appointment_id=appointment.sysid, idempotency_key="panel-e"
        )
        letter = records.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_example.letter", idempotency_key="panel-letter"
        )
        assert records.encounter_panels(actor=doctor, encounter_id=draft.header.sysid) == ()
        assert records.document_panels(actor=doctor, document_id=letter.header.sysid) == ()
        offered = records.consumable_items(actor=doctor, encounter_id=draft.header.sysid)
        assert [(item.provider, item.ref) for item in offered] == [("med_example.supplies", "gauze")]
        draft = records.add_consumption(
            actor=doctor,
            encounter_id=draft.header.sysid,
            item=ConsumptionInput("med_example.supplies", "gauze", 2),
            expected_revision=draft.header.revision,
        )
        draft = records.save_section(
            actor=doctor,
            encounter_id=draft.header.sysid,
            section_type="med_example.eye_exam",
            data=(("visual_acuity", "20/20"),),
            expected_revision=draft.header.revision,
        )
        signed = records.sign_encounter(
            actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )
        with capture_events() as events:
            issued = records.issue_document(
                actor=doctor, document_id=letter.header.sysid, expected_revision=letter.header.revision
            )
    (event,) = [item for item in events if item.event_type == "med_records.document_issued"]
    assert dict(event.data)["kind"] == "med_example.letter"
    assert [item.item_ref for item in signed.consumption] == ["gauze"]
    org = clinic.org_a.pk
    encounter_url = reverse("med_records:encounter", args=(org, signed.header.sysid))
    document_url = reverse("med_records:document", args=(org, issued.header.sysid))
    doctor_client = Client()
    doctor_client.force_login(clinic.a.doctor)
    page = doctor_client.get(encounter_url).content.decode()
    assert "Assinatura de exemplo" in page and f"Assinar o atendimento {signed.header.sysid}" in page
    page = doctor_client.get(document_url).content.decode()
    assert reverse("med_example:document_look", args=(org, issued.header.sysid)) in page
    reception = Client()
    reception.force_login(clinic.a.reception)
    assert reception.get(encounter_url).status_code == 404
    assert reception.get(document_url).status_code == 404
    with clinic.app_disabled("med_example"):
        assert "Assinatura de exemplo" not in doctor_client.get(encounter_url).content.decode()
        assert "Documento de exemplo" not in doctor_client.get(document_url).content.decode()
        with clinic.as_user(clinic.a.doctor) as doctor:
            other = records.start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="panel-off")
            assert records.consumable_items(actor=doctor, encounter_id=other.header.sysid) == ()


# ---------------------------------------------------------------------- the slots, by the core's kit (#179)

SUITE = ("med_patients", "med_scheduling", "med_records", "med_finance")


def test_the_example_report_template_follows_its_app(ready):
    """#358: an app's report template is offered only with the app on in the organization."""
    from skeleton.service_api import InvalidInput

    clinic, patient, _appointment = ready
    records = RecordsService()
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = records.open_chart(actor=doctor, patient_id=patient.sysid)
        (archive,) = records.archives(actor=doctor)
        offered = {item.ref: item for item in records.report_templates(actor=doctor, archive_id=archive.sysid)}
        report = records.draft_report(
            actor=doctor, chart_id=chart.sysid, template_ref="med_example.eye_report", idempotency_key="eye"
        )
    (field,) = offered["med_example.eye_report"].fields
    assert (field.name, field.label, field.min, field.max) == ("pressure", "Pressão intraocular", "5", "60")
    assert [name for name, _label, _text in report.sections] == ["findings", "conclusion"]
    with clinic.app_disabled("med_example"), clinic.as_user(clinic.a.doctor) as doctor:
        refs = {item.ref for item in records.report_templates(actor=doctor, archive_id=archive.sysid)}
        assert "med_example.eye_report" not in refs and "med_records.exam_report" in refs
        with pytest.raises(InvalidInput):
            records.draft_report(
                actor=doctor, chart_id=chart.sysid, template_ref="med_example.eye_report", idempotency_key="eye-off"
            )


@pytest.fixture
def both(clinic):
    """A and B with the four apps, the example board of each shared with the professionals only, and one
    person of both organizations in the reception and the professionals: the person the kit lets see each
    contribution."""
    prepared = {side.pk: set_up(clinic, side) for side in (clinic.a, clinic.b)}
    open_app("med_example")
    for side in (clinic.a, clinic.b):
        activate_app("med_example", side.pk)
        with clinic.as_user(side.admin, side.organization) as admin:
            ExampleService().setup(
                actor=admin,
                writer_group_ids=(side.groups["professionals"],),
                idempotency_key="board",
            )
    person = clinic.shared_person("example-slots", ("reception", "professionals"))
    scenario = SimpleNamespace(a=clinic.org_a, b=clinic.org_b, admin_a=clinic.a.admin)
    return SimpleNamespace(clinic=clinic, prepared=prepared, person=person, scenario=scenario)


def _key():
    return uuid4().hex


def _patient(both, organization):
    """A patient of the organization with a note marked to keep (the notice has something to say)."""
    side = both.clinic.side(organization)
    patient = new_patient(both.clinic, side, full_name="Paciente do Contrato")
    with both.clinic.as_user(side.doctor, organization) as actor:
        ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Guardar", keep=True)
    return patient


def patient_subject(both, organization):
    return {"patient_id": _patient(both, organization).sysid}


def chart_subject(both, organization):
    patient = _patient(both, organization)
    side = both.clinic.side(organization)
    with both.clinic.as_user(side.doctor, organization) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
    return {"patient_id": patient.sysid, "chart_id": chart.sysid}


def draft_subject(both, organization):
    subject = chart_subject(both, organization)
    side = both.clinic.side(organization)
    with both.clinic.as_user(side.doctor, organization) as doctor:
        draft = RecordsService().start_encounter(actor=doctor, chart_id=subject["chart_id"], idempotency_key=_key())
    return {**subject, "encounter_id": draft.header.sysid}


def sign_subject(both, organization):
    """The draft being signed, alone: the review before signing gives only the encounter."""
    return {"encounter_id": draft_subject(both, organization)["encounter_id"]}


def encounter_subject(both, organization):
    """A signed encounter."""
    subject = chart_subject(both, organization)
    side = both.clinic.side(organization)
    records = RecordsService()
    with both.clinic.as_user(side.doctor, organization) as doctor:
        draft = records.start_encounter(actor=doctor, chart_id=subject["chart_id"], idempotency_key=_key())
        draft = records.save_section(
            actor=doctor,
            encounter_id=draft.header.sysid,
            section_type="med_records.free_text",
            text="Consulta de rotina.",
            expected_revision=draft.header.revision,
        )
        signed = records.sign_encounter(
            actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )
    return {"encounter_id": signed.header.sysid}


def document_subject(both, organization):
    """An issued document of the example app's kind."""
    subject = chart_subject(both, organization)
    side = both.clinic.side(organization)
    records = RecordsService()
    with both.clinic.as_user(side.doctor, organization) as doctor:
        document = records.draft_document(
            actor=doctor, chart_id=subject["chart_id"], kind="med_example.letter", idempotency_key=_key()
        )
        issued = records.issue_document(
            actor=doctor, document_id=document.header.sysid, expected_revision=document.header.revision
        )
    return {"document_id": issued.header.sysid}


def report_subject(both, organization):
    """An issued exam report of the clinic's basic template (#359)."""
    subject = chart_subject(both, organization)
    side = both.clinic.side(organization)
    records = RecordsService()
    with both.clinic.as_user(side.doctor, organization) as doctor:
        (archive,) = records.archives(actor=doctor)
        basic = next(
            item for item in records.report_templates(actor=doctor, archive_id=archive.sysid) if item.source == "app"
        )
        draft = records.draft_report(
            actor=doctor, chart_id=subject["chart_id"], template_ref=basic.ref, idempotency_key=_key()
        )
        filled = records.update_report(
            actor=doctor,
            report_id=draft.header.sysid,
            exam_name="Exame de exemplo",
            sections={"conclusion": "Sem alterações."},
            expected_revision=draft.header.revision,
        )
        issued = records.issue_report(
            actor=doctor, report_id=filled.header.sysid, expected_revision=filled.header.revision
        )
    return {"report_id": issued.header.sysid}


def appointment_subject(both, organization):
    """An appointment that arrived: "Ver notas" fits it."""
    patient = _patient(both, organization)
    side = both.clinic.side(organization)
    prepared = both.prepared[organization.pk]
    scheduling = SchedulingService()
    with both.clinic.as_user(side.reception, organization) as actor:
        booked = scheduling.book(
            actor=actor,
            schedule_id=prepared.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=prepared.kind.sysid,
            starts_at=monday_at(9),
            idempotency_key=_key(),
        )
        with mock.patch(
            "django.utils.timezone.now", return_value=monday_at(8, 55)
        ):  # The arrival is of the day of the appointment (#205).
            arrived = scheduling.check_in(actor=actor, appointment_id=booked.sysid, expected_revision=booked.revision)
    return {"appointment_id": arrived.sysid}


def turn_subject(both, organization):
    """The appointment that arrived and its patient, as the highlight of the home asks (#460)."""
    side = both.clinic.side(organization)
    subject = appointment_subject(both, organization)
    with both.clinic.as_user(side.reception, organization) as actor:
        detail = SchedulingService().appointment(actor=actor, **subject)
    return {**subject, "patient_id": detail.appointment.patient_id}


def home_subject(both, organization):
    return {"organization_id": organization.pk}


def practice_subject(both, organization):
    _patient(both, organization)
    side = both.clinic.side(organization)
    with both.clinic.as_user(side.admin, organization) as actor:
        return {"practice_id": SchedulingService().practice(actor=actor).sysid}


def _charge(both, organization):
    patient = _patient(both, organization)
    side = both.clinic.side(organization)
    with both.clinic.as_user(side.reception, organization) as actor:
        return ExampleService().bill(
            actor=actor, patient_id=patient.sysid, amount=8000, key=_key(), idempotency_key=_key()
        )


def charge_subject(both, organization):
    return {"charge_id": _charge(both, organization)}


def finance_subject(both, organization):
    """The finance itself: its tabs take only the organization (#465)."""
    return {"organization_id": organization.pk}


def receipt_subject(both, organization):
    """The receipt of a charge of the example app, paid in cash."""
    charge_id = _charge(both, organization)
    side = both.clinic.side(organization)
    finance = FinanceService()
    with both.clinic.as_user(side.reception, organization) as actor:
        charge = finance.charge(actor=actor, charge_id=charge_id).charge
        if charge.status == "draft":
            charge = finance.confirm_charge(actor=actor, charge_id=charge_id, expected_revision=charge.revision).charge
        if finance.current_session(actor=actor) is None:
            finance.open_session(actor=actor, idempotency_key=_key())
        finance.register_payment(
            actor=actor,
            charge_id=charge_id,
            method="cash",
            amount=8000,
            expected_revision=charge.revision,
            idempotency_key=_key(),
        )
        receipt = finance.receipts(actor=actor, charge_id=charge_id).items[0]
    return {"receipt_id": receipt.sysid}


# Each contribution of the example app (``slots.py``): how the kit makes its subject, and who of A must
# not see it. The reception reads the patients, the agenda and the cash desk, not the board nor the
# clinical archive; the doctor reads the board and the archive, not the cash desk.
CONTRACTS = {
    "med_example.notes_tab": (patient_subject, "reception"),
    "med_example.notes_panel": (patient_subject, "reception"),
    "med_example.note_count": (patient_subject, "reception"),
    "med_example.keep_notice": (patient_subject, "reception"),
    "med_example.notes_action": (patient_subject, "reception"),
    "med_example.notes_kept": (patient_subject, "reception"),
    "med_example.chart_note_count": (chart_subject, "reception"),
    "med_example.chart_overview": (chart_subject, "reception"),
    "med_example.draft_look": (draft_subject, "reception"),
    "med_example.work_tab": (home_subject, "reception"),
    "med_example.own_drafts": (home_subject, "reception"),
    "med_example.template_tab": (home_subject, "reception"),
    "med_example.chart_look": (chart_subject, "reception"),
    "med_example.draft_notes": (draft_subject, "reception"),
    "med_example.sign_along": (sign_subject, "reception"),
    "med_example.signature": (encounter_subject, "reception"),
    "med_example.document": (document_subject, "reception"),
    "med_example.report": (report_subject, "reception"),
    "med_example.look": (appointment_subject, "reception"),
    "med_example.appointment_notes": (appointment_subject, "reception"),
    "med_example.fiscal": (charge_subject, "doctor"),
    "med_example.fiscal_side": (charge_subject, "doctor"),
    "med_example.receipt": (receipt_subject, "doctor"),
    "med_example.finance_tab": (finance_subject, "doctor"),
    "med_example.patient_finance": (patient_subject, "reception"),
    "med_example.home_board": (home_subject, "reception"),
    "med_example.home_to_finish": (home_subject, "reception"),
    "med_example.home_month": (home_subject, "reception"),
    "med_example.practice_boards": (practice_subject, "reception"),
    "med_example.turn_notes": (turn_subject, "reception"),
    "med_example.boards_tab": (home_subject, "reception"),
}


def test_every_slot_of_the_suite_has_a_reference_contribution_under_contract():
    """Acceptance: each slot the four apps declare has one contribution of the example app, proved below."""
    from skeleton.service_api.inspection import app_slots

    from ..slots import contributions

    found = app_slots()
    declared = {slot.name for label in SUITE for slot in found[label].slots}
    registered = {(item.slot, item.name) for item in found["med_example"].contributions}
    ours = {contribution.slot: contribution.name for contribution in contributions()}
    assert set(ours) == declared
    assert set(ours.items()) == registered
    assert set(ours.values()) == set(CONTRACTS)


@pytest.mark.parametrize("name", sorted(CONTRACTS))
def test_each_contribution_passes_the_core_slot_contract(both, name):
    """Acceptance: default deny, both apps switched off, organization B, a failing context and the links."""
    factory, denied = CONTRACTS[name]
    steps = assert_slot_contract(
        name,
        scenario=both.scenario,
        subject_factory=lambda organization: factory(both, organization),
        allowed_actor=both.person,
        denied_actor=getattr(both.clinic.a, denied),
    )
    assert steps == tuple(SLOT_CONTRACT_STEPS)


# The kit draws every slot with the core (``resolve_slot``/``render_slot``). The patient page and the
# appointment page draw tabs and actions in their own frame, from the suite's own filter
# (``PatientService.page_tabs`` and ``SchedulingService.appointment_actions``, which run ``visible``
# but never ``context``); the appointment page then runs through the core only an action that has a
# ``context``. So the same contract is proved again on those two pages, step by step.

# The suite apps and the example app, each after the apps it depends on.
CHAIN = ("med_patients", "med_scheduling", "med_records", "med_finance", "med_example")


@contextmanager
def _owner_disabled(clinic, label):
    """``label`` disabled in A with every app after it in ``CHAIN``; all enabled again after, ``label`` first."""
    with ExitStack() as stack:
        for item in reversed(CHAIN[CHAIN.index(label) :]):
            stack.enter_context(clinic.app_disabled(item))
        yield


FAILING = "med_example.failing"
FAILING_LABEL = "Encaixe que falha"


@contextmanager
def _failing_twin(name, **values):
    """A twin of the contribution ``name`` (``FAILING``, labelled ``FAILING_LABEL``) with ``values``, for the block."""
    from skeleton.system.slots import contribute

    from ..slots import contributions

    original = next(item for item in contributions() if item.name == name)
    with isolated_slots():
        contribute(replace(original, name=FAILING, label=FAILING_LABEL, **values))
        yield


@contextmanager
def _failures(logger_name, event, name):
    """The records of ``event`` about the contribution ``name`` that ``logger_name`` writes in the block."""
    found = []

    class Keep(logging.Handler):
        def emit(self, record):
            reason = getattr(record, "contribution", "") or getattr(record, "reason_code", "")
            if event in (record.getMessage(), getattr(record, "event", "")) and reason == name:
                found.append(record)

    logger = logging.getLogger(logger_name)
    handler = Keep(logging.WARNING)
    disabled = logger.disabled
    logger.addHandler(handler)
    logger.disabled = False
    try:
        yield found
    finally:
        logger.removeHandler(handler)
        logger.disabled = disabled


def _explode(**kwargs):
    raise RuntimeError("Nome Que Não Vai Ao Log")


def _get(user, address):
    client = Client()
    client.force_login(user)
    return client.get(address)


def _example_links(html, attribute):
    return [value for value in re.findall(rf'{attribute}="([^"]+)"', html) if "/apps/med_example/" in value]


def test_the_tab_keeps_the_slot_contract_on_the_patient_page(both, subtests):
    clinic, person = both.clinic, both.person
    org_a, org_b = clinic.org_a.pk, clinic.org_b.pk
    patient = patient_subject(both, clinic.org_a)["patient_id"]
    page = reverse("med_patients:detail", args=(org_a, patient))
    link = reverse("med_example:notes", args=(org_a, patient))
    nav = re.compile(r'<nav class="link-tabs" aria-label="Seções do paciente">(.*?)</nav>', re.S)

    def tabs(user, organization=None):
        with clinic.as_user(user, organization) as actor:
            return [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=patient)]

    def shown(user, address=page):
        response = _get(user, address)
        assert response.status_code == 200
        return nav.search(response.content.decode()).group(1)

    with subtests.test("1. the allowed person sees it, on the page and in the service"):
        assert _example_links(shown(person), "href") == [link] and "med_example.notes" in tabs(person)
    with subtests.test("2. the reception reads the patient, not the notes"):
        assert link not in shown(clinic.a.reception) and "med_example.notes" not in tabs(clinic.a.reception)
    with subtests.test("3. the example app disabled, then enabled again"):
        with clinic.app_disabled("med_example"):
            assert link not in shown(person)
        assert link in shown(person)
    with subtests.test("4. the patient app disabled: no page, no tab; enabled again"):
        with _owner_disabled(clinic, "med_patients"):
            response = _get(person, page)
            assert response.status_code != 200 and link not in response.content.decode()
        assert link in shown(person)
    with subtests.test("5. organization B: its own patient (the control); A's patient is not found"):
        other = patient_subject(both, clinic.org_b)["patient_id"]
        found = _example_links(shown(person, reverse("med_patients:detail", args=(org_b, other))), "href")
        assert found == [reverse("med_example:notes", args=(org_b, other))]
        assert _get(person, reverse("med_patients:detail", args=(org_b, patient))).status_code == 404
        with pytest.raises(NotFound), clinic.as_user(person, clinic.org_b) as actor:
            PatientService().page_tabs(actor=actor, patient_id=patient)
    with subtests.test("6. a visible that fails: the page stands without that tab, the failure logged"):
        logger = "applications.med_patients.slots"
        with (
            _failing_twin("med_example.notes_tab", visible=_explode),
            _failures(logger, "med_patients.contribution_failed", FAILING) as failures,
        ):
            assert FAILING_LABEL not in shown(person) and link in shown(person)
        assert failures and all("Nome Que" not in repr(record.__dict__.get("error")) for record in failures)
    with subtests.test("7. the link carries only the organization and the patient's sysid"):
        assert _example_links(shown(person), "href") == [link] and "?" not in link


def test_the_action_keeps_the_slot_contract_on_the_appointment_page(both, subtests):
    clinic, person = both.clinic, both.person
    org_a, org_b = clinic.org_a.pk, clinic.org_b.pk
    appointment = appointment_subject(both, clinic.org_a)["appointment_id"]
    page = reverse("med_scheduling:appointment", args=(org_a, appointment))
    route = reverse("med_example:look", args=(org_a, appointment))

    def actions(user, organization=None):
        with clinic.as_user(user, organization) as actor:
            found = SchedulingService().appointment_actions(actor=actor, appointment_id=appointment)
        return [item.code for item in found]

    def html(user, address=page):
        response = _get(user, address)
        assert response.status_code == 200
        return response.content.decode()

    form = f'<form method="post" action="{route}">'
    with subtests.test("1. the allowed person sees it, a POST form, and the service lists it"):
        assert form in html(person) and "med_example.look" in actions(person)
    with subtests.test("2. the reception reads the agenda, not the notes"):
        assert route not in html(clinic.a.reception) and "med_example.look" not in actions(clinic.a.reception)
    with subtests.test("3. the example app disabled, then enabled again"):
        with clinic.app_disabled("med_example"):
            assert route not in html(person)
        assert form in html(person)
    with subtests.test("4. the agenda disabled: no page, no action; enabled again"):
        with _owner_disabled(clinic, "med_scheduling"):
            response = _get(person, page)
            assert response.status_code != 200 and route not in response.content.decode()
        assert form in html(person)
    with subtests.test("5. organization B: its own appointment (the control); A's is not found"):
        other = appointment_subject(both, clinic.org_b)["appointment_id"]
        found = _example_links(html(person, reverse("med_scheduling:appointment", args=(org_b, other))), "action")
        assert found == [reverse("med_example:look", args=(org_b, other))]
        assert _get(person, reverse("med_scheduling:appointment", args=(org_b, appointment))).status_code == 404
        with pytest.raises(NotFound):
            actions(person, clinic.org_b)
    with subtests.test("6. a visible that fails: the page stands without that action, the failure logged"):
        logger = "applications.med_scheduling.interface_slots"
        with (
            _failing_twin("med_example.look", visible=_explode),
            _failures(logger, "med_scheduling.contribution_failed", FAILING) as failures,
        ):
            assert FAILING_LABEL not in html(person) and form in html(person)
        assert failures
    with subtests.test("6. a context that fails: the page runs it through the core and leaves that action out"):
        with (
            _failing_twin("med_example.look", context=_explode),
            _failures("skeleton.security", "slots.contribution_failed", FAILING) as failures,
        ):
            assert FAILING_LABEL not in html(person) and form in html(person)
            assert FAILING in actions(person)  # The service runs no context: the screens leave it out.
        assert failures
    with subtests.test("7. the form posts to the route with only the organization and the appointment's sysid"):
        assert _example_links(html(person), "action") == [route] and "?" not in route


def test_the_panel_shows_on_the_appointment_page_to_who_reads_the_notes(both, subtests):
    """#302: the core draws the panel after the appointment's data; the reception, refused by its context, sees none."""
    clinic, person = both.clinic, both.person
    appointment = appointment_subject(both, clinic.org_a)["appointment_id"]
    page = reverse("med_scheduling:appointment", args=(clinic.org_a.pk, appointment))
    with subtests.test("visible"):
        response = _get(person, page)
        assert response.status_code == 200 and 'class="example-panel"' in response.content.decode()
    with subtests.test("hidden to the reception"):
        response = _get(clinic.a.reception, page)
        assert response.status_code == 200 and 'class="example-panel"' not in response.content.decode()
    with subtests.test("hidden with the example app disabled"), clinic.app_disabled("med_example"):
        assert 'class="example-panel"' not in _get(person, page).content.decode()
