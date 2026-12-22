"""Contributions of the records app to the patient page (tabs, summary panel, timeline, data report) and "Atender".

The "Prontuário" and "Exames" tabs and the allergies panel of the "Resumo" tab show only to who
reads some clinical archive; the timeline says only "Atendimento registrado", "Documento emitido",
"Exames pedidos", "Resultados lançados" and "Laudo emitido" (#362), never the kind of document, an
exam, a conclusion, a marker or a value; the
data report lists dates, codes and professionals of the records the actor reads, and only dates,
codes and situation of the lab orders and results. "Atender" (the slot
``med_scheduling.appointment_actions``, #177) shows on an appointment that arrived or is in
progress, read through the scheduling service, and becomes "Continuar atendimento" when the actor
already has the draft of the appointment (#199), whose conclusion warns about the open drafts. The highlight "Fora da faixa" (the slot
``med_records.clinical_highlights``, #189) counts the exams whose newest confirmed value, from any
set in use, is out of its range (#197), naming no marker and no value. #461: "Abrir o prontuário" in
the header of the patient and, in the privacy page, "Quem leu o prontuário" for who reads the trail.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.utils.translation import gettext, gettext_lazy, ngettext


def reads_an_archive(*, actor: Any, patient_id: UUID) -> bool:
    from .service_api import RecordsService

    return bool(RecordsService().archives(actor=actor))


def reads_patient_labs(*, actor: Any, patient_id: UUID) -> bool:
    """``visible`` of the "Exames" tab (#189): who reads some clinical archive, and the patient.

    The patient page already reads the patient first; the tab asks again so that, drawn anywhere,
    it never shows for a patient of another organization (``NotFound`` hides it).
    """
    from applications.med_patients.service_api import PatientService

    if not reads_an_archive(actor=actor, patient_id=patient_id):
        return False
    PatientService().summary(actor=actor, patient_id=patient_id)
    return True


# How many reads of the chart the privacy page of the patient shows; the trail page has them all.
RECENT_READS = 5

# The states in which "Atender" fits: the patient is here and the care has not ended.
ATTEND_STATUSES = ("arrived", "in_progress")


def _attending(actor: Any, appointment_id: UUID) -> tuple[bool, bool, UUID | None]:
    """Whether "Atender" fits the appointment's state, whether the actor already has its draft (#199), and its professional.

    The state is read by the scheduling service (NotFound hides the action); the draft by the records
    service, which counts it by the appointment, so who reads no archive simply has none.
    """
    from applications.med_scheduling.service_api import SchedulingService

    from .service_api import RecordsService

    detail = SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
    if detail.appointment.status not in ATTEND_STATUSES:
        return False, False, None
    drafts = RecordsService().appointment_drafts(actor=actor, appointment_id=appointment_id)
    return True, drafts.own_id is not None, detail.appointment.professional_id


def attend_fits(*, actor: Any, appointment_id: UUID) -> bool:
    """``visible`` of "Atender": the patient is here, the actor has no draft of it yet and is its professional (#218).

    The professional of the appointment's schedule (the one linked to the actor), who writes a
    clinical archive; an appointment of a room or equipment, without a professional, shows it to
    who writes one. Only presentation: ``start_encounter`` keeps authorizing the archive, so the
    reception, which writes none, is refused even by a direct post.
    """
    from applications.med_scheduling.service_api import SchedulingService

    from .service_api import RecordsService

    fits, own, professional_id = _attending(actor, appointment_id)
    if not fits or own:
        return False
    if not any(archive.writable for archive in RecordsService().archives(actor=actor)):
        return False
    if professional_id is None:
        return True
    mine = SchedulingService().my_professional(actor=actor)
    return mine is not None and mine.sysid == professional_id


def resume_fits(*, actor: Any, appointment_id: UUID) -> bool:
    """``visible`` of "Continuar atendimento" (#199): the actor's draft of the appointment is open."""
    fits, own, _professional = _attending(actor, appointment_id)
    return fits and own


def draft_warning(*, actor: Any, appointment_id: UUID) -> Any:
    """Before the appointment is concluded (#199): the drafts started from it, with a link to the actor's own.

    Only a state: the reception, which reads no clinical archive, reads "there is a draft" and no
    link; the author gets "Abrir o rascunho".
    """
    from applications.med_scheduling.service_api import CompletionWarning

    from .service_api import RecordsService

    drafts = RecordsService().appointment_drafts(actor=actor, appointment_id=appointment_id)
    if not drafts.count:
        return None
    message = ngettext(
        "Há um atendimento em rascunho, ainda não assinado, ligado a esta consulta.",
        "Há %(count)d atendimentos em rascunho, ainda não assinados, ligados a esta consulta.",
        drafts.count,
    ) % {"count": drafts.count}
    if drafts.own_id is None:
        return CompletionWarning(message=message)
    return CompletionWarning(
        message=gettext("O atendimento ainda está em rascunho e continua com você para assinar."),
        url_name="med_records:appointment_draft",
        link_label=gettext("Abrir o rascunho"),
    )


def summary_context(*, actor: Any, patient_id: UUID, request: Any = None) -> dict[str, Any]:
    """Active allergies (severe first) and medications in use, in the charts of the archives the actor reads (#136).

    Clinical content: the panel shows only to who reads a clinical archive (``reads_an_archive``),
    and ``chart_summary`` records the read in the trail of each chart.
    """
    from applications.med_patients.service_api import PatientService

    from .service_api import RecordsService

    # The panel loads in a request of its own (#311): the patient is read first, so one the actor does
    # not read answers NotFound, as one that does not exist (the core answers 404 for both).
    PatientService().summary(actor=actor, patient_id=patient_id)
    service = RecordsService()
    charts = service.charts_for_patient(actor=actor, patient_id=patient_id)
    allergies: list[Any] = []
    medications: list[Any] = []
    for chart in charts[:5]:
        summary = service.chart_summary(actor=actor, chart_id=chart.sysid)
        allergies += summary.allergies
        medications += summary.medications
    allergies.sort(key=lambda row: (row.severity != "severe", row.substance.casefold()))
    return {
        "patient_id": patient_id,
        "has_chart": bool(charts),
        "chart_id": charts[0].sysid if charts else None,
        "allergies": tuple(allergies),
        "medications": tuple(medications),
    }


def reads_a_trail(*, actor: Any, patient_id: UUID) -> bool:
    """``visible`` of "Quem leu o prontuário" (#461): who reads the trail of some chart of the patient (ADR-007, #202)."""
    from .service_api import RecordsService

    charts = RecordsService().charts_for_patient(actor=actor, patient_id=patient_id)
    return any(chart.can_read_access_log for chart in charts)


def reads_context(*, actor: Any, patient_id: UUID, request: Any = None) -> dict[str, Any]:
    """The last reads of the patient's charts, by who (#461): the person, when and what kind, never the content.

    Only the charts whose trail the actor reads: ``access_log`` authorizes each again. The whole trail
    stays in its own page.
    """
    from applications.med_patients.service_api import PatientService, clinic_timezone
    from skeleton.service_api import Forbidden, InvalidInput
    from skeleton.service_api.identity import IdentityService

    from .service_api import RecordsService

    PatientService().summary(actor=actor, patient_id=patient_id)
    service = RecordsService()
    charts = [
        chart
        for chart in service.charts_for_patient(actor=actor, patient_id=patient_id)[:5]
        if chart.can_read_access_log
    ]
    archives = {archive.sysid: archive.name for archive in service.archives(actor=actor)}
    entries = [
        entry
        for chart in charts
        for entry in service.access_log(actor=actor, chart_id=chart.sysid, page_size=RECENT_READS).items
    ]
    entries = sorted(entries, key=lambda entry: entry.at, reverse=True)[:RECENT_READS]
    try:
        found = IdentityService().people(
            actor=actor, user_ids=tuple(dict.fromkeys(entry.actor_id for entry in entries))
        )
    except (Forbidden, InvalidInput):
        found = ()
    return {
        "entries": entries,
        "people": {str(person.sysid): person.display_name for person in found},
        "charts": [{"sysid": chart.sysid, "archive": archives.get(chart.archive_id, "")} for chart in charts],
        "zone": clinic_timezone(actor=actor).name,
    }


def labs_highlight(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID) -> Any:
    """The highlight "Fora da faixa: N exames" in the clinical strip, from the newest value of each exam (#189, #197).

    Only who reads the chart sees it (``NotFound`` hides it); nothing to show without a confirmed
    set or with every result in range. No marker, value or range leaves the records service.
    """
    from skeleton.system.slots import Highlight

    from .service_api import RecordsService

    summary = RecordsService().lab_latest_summary(actor=actor, chart_id=chart_id)
    if summary is None or not summary.out_of_range:
        return None
    count = summary.out_of_range
    return Highlight(
        label=gettext("Fora da faixa"),
        value=count,
        unit=ngettext("exame", "exames", count),
        tone="warning",
        detail=gettext("No último valor de cada exame"),
        href_name="med_records:patient_labs",
        href_args=("patient_id",),
    )


def _readable(actor: Any, model: type, patient_id: UUID, *, clinical: bool = True) -> Any:
    """The sealed rows of the patient the actor reads: clinically (#218), or by the container for the data report.

    The data subject report carries only the date, the code and the professional of each record, no
    clinical content, and is made by whom manages the patient registry (an administrator, who reads
    no chart): it lists the records by the container's rule so the person gets them all.
    """
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import authorized_queryset

    from . import common

    try:
        rows = (
            common.authorized(model, user=actor, action="read")
            if clinical
            else authorized_queryset(model, user=actor, action="read")
        )
        return rows.filter(patient_id=patient_id, sealed_at__isnull=False)
    except PermissionDenied:
        return model.objects.none()


def timeline_provider(*, actor: Any, patient_id: UUID, before: datetime | None, limit: int) -> tuple[Any, ...]:
    from applications.med_patients.service_api import TimelineEntry

    from .models import ClinicalDocument, Encounter, ExamReport, LabOrder, LabResultSet

    size = max(0, int(limit))
    encounters = _readable(actor, Encounter, patient_id)
    documents = _readable(actor, ClinicalDocument, patient_id)
    orders = _readable(actor, LabOrder, patient_id)
    results = _readable(actor, LabResultSet, patient_id)
    reports = _readable(actor, ExamReport, patient_id).filter(status=ExamReport.Status.ISSUED)
    if before is not None:
        encounters = encounters.filter(sealed_at__lte=before)
        documents = documents.filter(sealed_at__lte=before)
        orders = orders.filter(sealed_at__lte=before)
        results = results.filter(sealed_at__lte=before)
        reports = reports.filter(sealed_at__lte=before)
    entries = [
        TimelineEntry(
            at=row.sealed_at,
            source="med_records.records",
            kind="encounter",
            title=gettext("Atendimento registrado"),
            url_name="med_records:encounter",
            url_args=(str(row.pk),),
        )
        for row in encounters.order_by("-sealed_at", "-sysid").only("sysid", "sealed_at")[:size]
    ] + [
        TimelineEntry(
            at=row.sealed_at,
            source="med_records.records",
            kind="document",
            title=gettext("Documento emitido"),
            url_name="med_records:document",
            url_args=(str(row.pk),),
        )
        for row in documents.order_by("-sealed_at", "-sysid").only("sysid", "sealed_at")[:size]
    ]
    # #189: an issued lab order and a confirmed result set say only that they happened.
    entries += [
        TimelineEntry(
            at=row.sealed_at,
            source="med_records.records",
            kind="lab_order",
            title=gettext("Exames pedidos"),
            url_name="med_records:lab_order",
            url_args=(str(row.pk),),
        )
        for row in orders.order_by("-sealed_at", "-sysid").only("sysid", "sealed_at")[:size]
    ] + [
        TimelineEntry(
            at=row.sealed_at,
            source="med_records.records",
            kind="lab_results",
            title=gettext("Resultados lançados"),
            url_name="med_records:lab_results",
            url_args=(str(row.pk),),
        )
        for row in results.order_by("-sealed_at", "-sysid").only("sysid", "sealed_at")[:size]
    ]
    # #362: an issued report says only that it was issued: no exam, no conclusion.
    entries += [
        TimelineEntry(
            at=row.sealed_at,
            source="med_records.records",
            kind="report",
            title=gettext("Laudo emitido"),
            url_name="med_records:report",
            url_args=(str(row.pk),),
        )
        for row in reports.order_by("-sealed_at", "-sysid").only("sysid", "sealed_at")[:size]
    ]
    return tuple(sorted(entries, key=lambda entry: entry.at, reverse=True)[:size])


def data_provider(*, actor: Any, patient_id: UUID) -> tuple[tuple[str, str], ...]:
    """Date, code and professional of each signed encounter and issued document the actor reads.

    Lab orders, result sets (#189) and exam reports (#362) give only the date, the code and the
    situation: no marker, value, range, exam or conclusion. The clinical content is not in the automatic report: the professional hands
    over the copy of the chart by printing the records (docs/compliance.md).
    """
    from .models import ClinicalDocument, Encounter, ExamReport, LabOrder, LabResultSet

    lines = []
    for row in _readable(actor, Encounter, patient_id, clinical=False).order_by("occurred_at", "sysid")[:500]:
        lines.append(
            (gettext("Atendimento %(code)s") % {"code": row.code}, f"{row.occurred_at:%Y-%m-%d} · {row.author_name}")
        )
    for row in _readable(actor, ClinicalDocument, patient_id, clinical=False).order_by("issued_at", "sysid")[:500]:
        lines.append(
            (gettext("Documento %(code)s") % {"code": row.code}, f"{row.issued_at:%Y-%m-%d} · {row.author_name}")
        )
    for row in _readable(actor, LabOrder, patient_id, clinical=False).order_by("requested_at", "sysid")[:500]:
        lines.append(
            (
                gettext("Pedido de exames %(code)s") % {"code": row.code},
                f"{row.requested_at:%Y-%m-%d} · {gettext('Emitido')}",
            )
        )
    sets = list(_readable(actor, LabResultSet, patient_id, clinical=False).order_by("collected_on", "sysid")[:500])
    corrections = {row.supersedes_id: row.code for row in sets if row.supersedes_id is not None}
    for row in sets:
        if row.pk in corrections:
            situation = gettext("Corrigido por %(code)s") % {"code": corrections[row.pk]}
        else:
            situation = gettext("Confirmado")
        lines.append(
            (
                gettext("Resultados de exames %(code)s") % {"code": row.code},
                f"{row.collected_on:%Y-%m-%d} · {situation}",
            )
        )
    reports = list(_readable(actor, ExamReport, patient_id, clinical=False).order_by("issued_at", "sysid")[:500])
    replaced = {row.replaces_id: row.code for row in reports if row.replaces_id is not None}
    for row in reports:
        if row.pk in replaced:
            situation = gettext("Substituído por %(code)s") % {"code": replaced[row.pk]}
        else:
            situation = gettext("Emitido")
        lines.append((gettext("Laudo %(code)s") % {"code": row.code}, f"{row.issued_at:%Y-%m-%d} · {situation}"))
    return tuple(lines)


def register() -> None:
    from applications.med_patients.service_api import register_patient_data_provider, register_timeline_provider
    from applications.med_scheduling.service_api import register_completion_warning
    from skeleton.system.slots import SlotContribution, contribute

    # The tab and the "Resumo" panel of the patient page (slots of med_patients, #175), both only for
    # who reads a clinical archive: the reception sees neither.
    contribute(
        SlotContribution(
            slot="med_patients.tabs",
            name="med_records.chart",
            owner_app="med_records",
            label=gettext_lazy("Prontuário"),
            order=30,
            visible=reads_an_archive,
            url_name="med_records:patient_section",
        )
    )
    # #189: the "Exames" tab, right after "Prontuário", under the same rule: who reads no clinical archive
    # (the reception, the finance) does not see it, and its page answers 404 to them.
    contribute(
        SlotContribution(
            slot="med_patients.tabs",
            name="med_records.labs",
            owner_app="med_records",
            label=gettext_lazy("Exames"),
            order=34,
            visible=reads_patient_labs,
            url_name="med_records:patient_labs",
        )
    )
    contribute(
        SlotContribution(
            slot="med_patients.summary",
            name="med_records.allergies",
            owner_app="med_records",
            label=gettext_lazy("Alergias e medicamentos"),
            # Before the agenda (#461): what a professional looks for first, on a phone too.
            order=5,
            visible=reads_an_archive,
            context=summary_context,
            template="med_records/_summary_panel.html",
            # Drawn after the page, in a request of its own (#311): the patient opens at once.
            deferred=True,
        )
    )
    # #461: "Abrir o prontuário" in the patient's header, and who read the chart in its privacy page.
    contribute(
        SlotContribution(
            slot="med_patients.actions",
            name="med_records.open_chart_action",
            owner_app="med_records",
            label=gettext_lazy("Abrir o prontuário"),
            order=20,
            visible=reads_an_archive,
            url_name="med_records:patient_section",
        )
    )
    contribute(
        SlotContribution(
            slot="med_patients.privacy",
            name="med_records.reads",
            owner_app="med_records",
            label=gettext_lazy("Quem leu o prontuário"),
            order=10,
            visible=reads_a_trail,
            context=reads_context,
            template="med_records/_privacy_reads.html",
            deferred=True,
        )
    )
    # "Atender" on the appointment page and the reception board (slot of med_scheduling, #177): a POST
    # with CSRF to the records app, which reauthorizes; the same order and label as before.
    contribute(
        SlotContribution(
            slot="med_scheduling.appointment_actions",
            name="med_records.attend",
            owner_app="med_records",
            label=gettext_lazy("Atender"),
            order=10,
            visible=attend_fits,
            url_name="med_records:attend",
            method="post",
        )
    )
    # #189: how many results of the newest confirmed set are out of their range, in the clinical strip of
    # the records' own screens; the context reads the chart through the records service (default deny).
    contribute(
        SlotContribution(
            slot="med_records.clinical_highlights",
            name="med_records.labs_out_of_range",
            owner_app="med_records",
            label=gettext_lazy("Exames fora da faixa"),
            order=50,
            context=labs_highlight,
        )
    )
    # #199: the same route when the actor already has the draft of the appointment, under its own name.
    contribute(
        SlotContribution(
            slot="med_scheduling.appointment_actions",
            name="med_records.resume",
            owner_app="med_records",
            label=gettext_lazy("Continuar atendimento"),
            order=10,
            visible=resume_fits,
            url_name="med_records:attend",
            method="post",
        )
    )
    register_completion_warning("med_records.open_draft", draft_warning)
    register_timeline_provider("med_records.records", timeline_provider)
    register_patient_data_provider("med_records.records", data_provider)
