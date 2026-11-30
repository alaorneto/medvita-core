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


def _note_count(*, actor, patient_id):
    from .service_api import ExampleService

    return {"note_count": len(ExampleService().notes(actor=actor, patient_id=patient_id))}


def _now():
    from django.utils import timezone

    return timezone.now()


def _note_highlight(*, request, actor, patient_id):
    """Highlight of the patient header (#175): how many notes, read by the app's own service (NotFound hides it)."""
    from skeleton.system.slots import Highlight

    from .service_api import ExampleService

    notes = ExampleService().notes(actor=actor, patient_id=patient_id)
    return Highlight(
        label="Notas de exemplo",
        value=len(notes),
        tone="info",
        href_name="med_example:notes",
        href_args=("patient_id",),
    )


def _keep_notice(*, request, actor, patient_id):
    """Notice below the patient header (#175): a note marked to keep; nothing otherwise."""
    from skeleton.system.slots import Notice

    from .service_api import ExampleService

    if not any(note.keep for note in ExampleService().notes(actor=actor, patient_id=patient_id)):
        return None
    return Notice(tone="warning", title="Nota de exemplo marcada para guardar")


def _chart_note_highlight(*, request, actor, patient_id, chart_id):
    """Highlight of the clinical strip (#176): how many notes, read by the app's own service (NotFound hides it)."""
    from skeleton.system.slots import Highlight

    from .service_api import ExampleService

    notes = ExampleService().notes(actor=actor, patient_id=patient_id)
    return Highlight(label="Notas clínicas de exemplo", value=len(notes), tone="info")


def _draft_look(*, request, actor, patient_id, chart_id, encounter_id):
    """Action of the draft editor (#176): enabled for who reads the notes; NotFound (no board) hides it."""
    from .service_api import ExampleService

    ExampleService().notes(actor=actor, patient_id=patient_id)
    return None


def _fiscal_situation(*, actor, charge_id):
    """Context of the charge panel: what the app would read from its own service."""
    return {"situation": "Pendente"}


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

        from applications.med_finance.service_api import (
            ChargeOrigin,
            ChargePanel,
            ReceiptPanel,
            register_charge_origin,
            register_charge_panel,
            register_receipt_panel,
        )
        from applications.med_patients.service_api import (
            ConsentPurpose,
            PatientSection,
            SetupStep,
            SummaryPanel,
            register_consent_purpose,
            register_patient_data_provider,
            register_patient_section,
            register_portal_patients,
            register_retention_guard,
            register_setup_step,
            register_summary_panel,
            register_timeline_provider,
        )
        from applications.med_records.service_api import (
            DocumentKind,
            DocumentPanel,
            EncounterPanel,
            SectionField,
            SectionType,
            register_consumable_provider,
            register_document_kind,
            register_document_panel,
            register_encounter_panel,
            register_section_type,
        )
        from applications.med_scheduling.service_api import AppointmentAction, register_appointment_action
        from skeleton.events.registry import register_consumer
        from skeleton.system.app_registry import AppManifest, register_app
        from skeleton.system.registry import TableSpec, register
        from skeleton.system.slots import SlotContribution, contribute

        from .models import ExampleBoard, ExampleNote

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
        register_patient_section(PatientSection("med_example.notes", "Notas", "med_example:notes", order=90))
        register_summary_panel(
            SummaryPanel(
                "med_example.notes", "Notas de exemplo", "med_example/summary_panel.html", order=90, context=_note_count
            )
        )
        # A highlight and a notice of the patient page, by the slots' names only (#175).
        contribute(
            SlotContribution(
                slot="med_patients.header_highlights",
                name="med_example.note_count",
                owner_app="med_example",
                label="Notas de exemplo",
                order=90,
                context=_note_highlight,
            )
        )
        contribute(
            SlotContribution(
                slot="med_patients.notices",
                name="med_example.keep_notice",
                owner_app="med_example",
                label="Nota para guardar",
                order=90,
                context=_keep_notice,
            )
        )
        # A highlight of the clinical strip and an action of the draft editor, by the slots' names only (#176).
        contribute(
            SlotContribution(
                slot="med_records.clinical_highlights",
                name="med_example.chart_note_count",
                owner_app="med_example",
                label="Notas clínicas de exemplo",
                order=90,
                context=_chart_note_highlight,
            )
        )
        contribute(
            SlotContribution(
                slot="med_records.encounter_draft_actions",
                name="med_example.draft_look",
                owner_app="med_example",
                label="Avaliação de exemplo desta consulta",
                order=90,
                context=_draft_look,
                url_name="med_example:draft_look",
            )
        )
        register_timeline_provider("med_example.notes", _notes_of)
        register_portal_patients("med_example.portal", _portal_patients)
        register_consent_purpose(ConsentPurpose("med_example.reminders", "Lembretes de exemplo"))
        register_retention_guard("med_example.keep", _keep)
        register_patient_data_provider("med_example.notes", lambda *, actor, patient_id: (("Notas de exemplo", "—"),))
        register_setup_step(SetupStep("med_example.board", "Exemplo", "med_example:notes_home", lambda **kw: True, 90))
        register_appointment_action(
            AppointmentAction("med_example.look", "Ver notas", "med_example:look", statuses=("arrived",), order=90)
        )
        register_section_type(
            SectionType(
                "med_example.eye_exam",
                "Exame oftalmológico de exemplo",
                (SectionField("visual_acuity", "Acuidade visual", "text"),),
            )
        )
        register_document_kind(DocumentKind("med_example.letter", "Carta de exemplo", "Para {{patient_name}}."))
        register_encounter_panel(
            EncounterPanel(
                "med_example.signature",
                "Assinatura de exemplo",
                template="med_example/encounter_panel.html",
                visible=lambda *, actor, encounter_id: True,
            )
        )
        register_document_panel(
            DocumentPanel("med_example.document", "Documento de exemplo", url_name="med_example:document_look")
        )
        register_consumable_provider("med_example.supplies", _supplies)
        register_charge_origin(ChargeOrigin("med_example", "Exemplo"))
        register_charge_panel(
            ChargePanel(
                "med_example.fiscal",
                "Nota de exemplo",
                template="med_example/charge_panel.html",
                order=90,
                context=_fiscal_situation,
            )
        )
        register_receipt_panel(
            ReceiptPanel("med_example.receipt", "Recibo de exemplo", url_name="med_example:receipt_look", order=90)
        )
