"""The reference app plugs into the four apps through each extension point, without changing them."""

from __future__ import annotations

from django.apps import AppConfig


def _note_from_event(envelope, *, source: str) -> None:
    """Consumer of another app's event: one note per event, in the event's organization (system context)."""
    from .models import ExampleBoard, ExampleNote

    board = ExampleBoard.objects.order_by("created_at").first()
    patient = dict(envelope.data).get("patient")
    if board is None or not patient:
        return
    key = str(envelope.record_sysid)
    if ExampleNote.objects.filter(source=source, source_key=key).exists():
        return
    ExampleNote(
        organization_id=envelope.organization_id,
        board=board,
        patient_id=patient,
        source=source,
        source_key=key,
        text=source,
    ).save()


def on_appointment_completed(envelope) -> None:
    _note_from_event(envelope, source="med_scheduling.appointment_completed")


def on_encounter_signed(envelope) -> None:
    _note_from_event(envelope, source="med_records.encounter_signed")


def _notes_of(*, actor, patient_id, before, limit):
    from applications.med_patients.service_api import TimelineEntry

    from .service_api import ExampleService

    try:
        notes = ExampleService().notes(actor=actor, patient_id=patient_id)
    except Exception:  # noqa: BLE001 - no board: nothing to show
        return ()
    return tuple(
        TimelineEntry(at=_now(), source="med_example.notes", kind="note", title="Nota de exemplo")
        for _note in notes[:limit]
    )


def _now():
    from django.utils import timezone

    return timezone.now()


# The portal links of the reference app (tests only): access sysid -> patients the person acts for.
PORTAL_LINKS: dict = {}


def _portal_patients(*, actor, access_id):
    return PORTAL_LINKS.get(access_id, ())


def _supplies(*, actor):
    """The catalog of the example app: what an encounter may record as consumed."""
    from applications.med_records.service_api import ConsumableItem

    return (ConsumableItem("gauze", "Gaze de exemplo", "un"),)


def _keep(*, patient_id):
    from .models import ExampleNote

    if ExampleNote.objects.filter(patient_id=patient_id, keep=True).exists():
        return "Nota de exemplo marcada para guardar."
    return None


class MedExampleConfig(AppConfig):
    name = __package__
    label = "med_example"
    verbose_name = "Exemplo de extensão"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from pathlib import Path

        from applications.med_finance.service_api import ChargeOrigin, register_charge_origin
        from applications.med_patients.service_api import (
            ConsentPurpose,
            SetupStep,
            register_consent_purpose,
            register_notice_sender,
            register_patient_data_provider,
            register_portal_patients,
            register_retention_guard,
            register_setup_step,
            register_timeline_provider,
        )
        from applications.med_records.service_api import (
            DocumentKind,
            ReportSection,
            ReportTemplate,
            SectionField,
            SectionType,
            register_consumable_provider,
            register_document_kind,
            register_report_template,
            register_section_type,
        )
        from skeleton.events.registry import register_consumer
        from skeleton.system.app_registry import AppManifest, register_app
        from skeleton.system.registry import TableSpec, register

        from .models import ExampleBoard, ExampleNote
        from .notices import queue_notice
        from .slots import contribute_all

        register_app(AppManifest.from_json(Path(self.path) / "manifest.json", app_config=self))
        register(
            TableSpec(
                model=ExampleBoard,
                description="Quadros de notas de exemplo.",
                read_fields=("name", "owner", "visibility"),
                write_fields=("name",),
                expose_api=True,
            )
        )
        register(
            TableSpec(
                model=ExampleNote,
                description="Notas de exemplo sobre pacientes.",
                read_fields=("board", "patient", "source", "source_key", "text", "keep"),
                write_fields=(),
                sensitive_fields=("text",),
                expose_api=False,
                access_parent="board",
            )
        )
        # The core names the app that owns each consumer since v0.11.0.
        register_consumer(
            "med_scheduling.appointment_completed",
            "med_example.note_on_completed",
            on_appointment_completed,
            owner_app="med_example",
        )
        register_consumer(
            "med_records.encounter_signed", "med_example.note_on_signed", on_encounter_signed, owner_app="med_example"
        )
        # One contribution to each interface slot of the four apps, by the slots' names only (slots.py).
        contribute_all()
        register_timeline_provider("med_example.notes", _notes_of)
        register_portal_patients("med_example.portal", _portal_patients)
        register_consent_purpose(ConsentPurpose("med_example.reminders", "Lembretes de exemplo"))
        register_notice_sender("whatsapp", queue_notice)
        register_notice_sender("phone", queue_notice)
        register_retention_guard("med_example.keep", _keep)
        register_patient_data_provider("med_example.notes", lambda *, actor, patient_id: (("Notas de exemplo", "—"),))
        register_setup_step(SetupStep("med_example.board", "Exemplo", "med_example:notes_home", lambda **kw: True, 90))
        register_section_type(
            SectionType(
                "med_example.eye_exam",
                "Exame oftalmológico de exemplo",
                (SectionField("visual_acuity", "Acuidade visual", "text"),),
            )
        )
        register_document_kind(DocumentKind("med_example.letter", "Carta de exemplo", "Para {{patient_name}}."))
        # #477: written, issued and replaced only in the page of this app, which checks its own rule.
        register_document_kind(
            DocumentKind("med_example.protocol", "Protocolo de exemplo", editor="med_example:protocol")
        )
        register_report_template(
            ReportTemplate(
                "med_example.eye_report",
                "Laudo oftalmológico de exemplo",
                (ReportSection("findings", "Achados"), ReportSection("conclusion", "Conclusão", required=True)),
                fields=(SectionField("pressure", "Pressão intraocular", "integer", unit="mmHg", min=5, max=60),),
            )
        )
        register_consumable_provider("med_example.supplies", _supplies)
        register_charge_origin(ChargeOrigin("med_example", "Exemplo"))
        from . import search

        search.register()
