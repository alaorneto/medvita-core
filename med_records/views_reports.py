"""Pages of the exam reports (#358–#362, ADR-009): templates, editor, issue, correction, queue and PDF.

Every page calls only ``RecordsService``; a draft is seen by its author alone (anyone else gets 404,
as the service answers), the content never goes to an address, and the queue's filters carry only a
TUSS code, a ``sysid`` and dates.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from applications.med_patients.service_api import PatientService, clinic_page
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.confirm import Confirmation, confirmation_step

from . import forms as record_forms
from .slots import REPORT_PANELS
from .views import (
    _context,
    _key,
    _labs_url,
    _panels,
    _patient,
    _posted,
    _revision,
    _service,
    _settings_context,
    _strip_allergies,
    _uuid,
    _writable_chart_context,
    confirmation_page,
    conflict_text,
)

REPORT_CONFLICTS = ("issued", "discarded", "empty", "replaced", "not_issued", "correction_open", "not_current")


def report_conflict_text(error: Conflict) -> str:
    """The service's own sentence for the report's conflicts; the shared ones keep the pages' wording."""
    if error.code in REPORT_CONFLICTS:
        return str(error.detail)
    if error.code == "professional_required":
        return gettext("Só um profissional com conselho cadastrado na agenda emite o laudo.")
    return conflict_text(error)


# ------------------------------------------------------------------------ templates (#358)


def _template_archives(request: HttpRequest) -> tuple[tuple[Any, ...], Any]:
    """The archives the actor reads and the one of the page (``archive`` posted or in the query, else the first)."""
    archives = _service().archives(actor=request.user)
    if not archives:
        raise Http404
    chosen = request.POST.get("archive") or request.GET.get("archive") or ""
    return archives, next((item for item in archives if str(item.sysid) == chosen), archives[0])


@never_cache
@clinic_page()
def settings_report_templates(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Configurações › Prontuário › Modelos de laudo (#358): the clinic's templates of the archive and the apps'."""
    archives, archive = _template_archives(request)
    templates = _service().report_templates(actor=request.user, archive_id=archive.sysid, include_inactive=True)
    return render(
        request,
        "med_records/settings_report_templates.html",
        _settings_context(
            request,
            organization_id,
            "reports",
            archives=archives,
            archive=archive,
            own=[item for item in templates if item.source == "archive"],
            shipped=[item for item in templates if item.source == "app"],
        ),
    )


def _template_page(
    request: HttpRequest, organization_id: UUID, *, archive: Any, item: Any = None, archives: Any = ()
) -> HttpResponse:
    initial = {}
    if item is not None:
        texts = {name: text for name, _label, text in item.sections}
        initial = {
            "name": item.name,
            "exam_codes": ", ".join(item.exam_codes),
            "technique": texts.get("technique", ""),
            "findings": texts.get("findings", ""),
            "conclusion": texts.get("conclusion", ""),
            "phrases": "\n".join(item.phrases),
        }
    form = record_forms.ReportTemplateForm(_posted(request), initial=initial)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    if item is None:
                        _service().add_report_template(
                            actor=request.user,
                            archive_id=archive.sysid,
                            idempotency_key=_key(request),
                            **form.values(),
                        )
                    else:
                        _service().update_report_template(
                            actor=request.user,
                            template_id=item.sysid,
                            expected_revision=_revision(request),
                            **form.values(),
                        )
            except NotFound:
                raise Http404 from None
            except Forbidden:
                form.add_error(None, gettext("Só quem administra o arquivo clínico cadastra modelos de laudo."))
                status = 403
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, report_conflict_text(error))
            else:
                messages.success(request, gettext("Modelo de laudo salvo."))
                url = reverse("med_records:settings_report_templates", args=(organization_id,))
                return redirect(f"{url}?archive={archive.sysid}")
    return render(
        request,
        "med_records/settings_report_template.html",
        _settings_context(
            request,
            organization_id,
            "reports",
            form=form,
            item=item,
            archive=archive,
            archives=archives,
            idempotency_key=request.POST.get("idempotency_key") or uuid.uuid4().hex,
        ),
        status=status,
    )


@never_cache
@clinic_page()
def settings_report_template_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    archives, archive = _template_archives(request)
    return _template_page(request, organization_id, archive=archive, archives=archives)


def _clinic_template(request: HttpRequest, template_id: UUID) -> tuple[Any, Any]:
    try:
        item = _service().report_template(actor=request.user, template_id=template_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    archive = next((row for row in _service().archives(actor=request.user) if row.sysid == item.archive_id), None)
    if archive is None or not item.is_active:
        raise Http404
    return item, archive


@never_cache
@clinic_page()
def settings_report_template(request: HttpRequest, organization_id: UUID, template_id: UUID) -> HttpResponse:
    """A clinic's template changed in its own page (#358): saving writes the next version."""
    item, archive = _clinic_template(request, template_id)
    return _template_page(request, organization_id, archive=archive, item=item)


def _describe_template_deactivate(request: HttpRequest, organization_id: UUID, template_id: UUID) -> Confirmation:
    item, archive = _clinic_template(request, template_id)
    url = reverse("med_records:settings_report_templates", args=(organization_id,))
    return Confirmation(
        title=gettext("Desativar o modelo de laudo"),
        subject=item.name,
        message=gettext("O modelo sai do editor de laudos. Os laudos escritos com ele não mudam."),
        submit_label=gettext("Desativar"),
        cancel_url=f"{url}?archive={archive.sysid}",
        hidden={"revision": item.revision},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_template_deactivate)
@require_POST
def settings_report_template_deactivate(request: HttpRequest, organization_id: UUID, template_id: UUID) -> HttpResponse:
    _item, archive = _clinic_template(request, template_id)
    try:
        with transaction.atomic():
            _service().deactivate_report_template(
                actor=request.user, template_id=template_id, expected_revision=_revision(request)
            )
    except NotFound:
        raise Http404 from None
    except Forbidden:
        messages.error(request, gettext("Só quem administra o arquivo clínico cadastra modelos de laudo."))
    except Conflict as error:
        messages.error(request, report_conflict_text(error))
    else:
        messages.success(request, gettext("Modelo de laudo desativado."))
    url = reverse("med_records:settings_report_templates", args=(organization_id,))
    return redirect(f"{url}?archive={archive.sysid}")


# ------------------------------------------------------------------------ the report (#359, #361, #362)


def _order_choices(request: HttpRequest, chart_id: UUID) -> list[tuple[str, str]]:
    from django.utils import formats

    rows = _service().lab_orders(actor=request.user, chart_id=chart_id)
    return [
        (
            str(item.sysid),
            f"{item.code} · {formats.date_format(timezone.localtime(item.requested_at), 'SHORT_DATE_FORMAT')}",
        )
        for item in rows
        if item.status == "issued"
    ]


@never_cache
@clinic_page()
def report_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Start a report in the chart (#359): the template and, optionally, an issued order (``?order=`` picks it)."""
    context = _writable_chart_context(request, organization_id, chart_id)
    chart = context["chart"]
    templates = [
        item for item in _service().report_templates(actor=request.user, archive_id=chart.archive_id) if item.is_active
    ]
    orders = _order_choices(request, chart.sysid)
    initial = {"order": request.GET.get("order", "")} if request.GET.get("order") else {}
    form = record_forms.NewReportForm(_posted(request), templates=templates, orders=orders, initial=initial)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            order = form.cleaned_data["order"]
            try:
                with transaction.atomic():
                    info = _service().draft_report(
                        actor=request.user,
                        chart_id=chart.sysid,
                        template_ref=form.cleaned_data["template"],
                        order_id=_uuid(order) if order else None,
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            else:
                return redirect("med_records:report_edit", organization_id, info.header.sysid)
    return render(request, "med_records/report_new.html", {**context, "form": form}, status=status)


def _report_context(request: HttpRequest, organization_id: UUID, report_id: UUID, *, printing: bool = False) -> dict:
    try:
        info = _service().report(actor=request.user, report_id=report_id, printing=printing)
    except (NotFound, Forbidden):
        raise Http404 from None
    return _context(
        organization_id,
        info=info,
        header=info.header,
        patient=_patient(request, info.header.patient_id),
        idempotency_key=uuid.uuid4().hex,
    )


@never_cache
@clinic_page()
def report_view(request: HttpRequest, organization_id: UUID, report_id: UUID) -> HttpResponse:
    """The report (#359): its content, the seal, the images, the panels of other apps and the PDFs."""
    context = _report_context(request, organization_id, report_id)
    header = context["header"]
    context["strip_allergies"] = _strip_allergies(request, header.chart_id)
    issued = header.issued
    context["panels"] = _panels(request, organization_id, REPORT_PANELS, report_id=header.sysid) if issued else []
    context["pdfs"] = _service().report_pdfs(actor=request.user, report_id=header.sysid) if issued else ()
    return render(request, "med_records/report.html", context)


@never_cache
@clinic_page()
def report_print(request: HttpRequest, organization_id: UUID, report_id: UUID) -> HttpResponse:
    from applications.med_scheduling.service_api import SchedulingService

    context = _report_context(request, organization_id, report_id, printing=True)
    if not context["header"].issued:
        raise Http404
    try:
        context["practice"] = SchedulingService().practice(actor=request.user)
    except (NotFound, Forbidden):
        context["practice"] = None
    return render(request, "med_records/report_print.html", context)


@never_cache
@clinic_page()
def report_edit(request: HttpRequest, organization_id: UUID, report_id: UUID) -> HttpResponse:
    """The draft of a report, only its author's (#359): the exam, the values, the sections and the images."""
    context = _report_context(request, organization_id, report_id)
    info = context["info"]
    if not info.writable:
        return redirect("med_records:report", organization_id, report_id)
    images = _service().attachments(actor=request.user, chart_id=info.header.chart_id)
    form = record_forms.ReportForm(request.POST or None, info=info, images=images)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().update_report(
                        actor=request.user,
                        report_id=report_id,
                        exam_name=form.cleaned_data["exam_name"],
                        sections=form.section_texts(),
                        values=form.values(),
                        attachment_ids=_chosen_images(request, form.attachment_ids()),
                        expected_revision=_revision(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, report_conflict_text(error))
            else:
                action = request.POST.get("action") or "save"
                if action == "issue":
                    return redirect("med_records:report_issue", organization_id, report_id)
                if action.startswith("image_"):
                    messages.success(request, gettext("Imagens do laudo atualizadas."))
                else:
                    messages.success(request, gettext("Rascunho do laudo salvo."))
                return redirect("med_records:report_edit", organization_id, report_id)
    included = set(request.POST.getlist("attachments")) if form.is_bound else {str(i.sysid) for i in info.attachments}
    context.update(
        form=form,
        strip_allergies=_strip_allergies(request, info.header.chart_id),
        images=[
            {"item": item, "included": str(item.sysid) in included}
            for item in images
            if item.content_type in record_forms.REPORT_IMAGE_TYPES
        ],
    )
    return render(request, "med_records/report_edit.html", context, status=status)


def _chosen_images(request: HttpRequest, chosen: tuple[str, ...]) -> tuple[str, ...]:
    """The images of the report after "Incluir" or "Retirar" of one row (#464); the service checks each one."""
    kind, _sep, target = (request.POST.get("action") or "").partition(":")
    if kind == "image_add":
        return (*(item for item in chosen if item != target), str(_uuid(target)))
    if kind == "image_remove":
        return tuple(item for item in chosen if item != target)
    return chosen


def _describe_issue(request: HttpRequest, organization_id: UUID, report_id: UUID) -> Confirmation:
    """The review before issuing (#359): the content that will be sealed; only the author of the draft reaches it."""
    context = _report_context(request, organization_id, report_id)
    info, header = context["info"], context["header"]
    if not info.writable:
        raise Http404
    return Confirmation(
        title=gettext("Emitir o laudo"),
        eyebrow=header.code,
        subject=header.exam_name or header.template_name,
        message=gettext("Leia o laudo acima: ele é emitido como está."),
        submit_label=gettext("Emitir o laudo"),
        cancel_url=reverse("med_records:report_edit", args=(organization_id, report_id)),
        hidden={"revision": header.revision},
        template="med_records/report_issue.html",
        context={
            "info": info,
            "header": header,
            "patient": context["patient"],
            "organization_id": organization_id,
            "strip_allergies": _strip_allergies(request, header.chart_id),
            "cancel_label": gettext("Voltar ao rascunho"),
            "consequences": [
                gettext("O laudo emitido não muda mais nem é excluído."),
                gettext("Uma correção sai por uma retificação, que substitui este laudo."),
            ],
        },
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_issue)
@require_POST
def report_issue(request: HttpRequest, organization_id: UUID, report_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().issue_report(actor=request.user, report_id=report_id, expected_revision=_revision(request))
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        return confirmation_page(
            request, _describe_issue(request, organization_id, report_id), error=report_conflict_text(error), status=409
        )
    messages.success(request, gettext("Laudo emitido."))
    return redirect("med_records:report", organization_id, report_id)


def _describe_discard(request: HttpRequest, organization_id: UUID, report_id: UUID) -> Confirmation:
    context = _report_context(request, organization_id, report_id)
    header = context["header"]
    if not context["info"].writable:
        raise Http404
    return Confirmation(
        title=gettext("Descartar o rascunho do laudo"),
        eyebrow=header.code,
        subject=header.exam_name or header.template_name,
        message=gettext("O rascunho sai das listas e da fila; o código fica guardado. O pedido volta à fila."),
        submit_label=gettext("Descartar o rascunho"),
        cancel_url=reverse("med_records:report_edit", args=(organization_id, report_id)),
        hidden={"revision": header.revision},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_discard)
@require_POST
def report_discard(request: HttpRequest, organization_id: UUID, report_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            header = _service().discard_report(
                actor=request.user, report_id=report_id, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, report_conflict_text(error))
        return redirect("med_records:report", organization_id, report_id)
    messages.success(request, gettext("Rascunho do laudo descartado."))
    return HttpResponseRedirect(_labs_url(organization_id, header.patient_id, "reports"))


def _describe_rectify(request: HttpRequest, organization_id: UUID, report_id: UUID) -> Confirmation:
    context = _report_context(request, organization_id, report_id)
    header = context["header"]
    if not context["info"].can_rectify:
        raise Http404
    return Confirmation(
        title=gettext("Retificar o laudo"),
        eyebrow=header.code,
        subject=header.exam_name or header.template_name,
        message=gettext(
            "Um rascunho novo nasce com o conteúdo deste laudo. Emitido, ele substitui este, que continua "
            "guardado e legível, marcado como substituído."
        ),
        submit_label=gettext("Criar a retificação"),
        cancel_url=reverse("med_records:report", args=(organization_id, report_id)),
        hidden={"idempotency_key": uuid.uuid4().hex},
        reason_label=gettext("Motivo da retificação"),
        reason_required=True,
        reason_max_length=500,
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_rectify)
@require_POST
def report_rectify(request: HttpRequest, organization_id: UUID, report_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            info = _service().rectify_report(
                actor=request.user,
                report_id=report_id,
                reason=request.POST.get("reason", ""),
                idempotency_key=_key(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except (Conflict, InvalidInput) as error:
        text = (
            report_conflict_text(error)
            if isinstance(error, Conflict)
            else " ".join(message for messages_ in error.errors.values() for message in messages_)
        )
        messages.error(request, text)
        return redirect("med_records:report", organization_id, report_id)
    return redirect("med_records:report_edit", organization_id, info.header.sysid)


@clinic_page()
@require_POST
def report_pdf(request: HttpRequest, organization_id: UUID, report_id: UUID) -> HttpResponse:
    """Queue the PDF of an issued report (#362); the page lists it and its download when it is ready."""
    try:
        with transaction.atomic():
            _service().issue_report_pdf(actor=request.user, report_id=report_id, idempotency_key=_key(request))
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, report_conflict_text(error))
    else:
        messages.success(request, gettext("O PDF do laudo está sendo gerado; atualize a página em instantes."))
    return redirect("med_records:report", organization_id, report_id)


@require_GET
@clinic_page()
def report_pdf_download(request: HttpRequest, organization_id: UUID, report_id: UUID, pdf_id: UUID) -> HttpResponse:
    try:
        url = _service().report_pdf_url(actor=request.user, report_id=report_id, pdf_id=pdf_id)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    return redirect(url)


# ------------------------------------------------------------------------ the queue (#360)


def _day_start(day: Any) -> datetime | None:
    if day is None:
        return None
    return timezone.make_aware(datetime.combine(day, time.min))


def _queue_url(organization_id: UUID, item: Any, *, actor_id: Any, writable: bool) -> str:
    """Where the row's button leads: a new report of the order, or the own draft; none for what is not the actor's."""
    if item.kind == "draft":
        return (
            reverse("med_records:report_edit", args=(organization_id, item.sysid)) if item.author_id == actor_id else ""
        )
    if not writable:
        return ""
    return f"{reverse('med_records:report_new', args=(organization_id, item.chart_id))}?order={item.sysid}"


@never_cache
@clinic_page()
def reports_pending(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Laudos pendentes (#360): the issued orders with an exam to report and the open drafts, oldest first."""
    from datetime import timedelta

    from applications.med_scheduling.service_api import SchedulingService

    archives = _service().archives(actor=request.user)
    if not archives:
        raise Http404
    try:
        professionals = SchedulingService().professionals(actor=request.user)
    except (NotFound, Forbidden):
        professionals = ()
    authors = [(str(item.user_id), item.display_name) for item in professionals if item.user_id]
    form = record_forms.ReportFilterForm(request.GET or None, authors=authors)
    filters: dict[str, Any] = {}
    if form.is_bound and form.is_valid():
        data = form.cleaned_data
        until = data["ate"] + timedelta(days=1) if data["ate"] else None
        filters = {
            "exam_code": data["exame"],
            "author_id": _uuid(data["executante"]) if data["executante"] else None,
            "since": _day_start(data["de"]),
            "until": _day_start(until),
        }
    items = _service().pending_reports(actor=request.user, **filters) if not form.errors else ()
    names = {}
    patient_ids = tuple({item.patient_id for item in items})
    if patient_ids:
        try:
            names = {row.sysid: row for row in PatientService().summaries(actor=request.user, patient_ids=patient_ids)}
        except (NotFound, Forbidden):
            names = {}
    now = timezone.now()
    # The next step of each row (#464): the report of an order, in a chart the actor writes, or the own draft.
    writable = any(item.writable for item in archives)
    rows = [
        {
            "item": item,
            "patient": names.get(item.patient_id),
            "days": max(0, (now - item.since).days),
            "url": _queue_url(organization_id, item, actor_id=request.user.pk, writable=writable),
        }
        for item in items
    ]
    return render(
        request,
        "med_records/reports_pending.html",
        _context(organization_id, records_section="reports", form=form, rows=rows, filtered=bool(request.GET)),
    )
