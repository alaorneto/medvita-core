"""A patient followed for years and the visit of today, for the pages of an encounter in the page budget (#464).

The demonstration data has short encounters, no exam and no draft, so the pages a doctor uses most would be
measured empty. ``prepare_day`` adds, by the public services and to a clinic that already has that data, the
doctor's own schedule and one patient with a full chart: signed encounters, allergies, medications, documents,
lab orders and collections, and templates to choose from; then the drafts of the visit in progress. ``Day`` has
the identifier each page is opened by.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.core.management import call_command

from applications.med_patients.service_api import PatientInput, PatientService
from applications.med_records.service_api import RecordsService, TemplateSectionInput
from applications.med_scheduling.service_api import AvailabilityRuleInput, SchedulingService

SP = ZoneInfo("America/Sao_Paulo")
CATALOG = Path(__file__).resolve().parents[1] / "med_records" / "refdata" / "lab_catalog_v1.csv"
PANEL = "nutrology_routine"  # The longest panel of the catalog: 23 markers.
PAST_VISITS = 12
COLLECTIONS = 6
TEMPLATES = 12
OWN_PANELS = 4
LONG_TEXT = "Paciente refere melhora do sono e da disposição, sem queixas novas. " * 6


@dataclass(frozen=True)
class Day:
    patient: UUID
    chart: UUID
    signed: UUID
    draft: UUID
    document: UUID
    document_draft: UUID
    order: UUID
    order_draft: UUID
    results: UUID
    results_draft: UUID


def _visit_of_today(clinic: Any, side: Any, patient: Any, today: date) -> Any:
    """The doctor's schedule and the patient's appointment of today, arrived and in progress."""
    scheduling = SchedulingService()
    with clinic.as_user(side.admin, side.organization) as admin:
        professional = scheduling.register_professional(
            actor=admin,
            display_name="Dra. Ana",
            council_number="123456",
            council_state="SP",
            membership_user_id=side.doctor.pk,
            idempotency_key="day-doctor",
        )
        kind = next(item for item in scheduling.appointment_types(actor=admin) if item.code == "consulta")
        schedule = scheduling.create_schedule(
            actor=admin,
            name="Agenda da Dra. Ana",
            professional_id=professional.sysid,
            writer_group_ids=(side.groups["reception"],),
            writer_user_ids=(side.doctor.pk,),
            idempotency_key="day-schedule",
        )
    with clinic.as_user(side.reception, side.organization) as actor:
        scheduling.set_availability(
            actor=actor,
            schedule_id=schedule.sysid,
            rules=tuple(AvailabilityRuleInput(day, 8 * 60, 12 * 60, today) for day in range(7)),
            expected_revision=schedule.revision,
        )
        booked = scheduling.book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(today.year, today.month, today.day, 8, tzinfo=SP),
            idempotency_key="day-book",
        )
        arrived = scheduling.check_in(actor=actor, appointment_id=booked.sysid, expected_revision=booked.revision)
    with clinic.as_user(side.doctor, side.organization) as doctor:
        return scheduling.start(actor=doctor, appointment_id=arrived.sysid, expected_revision=arrived.revision)


def _write_encounter(records: RecordsService, doctor: Any, chart: Any, key: str, **values: Any) -> Any:
    """A draft with the sections of a complete visit filled."""
    info = records.start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key=key, **values)
    for section_type, data, text in (
        ("med_records.anamnesis", (("chief_complaint", "Cansaço"), ("history", LONG_TEXT)), ""),
        ("med_records.vitals", (("systolic", 120), ("diastolic", 80), ("heart_rate", 72), ("spo2", 98)), ""),
        ("med_records.anthropometry", (("weight", "71.5"), ("height", "168"), ("waist", "82")), ""),
        ("med_records.physical_exam", (), LONG_TEXT),
        ("med_records.plan", (), LONG_TEXT),
    ):
        info = records.save_section(
            actor=doctor,
            encounter_id=info.header.sysid,
            section_type=section_type,
            data=data,
            text=text,
            expected_revision=info.header.revision,
        )
    return info


def _order(records: RecordsService, doctor: Any, chart: Any, key: str, **values: Any) -> Any:
    order = records.draft_lab_order(
        actor=doctor, chart_id=chart.sysid, clinical_indication="Rotina", idempotency_key=key, **values
    )
    return records.add_lab_order_items(
        actor=doctor, order_id=order.header.sysid, panel_code=PANEL, expected_revision=order.header.revision
    )


def _results(records: RecordsService, doctor: Any, chart: Any, collected_on: date, key: str, order: Any) -> Any:
    """A draft of the results of ``order``: every marker of the panel with a value."""
    info = records.draft_lab_results(
        actor=doctor, chart_id=chart.sysid, collected_on=collected_on, order_id=order.header.sysid, idempotency_key=key
    )
    for marker in info.pending:
        info = records.set_lab_result(
            actor=doctor,
            result_set_id=info.header.sysid,
            marker_ref=marker.ref,
            value="90",
            expected_revision=info.header.revision,
        )
    return info


def prepare_day(clinic: Any, side: Any, today: date) -> Day:
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    with clinic.as_user(side.reception, side.organization) as actor:
        patient = PatientService().create(
            actor=actor,
            data=PatientInput(full_name="Paciente Acompanhada", sex="female", birth_date=date(1985, 3, 2)),
        )
    appointment = _visit_of_today(clinic, side, patient, today)
    records = RecordsService()
    with clinic.as_user(side.doctor, side.organization) as doctor:
        chart = records.open_chart(actor=doctor, patient_id=patient.sysid)
        for name in ("Dipirona", "Látex", "Camarão"):
            records.add_allergy(
                actor=doctor, chart_id=chart.sysid, substance=name, reaction="Urticária", idempotency_key=f"day-{name}"
            )
        for name in ("Losartana", "Metformina", "Sinvastatina", "Levotiroxina", "Omeprazol"):
            records.add_medication(
                actor=doctor, chart_id=chart.sysid, name=name, dose="1 comprimido", idempotency_key=f"day-{name}"
            )
        for number in range(TEMPLATES):
            records.create_template(
                actor=doctor,
                name=f"Modelo {number}",
                kind="encounter",
                sections=(TemplateSectionInput("med_records.plan", text=LONG_TEXT),),
                idempotency_key=f"day-template-{number}",
            )
        (archive,) = records.archives(actor=doctor)
        refs = tuple(item.ref for item in records.lab_markers(actor=doctor, archive_id=archive.sysid))[:20]
        for number in range(OWN_PANELS):
            records.create_lab_panel(
                actor=doctor,
                archive_id=archive.sysid,
                code=f"own_{number}",
                name=f"Painel da clínica {number}",
                marker_refs=refs,
                idempotency_key=f"day-panel-{number}",
            )
        for number in range(PAST_VISITS):
            info = _write_encounter(records, doctor, chart, f"day-visit-{number}")
            signed = records.sign_encounter(
                actor=doctor, encounter_id=info.header.sysid, expected_revision=info.header.revision
            )
        for number in range(COLLECTIONS):
            order = _order(records, doctor, chart, f"day-order-{number}")
            order = records.issue_lab_order(
                actor=doctor, order_id=order.header.sysid, expected_revision=order.header.revision
            )
            collected_on = today - timedelta(days=30 * (COLLECTIONS - number))
            results = _results(records, doctor, chart, collected_on, f"day-results-{number}", order)
            results = records.confirm_lab_results(
                actor=doctor, result_set_id=results.header.sysid, expected_revision=results.header.revision
            )
        draft = _write_encounter(records, doctor, chart, "day-draft", appointment_id=appointment.sysid)
        within = {"encounter_id": draft.header.sysid}
        documents = [
            records.draft_document(
                actor=doctor,
                chart_id=chart.sysid,
                kind="med_records.certificate",
                body=LONG_TEXT,
                idempotency_key=f"day-document-{number}",
                **within,
            )
            for number in range(3)
        ]
        issued = records.issue_document(
            actor=doctor, document_id=documents[0].header.sysid, expected_revision=documents[0].header.revision
        )
        order_draft = _order(records, doctor, chart, "day-order-draft", **within)
        results_draft = _results(records, doctor, chart, today, "day-results-draft", order)
    return Day(
        patient=patient.sysid,
        chart=chart.sysid,
        signed=signed.header.sysid,
        draft=draft.header.sysid,
        document=issued.header.sysid,
        document_draft=documents[1].header.sysid,
        order=order.header.sysid,
        order_draft=order_draft.header.sysid,
        results=results.header.sysid,
        results_draft=results_draft.header.sysid,
    )
