"""The reference contributions of the example app to every interface slot of the four apps (#175-#179).

One contribution per slot the suite declares, by the slot's name only (``contribute``), without
importing the owner app's screens. Each ``context`` or ``visible`` authorizes through a service API:
the example app's own (``ExampleService.notes`` reads the board and the patient) or the owner's for
the subject (the chart, the encounter, the document, the appointment, the charge, the receipt). So a
person who does not read them, an organization that does not own the subject and a disabled app see
nothing, and a link carries only the organization and the subject's ``sysid``.
``tests/test_extension_points.py`` proves each one with the core's kit (``assert_slot_contract``).

| Slot | Contribution | Kind |
|---|---|---|
| ``med_patients.tabs`` | ``med_example.notes_tab`` (page code ``med_example.notes``) | tab |
| ``med_patients.summary`` | ``med_example.notes_panel`` (page code ``med_example.notes``) | panel |
| ``med_patients.header_highlights`` | ``med_example.note_count`` | highlight |
| ``med_patients.notices`` | ``med_example.keep_notice`` | notice |
| ``med_patients.actions`` | ``med_example.notes_action`` (page code ``med_example.notes``) | action |
| ``med_patients.privacy`` | ``med_example.notes_kept`` | panel |
| ``med_records.clinical_highlights`` | ``med_example.chart_note_count`` | highlight |
| ``med_records.chart_overview`` | ``med_example.chart_overview`` | panel |
| ``med_records.encounter_draft_actions`` | ``med_example.draft_look`` | action |
| ``med_records.encounter_panels`` | ``med_example.signature`` | panel |
| ``med_records.document_panels`` | ``med_example.document`` | panel |
| ``med_records.report_panels`` | ``med_example.report`` | panel |
| ``med_records.work_tabs`` | ``med_example.work_tab`` | tab |
| ``med_records.drafts`` | ``med_example.own_drafts`` | panel |
| ``med_records.template_tabs`` | ``med_example.template_tab`` | tab |
| ``med_records.chart_actions`` | ``med_example.chart_look`` | action |
| ``med_records.encounter_draft_panels`` | ``med_example.draft_notes`` | panel |
| ``med_records.sign_review`` | ``med_example.sign_along`` | panel |
| ``med_scheduling.appointment_actions`` | ``med_example.look`` | action (POST) |
| ``med_scheduling.appointment_panels`` | ``med_example.appointment_notes`` | panel |
| ``med_finance.charge_panels`` | ``med_example.fiscal`` | panel |
| ``med_finance.charge_side_panels`` | ``med_example.fiscal_side`` | panel |
| ``med_finance.receipt_panels`` | ``med_example.receipt`` | panel |
| ``med_finance.tabs`` | ``med_example.finance_tab`` | tab |
| ``med_finance.patient_views`` | ``med_example.patient_finance`` (page code ``med_example.notes``) | tab |
| ``med_patients.home_pending`` | ``med_example.home_board`` | panel (rows of a list) |
| ``med_patients.home_to_finish`` | ``med_example.home_to_finish`` | panel (rows of a list) |
| ``med_patients.home_month`` | ``med_example.home_month`` | highlight |
| ``med_scheduling.reception_highlights`` | ``med_example.practice_boards`` | highlight |
| ``med_scheduling.turn_highlights`` | ``med_example.turn_notes`` | highlight |
| ``med_scheduling.tabs`` | ``med_example.boards_tab`` | tab |
"""

from __future__ import annotations

from typing import Any
from uuid import UUID


def _notes(actor: Any, patient_id: UUID) -> tuple[Any, ...]:
    from .service_api import ExampleService

    return ExampleService().notes(actor=actor, patient_id=patient_id)


# ------------------------------------------------------------------------------ patient page (#175)


def _reads_notes(*, actor: Any, patient_id: UUID) -> bool:
    """``visible`` of the "Notas" tab and of "Ver notas" in the header: who reads the notes about the patient (NotFound hides it)."""
    _notes(actor, patient_id)
    return True


def _note_count(*, actor: Any, patient_id: UUID, request: Any = None) -> dict[str, Any]:
    """Context of the "Resumo" and "Privacidade" panels: how many notes, read by the app's own service (NotFound hides it)."""
    return {"note_count": len(_notes(actor, patient_id))}


def _note_highlight(*, request: Any, actor: Any, patient_id: UUID) -> Any:
    """Highlight of the patient header: how many notes, with a link to them (NotFound hides it)."""
    from skeleton.system.slots import Highlight

    return Highlight(
        label="Notas de exemplo",
        value=len(_notes(actor, patient_id)),
        tone="info",
        href_name="med_example:notes",
        href_args=("patient_id",),
    )


def _keep_notice(*, request: Any, actor: Any, patient_id: UUID) -> Any:
    """Notice below the patient header: a note marked to keep; nothing otherwise."""
    from skeleton.system.slots import Notice

    if not any(note.keep for note in _notes(actor, patient_id)):
        return None
    return Notice(tone="warning", title="Nota de exemplo marcada para guardar")


# ----------------------------------------------------------------------------- records screens (#176)


def _chart_note_highlight(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID) -> Any:
    """Highlight of the clinical strip: how many notes about the chart's patient (NotFound hides it)."""
    from skeleton.system.slots import Highlight

    return Highlight(label="Notas clínicas de exemplo", value=len(_notes(actor, patient_id)), tone="info")


def _chart_overview(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID) -> dict[str, Any] | None:
    """Panel of the chart tab: the chart read by the records service, then the notes about its patient."""
    from applications.med_records.service_api import RecordsService

    chart = RecordsService().chart(actor=actor, chart_id=chart_id)
    if chart.patient_id != patient_id:
        return None
    return {"note_count": len(_notes(actor, patient_id))}


def _draft_look(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID, encounter_id: UUID) -> None:
    """Action of the draft editor: enabled for who reads the notes; NotFound (no board) hides it."""
    _notes(actor, patient_id)


def _chart_look(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID) -> None:
    """Action of the chart's header (#464): for who reads the chart and the notes about its patient."""
    _chart_overview(request=request, actor=actor, patient_id=patient_id, chart_id=chart_id)


def _own_drafts(*, request: Any, actor: Any, organization_id: UUID) -> dict[str, Any] | None:
    """Panel of "Meus rascunhos" (#464): what the person started here; nothing for who reads no board."""
    from .service_api import ExampleService

    if not _reads_a_board(actor=actor, organization_id=organization_id):
        return None
    return {"note_count": len(ExampleService().boards(actor=actor))}


def _draft_notes(
    *, request: Any, actor: Any, patient_id: UUID, chart_id: UUID, encounter_id: UUID
) -> dict[str, Any] | None:
    """Panel beside the draft (#464): the chart is read first, then the notes about its patient."""
    return _chart_overview(request=request, actor=actor, patient_id=patient_id, chart_id=chart_id)


def _sign_along(*, request: Any, actor: Any, encounter_id: UUID) -> dict[str, Any]:
    """Panel of the review before signing (#464): the encounter and the notes are read first (NotFound hides it)."""
    from applications.med_records.service_api import RecordsService

    info = RecordsService().encounter(actor=actor, encounter_id=encounter_id)
    return {"note_count": len(_notes(actor, info.header.patient_id))}


def _signature(*, actor: Any, encounter_id: UUID, request: Any = None) -> dict[str, Any]:
    """Panel of the signed encounter: the seal checked by the records service, no clinical content.

    ``verify_encounter`` reads the archive and records nothing in the trail: whoever does not read
    it, or the encounter of another organization, gets NotFound, which hides the panel.
    """
    from applications.med_records.service_api import RecordsService

    RecordsService().verify_encounter(actor=actor, encounter_id=encounter_id)
    return {"encounter_id": encounter_id}


def _document(*, actor: Any, document_id: UUID, request: Any = None) -> dict[str, Any]:
    """Panel of the issued document: a link to the app's page, after the records service read the archive."""
    from applications.med_records.service_api import RecordsService

    RecordsService().verify_document(actor=actor, document_id=document_id)
    return {"document_id": document_id}


def _report(*, actor: Any, report_id: UUID, request: Any = None) -> dict[str, Any]:
    """Panel of the issued exam report (#359): the records service reads it first (a draft of another is NotFound)."""
    from applications.med_records.service_api import RecordsService

    info = RecordsService().report(actor=actor, report_id=report_id)
    return {"report_code": info.header.code}


# --------------------------------------------------------------------------- agenda and finance (#177)


def _look_fits(*, actor: Any, appointment_id: UUID) -> bool:
    """``visible`` of "Ver notas": an appointment that arrived, of a patient whose notes the actor reads."""
    from applications.med_scheduling.service_api import SchedulingService

    detail = SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
    if detail.appointment.status != "arrived":
        return False
    _notes(actor, detail.appointment.patient_id)
    return True


def _appointment_notes(*, actor: Any, appointment_id: UUID, request: Any = None) -> dict[str, Any]:
    """Panel of the appointment (#302): the appointment read by the agenda, then the notes of its patient."""
    from applications.med_scheduling.service_api import SchedulingService

    detail = SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
    return {"note_count": len(_notes(actor, detail.appointment.patient_id))}


def _fiscal_situation(*, actor: Any, charge_id: UUID, request: Any = None) -> dict[str, Any]:
    """Panel of the charge: what the app would read from its own service, after the cash desk's read."""
    from applications.med_finance.service_api import FinanceService

    FinanceService().charge(actor=actor, charge_id=charge_id)
    return {"situation": "Pendente", "charge_id": charge_id}


def _receipt(*, actor: Any, receipt_id: UUID, request: Any = None) -> dict[str, Any]:
    """Panel of the receipt: a link to the app's page, after the cash desk's read."""
    from applications.med_finance.service_api import FinanceService

    FinanceService().receipt(actor=actor, receipt_id=receipt_id)
    return {"receipt_id": receipt_id}


def _reads_a_desk(*, actor: Any, organization_id: UUID) -> bool:
    """``visible`` of the tab of the finance (#465): who reads a cash desk."""
    from applications.med_finance.service_api import FinanceService
    from skeleton.service_api.organizations import OrganizationService

    # The subject is the organization itself: another one than the context's shows nothing.
    if OrganizationService().current(actor=actor).sysid != organization_id:
        return False
    return bool(FinanceService().desks(actor=actor))


# --------------------------------------------------------------------------- the home (#460)


def _reads_a_board(*, actor: Any, organization_id: UUID) -> bool:
    """``visible`` on the home: who reads a board of this organization; it says whom the box is for."""
    from skeleton.tenancy.context import current_context

    from .service_api import ExampleService

    return organization_id == current_context().organization_id and bool(ExampleService().boards(actor=actor))


def _home_rows(*, request: Any, actor: Any, organization_id: UUID) -> dict[str, Any] | None:
    """Rows of a list of the home: the shape of the core's ``action-list.html``, without a patient."""
    from .service_api import ExampleService

    boards = ExampleService().boards(actor=actor)
    return {"rows": [{"title": f"Quadro de exemplo: {len(boards)}", "icon": "files"}]} if boards else None


def _home_month(*, request: Any, actor: Any, organization_id: UUID) -> Any:
    from skeleton.system.slots import Highlight

    from .service_api import ExampleService

    return Highlight(label="Quadros de exemplo", value=len(ExampleService().boards(actor=actor)))


def _practice_boards(*, request: Any, actor: Any, practice_id: UUID) -> Any:
    """Beside the counts of the reception (#319), after the practice is read: nothing for another practice."""
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.system.slots import Highlight

    from .service_api import ExampleService

    boards = ExampleService().boards(actor=actor)
    if not boards or SchedulingService().practice(actor=actor).sysid != practice_id:
        return None
    return Highlight(label="Quadros de exemplo", value=len(boards))


def _turn_notes(*, request: Any, actor: Any, appointment_id: UUID, patient_id: UUID) -> Any:
    """The patient in turn: how many notes, after the appointment and the notes are read (NotFound hides it)."""
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.system.slots import Highlight

    SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
    return Highlight(label="Notas de exemplo", value=len(_notes(actor, patient_id)))


def contributions() -> tuple[Any, ...]:
    """The contribution of the example app to each slot of the four apps, in the table's order."""
    from skeleton.system.slots import SlotContribution

    def made(slot: str, name: str, label: str, order: int = 90, **values: Any) -> SlotContribution:
        return SlotContribution(slot=slot, name=name, owner_app="med_example", label=label, order=order, **values)

    return (
        # One code on the patient page: the tab and the panel take the suffixes the page leaves out of it.
        made("med_patients.tabs", "med_example.notes_tab", "Notas", visible=_reads_notes, url_name="med_example:notes"),
        made(
            "med_patients.summary",
            "med_example.notes_panel",
            "Notas de exemplo",
            context=_note_count,
            template="med_example/summary_panel.html",
        ),
        made("med_patients.header_highlights", "med_example.note_count", "Notas de exemplo", context=_note_highlight),
        made("med_patients.notices", "med_example.keep_notice", "Nota para guardar", context=_keep_notice),
        made(
            "med_patients.actions",
            "med_example.notes_action",
            "Ver notas",
            visible=_reads_notes,
            url_name="med_example:notes",
        ),
        made(
            "med_patients.privacy",
            "med_example.notes_kept",
            "Notas guardadas",
            context=_note_count,
            template="med_example/summary_panel.html",
        ),
        made(
            "med_records.clinical_highlights",
            "med_example.chart_note_count",
            "Notas clínicas de exemplo",
            context=_chart_note_highlight,
        ),
        made(
            "med_records.chart_overview",
            "med_example.chart_overview",
            "Visão de exemplo",
            context=_chart_overview,
            template="med_example/summary_panel.html",
        ),
        made(
            "med_records.encounter_draft_actions",
            "med_example.draft_look",
            "Avaliação de exemplo desta consulta",
            context=_draft_look,
            url_name="med_example:draft_look",
        ),
        made(
            "med_records.work_tabs",
            "med_example.work_tab",
            "Quadros de exemplo",
            visible=_reads_a_board,
            url_name="med_example:notes_home",
        ),
        made(
            "med_records.drafts",
            "med_example.own_drafts",
            "Rascunhos de exemplo",
            context=_own_drafts,
            template="med_example/summary_panel.html",
        ),
        made(
            "med_records.template_tabs",
            "med_example.template_tab",
            "Modelos de exemplo",
            visible=_reads_a_board,
            url_name="med_example:notes_home",
        ),
        made(
            "med_records.chart_actions",
            "med_example.chart_look",
            "Nova nota de exemplo",
            context=_chart_look,
            url_name="med_example:chart_look",
        ),
        made(
            "med_records.encounter_draft_panels",
            "med_example.draft_notes",
            "Notas ao lado do rascunho",
            context=_draft_notes,
            template="med_example/summary_panel.html",
        ),
        made(
            "med_records.sign_review",
            "med_example.sign_along",
            "Vai junto de exemplo",
            context=_sign_along,
            template="med_example/summary_panel.html",
        ),
        made(
            "med_records.encounter_panels",
            "med_example.signature",
            "Assinatura de exemplo",
            order=100,
            context=_signature,
            template="med_example/encounter_panel.html",
        ),
        made(
            "med_records.document_panels",
            "med_example.document",
            "Documento de exemplo",
            order=100,
            context=_document,
            template="med_example/document_panel.html",
        ),
        made(
            "med_records.report_panels",
            "med_example.report",
            "Laudo de exemplo",
            order=100,
            context=_report,
            template="med_example/report_panel.html",
        ),
        made(
            "med_scheduling.appointment_actions",
            "med_example.look",
            "Ver notas",
            visible=_look_fits,
            url_name="med_example:look",
            method="post",
        ),
        made(
            "med_scheduling.appointment_panels",
            "med_example.appointment_notes",
            "Notas da consulta de exemplo",
            context=_appointment_notes,
            template="med_example/summary_panel.html",
        ),
        made(
            "med_finance.charge_panels",
            "med_example.fiscal",
            "Nota de exemplo",
            context=_fiscal_situation,
            template="med_example/charge_panel.html",
        ),
        made(
            "med_finance.charge_side_panels",
            "med_example.fiscal_side",
            "Resumo fiscal de exemplo",
            context=_fiscal_situation,
            template="med_example/charge_panel.html",
        ),
        made(
            "med_finance.tabs",
            "med_example.finance_tab",
            "Conferência de exemplo",
            visible=_reads_a_desk,
            url_name="med_example:notes_home",
        ),
        made(
            "med_finance.patient_views",
            "med_example.patient_finance",
            "Vista de exemplo",
            visible=_reads_notes,
            url_name="med_example:notes",
        ),
        made(
            "med_finance.receipt_panels",
            "med_example.receipt",
            "Recibo de exemplo",
            context=_receipt,
            template="med_example/receipt_panel.html",
        ),
        made(
            "med_patients.home_pending",
            "med_example.home_board",
            "Quadro de exemplo",
            order=900,
            visible=_reads_a_board,
            context=_home_rows,
            template="skeleton/web/components/action-list.html",
        ),
        made(
            "med_patients.home_to_finish",
            "med_example.home_to_finish",
            "Quadro de exemplo",
            visible=_reads_a_board,
            context=_home_rows,
            template="skeleton/web/components/action-list.html",
        ),
        made(
            "med_patients.home_month",
            "med_example.home_month",
            "Quadros de exemplo",
            visible=_reads_a_board,
            context=_home_month,
        ),
        made(
            "med_scheduling.reception_highlights",
            "med_example.practice_boards",
            "Quadros de exemplo",
            context=_practice_boards,
        ),
        made(
            "med_scheduling.turn_highlights",
            "med_example.turn_notes",
            "Notas de exemplo",
            context=_turn_notes,
        ),
        made(
            "med_scheduling.tabs",
            "med_example.boards_tab",
            "Quadros",
            visible=_reads_a_board,
            url_name="med_example:notes_home",
        ),
    )


def contribute_all() -> None:
    """Called in ``ready()``: every contribution of the table, by the slots' names only."""
    from skeleton.system.slots import contribute

    for contribution in contributions():
        contribute(contribution)
