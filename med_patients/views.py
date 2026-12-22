"""Pages and REST API of the patients app: every read and write goes through PatientService.

An unreadable or foreign patient answers 404 (the service says NotFound); a write without the
right answers 403 on the API and a message on the pages; a stale revision comes back as a
readable message. Validation errors are put on the form fields; they never echo the value.
"""

from __future__ import annotations

import logging
import posixpath
import uuid
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.html import format_html, linebreaks
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.safestring import mark_safe
from django.utils.translation import gettext, gettext_lazy, gettext_noop
from django.views.decorators.http import require_GET, require_POST
from rest_framework.response import Response

from skeleton.api.openapi import Operation, results
from skeleton.api.views import request_fields
from skeleton.common.markdown import MarkdownTooLong, render_html
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.confirm import Confirmation, confirmation_step

from . import forms as patient_forms
from .api_support import SCOPE_READ, SCOPE_WRITE, ScopedAPI, cursor_page, dto_schema
from .clock import clinic_page
from .models import Patient
from .pickers import live_patients_response
from .service_api import (
    CoverageInfo,
    CoverageInput,
    GuardianInfo,
    GuardianInput,
    PatientInfo,
    PatientInput,
    PatientService,
    PatientSummary,
    age_on,
    clinic_today,
)
from .templatetags.med_patients_labels import patient_section_title

logger = logging.getLogger(__name__)
PAGE_SIZE = 25
INPUT_FIELDS = tuple(PatientInput.__dataclass_fields__)


def confirmation_page(
    request: HttpRequest, confirmation: Confirmation, *, error: Any = "", status: int = 200
) -> HttpResponse:
    """The confirmation page of an action, again, with the reason it was refused (#119).

    The core's ``confirmation_step`` shows it on GET; a POST refused by the service (revision, state)
    shows it once more with the message, from the same ``Confirmation`` and the same template.
    """
    return render(
        request,
        confirmation.template,
        {
            "title": confirmation.title,
            "message": confirmation.message,
            "submit_label": confirmation.submit_label,
            "cancel_url": confirmation.cancel_url,
            "subject_label": confirmation.subject,
            "eyebrow": confirmation.eyebrow,
            "hidden": sorted(confirmation.hidden.items()),
            "reason_label": confirmation.reason_label,
            "reason_required": confirmation.reason_required,
            "error": error,
            **confirmation.context,
        },
        status=status,
    )


def _service() -> PatientService:
    return PatientService()


def conflict_text(error: Conflict) -> str:
    texts = {
        "stale_revision": gettext("O cadastro mudou desde que a página abriu. Atualize a página e tente de novo."),
        "integrity_conflict": gettext("Já existe um paciente vivo com este CPF."),
        "processing_restricted": gettext("O tratamento dos dados deste paciente está restrito: o cadastro não muda."),
        "anonymized": gettext("Paciente anonimizado: o cadastro é somente leitura."),
        "already_granted": gettext("Já existe um consentimento vigente para esta finalidade."),
        "already_revoked": gettext("Este consentimento já foi revogado."),
        "already_set_up": gettext("A organização já tem um cadastro de pacientes."),
        "retention": gettext("A guarda legal impede excluir este paciente."),
        "live_references": gettext("O paciente ainda é usado por outra app e não pode ser excluído."),
        "import_state": gettext("A importação já está em outra etapa."),
    }
    return texts.get(error.code, gettext("A operação conflita com o estado atual."))


def _conflict_field(error: Conflict) -> str | None:
    """The field a conflict of the registration is about: a CPF already used goes to the CPF (#158)."""
    return "cpf" if error.code == "integrity_conflict" else None


def _messages_of(error: InvalidInput) -> str:
    return " ".join(text for texts in error.errors.values() for text in texts)


def _revision(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("revision", ""))
    except ValueError:
        return 0


def _key(request: HttpRequest) -> str:
    return (request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex


def _bad_request(request: HttpRequest, organization_id: UUID, detail: str) -> HttpResponse:
    return render(
        request, "med_patients/bad_request.html", {"organization_id": organization_id, "detail": detail}, status=400
    )


def _patient_or_404(request: HttpRequest, patient_id: UUID) -> Any:
    try:
        return _service().get(actor=request.user, patient_id=patient_id)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None


def _tabs(request: HttpRequest, organization_id: UUID, patient: Any, active: str) -> list[dict[str, Any]]:
    tabs = []
    for tab in _service().page_tabs(actor=request.user, patient_id=patient.sysid):
        try:
            url = reverse(tab.url_name, args=(organization_id, patient.sysid))
        except NoReverseMatch:
            continue
        tabs.append({"code": tab.code, "label": tab.label, "icon": tab.icon, "url": url, "current": tab.code == active})
    return tabs


# The pages under the "Cadastro" tab (#149): its own row of sub-tabs, the tab Cadastro marked on each.
REGISTRATION_TABS = (
    ("registration", "med_patients:registration", gettext_noop("Dados pessoais"), "patient_registration"),
    ("guardians", "med_patients:guardians", gettext_noop("Responsáveis"), "guardians"),
    ("coverages", "med_patients:coverages", gettext_noop("Convênios"), "coverages"),
    ("consents", "med_patients:consents", gettext_noop("Consentimentos"), "consents"),
    # Only for who manages the access to the registry (#461): PatientService.manages_privacy.
    ("privacy", "med_patients:privacy", gettext_noop("Privacidade"), "privacy"),
)
# The views of the "Resumo" tab (#461): the timeline is one of them.
SUMMARY_TABS = (
    ("summary", "med_patients:detail", gettext_noop("Resumo"), "overview"),
    ("timeline", "med_patients:timeline", gettext_noop("Linha do tempo"), "timeline"),
)
REGISTRATION_CODES = frozenset(code for code, *_rest in REGISTRATION_TABS)
SUMMARY_CODES = frozenset(code for code, *_rest in SUMMARY_TABS)
# What each view shows, in the header after the patient's data.
VIEW_DESCRIPTIONS = {
    "timeline": gettext_noop("Tudo o que foi registrado, do mais recente ao mais antigo"),
    "guardians": gettext_noop("Quem responde pelo paciente ou o acompanha"),
    "coverages": gettext_noop("Convênios com validade e carteirinha"),
    "consents": gettext_noop("O que o paciente autorizou"),
    "privacy": gettext_noop("Cópia dos dados, restrição de uso e anonimização"),
}


def _edit_action(organization_id: UUID, patient_id: UUID, **marks: Any) -> dict[str, Any]:
    return {
        "label": gettext("Alterar cadastro"),
        "url": reverse("med_patients:edit", args=(organization_id, patient_id)),
        "icon": "patient_registration",
        **marks,
    }


def _header_actions(request: HttpRequest, organization_id: UUID, header: Any, active: str) -> list[dict[str, Any]]:
    """The buttons of the header of this app's pages (#461).

    About the whole patient, what the apps offer to do next (the slot ``med_patients.actions``), the first as
    the main one; in Cadastro, the change of the registration. Each page of a list adds its own "Incluir …".
    """
    own = header.writable and not header.anonymized
    actions: list[dict[str, Any]] = []
    if active in SUMMARY_CODES:
        for action in _service().page_actions(actor=request.user, patient_id=header.sysid):
            try:
                url = reverse(action.url_name, args=(organization_id, header.sysid))
            except NoReverseMatch:
                continue
            actions.append({"label": action.label, "url": url, "icon": action.icon, "primary": not actions})
        if own:
            actions.append(_edit_action(organization_id, header.sysid, more=len(actions) > 1))
    elif own and active == "registration":
        status = {
            "label": gettext("Alterar situação"),
            "url": reverse("med_patients:status", args=(organization_id, header.sysid)),
            "action_icon": "refresh",
            "more": True,
        }
        actions += [status, _edit_action(organization_id, header.sysid, primary=True)]
    elif own and active != "privacy":
        actions.append(_edit_action(organization_id, header.sysid))
    return actions


def patient_context(request: HttpRequest, organization_id: UUID, patient: Any, active: str) -> dict[str, Any]:
    """Header and tabs of a patient page (``med_patients/_patient_header.html``, the same in every app).

    A page under Cadastro (``REGISTRATION_TABS``) marks the tab Cadastro and gets its views below the tabs;
    the timeline is a view of Resumo in the same way (#461).
    """
    try:
        header = _service().header(actor=request.user, patient_id=patient.sysid)
    except (NotFound, Forbidden):
        raise Http404 from None
    tab, views, views_label = active, (), ""
    if active in REGISTRATION_CODES:
        tab, views_label = "registration", gettext("Seções do cadastro")
        private = _service().manages_privacy(actor=request.user, patient_id=header.sysid)
        views = tuple(view for view in REGISTRATION_TABS if view[0] != "privacy" or private)
    elif active in SUMMARY_CODES:
        tab, views, views_label = "summary", SUMMARY_TABS, gettext("Vistas do resumo")
    return {
        "organization_id": organization_id,
        "patient": patient,
        "patient_header": header,
        "header_description": gettext(VIEW_DESCRIPTIONS[active]) if active in VIEW_DESCRIPTIONS else "",
        "header_actions": _header_actions(request, organization_id, header, active),
        "tabs": _tabs(request, organization_id, patient, tab),
        "subtabs": [
            {
                "label": gettext(label),
                "icon": icon,
                "url": reverse(name, args=(organization_id, header.sysid)),
                "current": code == active,
            }
            for code, name, label, icon in views
        ],
        "subtabs_label": views_label,
    }


def _input(data: dict[str, Any]) -> PatientInput:
    values = {name: ("" if value is None else value) for name, value in data.items() if name != "birth_date"}
    return PatientInput(**values, birth_date=data.get("birth_date"))


def booking_return(request: HttpRequest, organization_id: UUID) -> str:
    """The booking page to go back to after creating a patient (#130), or "" when there is none.

    Only a local path under this organization's booking page is accepted: anything else (another
    host, ``//host``, a scheme, another app, a path that climbs out with ``..``) is ignored.
    """
    value = (request.POST.get("next") or request.GET.get("next") or "")[:2000]
    prefix = f"/o/{organization_id}/apps/med_scheduling/book/"
    if not value.startswith(prefix) or "\\" in value or any(ord(char) < 32 for char in value):
        return ""
    if not url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return ""
    path = unquote(urlsplit(value).path)  # A browser reads %2e%2e as "..".
    if not path.startswith(prefix) or posixpath.normpath(path).rstrip("/") != path.rstrip("/"):
        return ""
    return value


def with_patient(url: str, patient_id: UUID) -> str:
    """``url`` with ``patient=<sysid>``, keeping its other parameters (a previous ``patient`` is replaced)."""
    parts = urlsplit(url)
    query = [(name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True) if name != "patient"]
    return urlunsplit(parts._replace(query=urlencode([*query, ("patient", str(patient_id))])))


# ------------------------------------------------------------------------------------- pages


@clinic_page()
def patient_list(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The registry's patients; the search goes by POST, marked ``form=search`` (#147).

    A name or a CPF never lands in the URL, the history or a server log: with a term, the next
    page is a form that sends it back; without one, the status filter and the pages are links.
    A ``q`` in the query string is ignored. Each row brings the end of a phone and, found by a
    guardian's name, that guardian (#220).
    """
    searching = request.method == "POST" and request.POST.get("form") == "search"
    source = request.POST if searching else request.GET
    query = source.get("q", "").strip()[:200] if searching else ""
    status = source.get("status") or None
    try:
        registries = _service().registries(actor=request.user)
        found = _service().lookup(
            actor=request.user,
            query=query,
            status=status,
            cursor=source.get("cursor") or None,
            page_size=PAGE_SIZE,
        )
    except InvalidInput:
        return _bad_request(request, organization_id, gettext("Filtro ou página inválida."))
    except (Forbidden, NotFound):
        raise Http404 from None
    page = found.page
    today = clinic_today(actor=request.user)
    kept = {"status": status} if status else {}
    can_create = any(registry.writable for registry in registries)
    manages = _manages_access(request)
    next_url = "?" + urlencode({**kept, "cursor": page.next_cursor}) if page.next_cursor and not query else ""
    return render(
        request,
        "med_patients/list.html",
        {
            "organization_id": organization_id,
            "page": page,
            # Core 03 (#321): the age beside the birth date, on the clinic's day.
            "rows": [{"hit": hit, "age": age_on(hit.patient.birth_date, today)} for hit in page.items],
            "next_url": next_url,
            "next_cursor": page.next_cursor if query else "",
            "query": query,
            "short_phone": found.kind == "short_phone",
            "status": status or "",
            "statuses": Patient.Status.choices,
            "can_create": can_create,
            "has_registry": bool(registries),
            # #461: nobody registered yet: the page offers the two ways to begin instead of an empty table.
            "first_use": bool(registries) and not (page.items or query or status or source.get("cursor")),
            "can_set_up_clinic": manages,
            # The routine leads to Configurações › Pacientes only by these explicit links (#241), in the "…" menu
            # (#461): each for who the page it opens accepts.
            "import_url": reverse("med_patients:settings-import-new", args=(organization_id,)) if can_create else "",
            "configure_url": reverse("med_patients:settings-registry", args=(organization_id,)) if manages else "",
        },
    )


def _manages_access(request: HttpRequest) -> bool:
    """Whether the person opens the setup pages (the organization's ``access.manage``, as the service asks)."""
    from skeleton.service_api.access import AccessService

    return "access.manage" in AccessService().capabilities(actor=request.user)


def _settings_tab(request: HttpRequest, organization_id: UUID) -> str:
    """The first tab of Configurações › Pacientes the person opens, or "" (#241).

    Cadastro is for who manages the access (as the setup); Importação for who writes in a registry
    (as the import itself).
    """
    if _manages_access(request):
        return reverse("med_patients:settings-registry", args=(organization_id,))
    try:
        registries = _service().registries(actor=request.user)
    except (Forbidden, NotFound):
        registries = ()
    if any(registry.writable for registry in registries):
        return reverse("med_patients:settings-imports", args=(organization_id,))
    return ""


@clinic_page()
def patient_create(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    form = patient_forms.NewPatientForm(request.POST or None)
    next_url = booking_return(request, organization_id)
    duplicates: tuple[Any, ...] = ()
    same_cpf = False
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            data = form.cleaned_data
            try:
                # The same CPF is never a second patient (it is unique among the living, ADR-005):
                # the page names whose it is and offers no "mesmo assim" (#220).
                if data["cpf"]:
                    duplicates = _service().find_duplicates(actor=request.user, cpf=data["cpf"])
                    same_cpf = bool(duplicates)
                if same_cpf:
                    form.add_error(
                        "cpf",
                        gettext("Mesmo CPF de %(code)s. Abra esse cadastro ou corrija o CPF.")
                        % {"code": duplicates[0].code},
                    )
                elif not request.POST.get("confirm_duplicates"):
                    duplicates = _service().find_duplicates(
                        actor=request.user, full_name=data["full_name"], birth_date=data["birth_date"]
                    )
                if duplicates:
                    status = 400 if same_cpf else 200
                else:
                    with transaction.atomic():
                        patient = _service().create(
                            actor=request.user, data=_input(data), idempotency_key=_key(request)
                        )
                    messages.success(request, gettext("Paciente cadastrado."))
                    if next_url:
                        return redirect(with_patient(next_url, patient.sysid))
                    return redirect("med_patients:detail", organization_id, patient.sysid)
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(_conflict_field(error), conflict_text(error))
    return render(
        request,
        "med_patients/form.html",
        {
            "organization_id": organization_id,
            "form": form,
            "duplicates": duplicates,
            "same_cpf": same_cpf,
            "heading": gettext("Cadastrar paciente"),
            # Core 03c (#321): the way back above the title.
            "breadcrumbs": [
                {"label": gettext("Pacientes"), "url": reverse("med_patients:list", args=(organization_id,))},
                {"label": gettext("Cadastrar paciente")},
            ],
            "idempotency_key": _key(request),
            "next_url": next_url,
            "back_url": next_url or reverse("med_patients:list", args=(organization_id,)),
        },
        status=status,
    )


@clinic_page()
def patient_summary(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The "Resumo" tab, where the patient opens (#136): the panels of the active apps the actor sees.

    The panels of the slot ``med_patients.summary`` (#175; the deprecated ``register_summary_panel``
    contributes there too, #178) run through the core (``resolve_slot``: gate, ``visible`` and
    ``context`` in the request's context, failures isolated) and are drawn in this page's frame, in
    the order ``summary_panels`` gives. Only the patient's ``sysid`` goes to them. A deferred panel
    (#311) is a region here: the core's route runs its ``context`` after the page, checking
    everything again.
    """
    from django.template.loader import render_to_string

    from skeleton.service_api.search import record_recent_access

    from .slots import SUMMARY

    try:
        summary = _service().summary(actor=request.user, patient_id=patient_id)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    if request.method == "GET" and not summary.anonymized:
        record_recent_access(actor=request.user, concept="med_patients.patient", ref=summary.sysid)
    frame = _request_frame(request)
    context = patient_context(request, organization_id, summary, "summary")
    context["panels"] = _slot_panels(request, organization_id, summary.sysid, SUMMARY, frame)
    # The page gets the same frame as its panels: the context processors run once (#283).
    return HttpResponse(render_to_string("med_patients/summary.html", {**frame, **context}))


def _slot_panels(
    request: HttpRequest, organization_id: UUID, patient_id: UUID, slot: str, frame: dict[str, Any]
) -> list[dict[str, Any]]:
    """The panels of a slot of the patient page, drawn or, when deferred, as the region that loads them.

    The core already ran gate, ``visible`` and ``context`` of each panel: the order is the one of
    ``summary_panels`` (``order``, then code), without asking ``visible`` again (#283).
    """
    from skeleton.web.fragments import deferred_region_html
    from skeleton.web.slots import resolve_slot

    from .slots import icon_of, page_code

    resolved = sorted(
        resolve_slot(request, slot, patient_id=patient_id),
        key=lambda item: (item.contribution.order, page_code(item.contribution)),
    )
    shown = []
    for item in resolved:
        contribution = item.contribution
        if item.deferred_url:
            html = deferred_region_html(
                item.deferred_url, request=request, label=gettext("Carregando…"), title=contribution.label
            )
        else:
            html = _slot_panel_html(organization_id, patient_id, item, slot, frame)
        if html is not None:
            shown.append(
                {
                    "code": page_code(contribution),
                    "label": str(contribution.label),
                    "icon": icon_of(contribution),
                    "html": html,
                    "deferred": bool(item.deferred_url),
                }
            )
    return shown


def _request_frame(request: HttpRequest) -> dict[str, Any]:
    """What the context processors give a template of this request, computed once for every panel (#283).

    Rendering each panel with ``request=`` ran the processors (the core's shell, the person's
    notifications, CSRF) again per panel; the panels get the same values, read once.
    """
    from django.template import engines

    frame: dict[str, Any] = {}
    for processor in engines["django"].engine.template_context_processors:
        frame.update(processor(request))
    return frame


def _slot_panel_html(
    organization_id: UUID, patient_id: UUID, item: Any, slot: str, frame: dict[str, Any]
) -> str | None:
    """A panel of the slot in this page's frame: its template with the data its ``context`` returned, as the core does."""
    from django.template.loader import render_to_string

    from .slots import BY_NAME

    values = {
        **frame,
        **dict(item.data),
        "organization_id": organization_id,
        "slot": BY_NAME[slot],
        "contribution": item.contribution,
        "patient_id": patient_id,
    }
    try:
        with transaction.atomic():  # The template may still run lazy queries of the app.
            return render_to_string(item.contribution.template, values)
    except Exception as exc:  # noqa: BLE001 - one app's panel never breaks the patient page
        logger.warning(
            "med_patients.panel_failed", extra={"contribution": item.contribution.name, "error": type(exc).__name__}
        )
        return None


@clinic_page()
def live_patients(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The patients that match what is typed in a ``PatientChoiceField`` (#378), as the core's live search.

    Only ``POST`` with the CSRF token (405 otherwise); the patients are the ones ``PatientService.search``
    gives the actor, at most 20, and the term is never echoed nor logged.
    """
    return live_patients_response(request)


@clinic_page()
def patient_detail(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The "Cadastro" tab: the registration data, the contact first with its own way to change it (#461)."""
    patient = _patient_or_404(request, patient_id)
    context = patient_context(request, organization_id, patient, "registration")
    context["reading"], context["reading_values"] = patient_reading(patient)
    if patient.writable and not patient.anonymized_at:
        context["contact_url"] = reverse("med_patients:edit", args=(organization_id, patient_id)) + "?part=contact"
    return render(request, "med_patients/detail.html", context)


def _link(scheme: str, value: str, text: str) -> Any:
    return format_html('<a href="{}:{}">{}</a>', scheme, value, text) if value else ""


def _note_html(text: str) -> str:
    """An administrative note as the core renders Markdown (#375): only the editor's features, HTML escaped.

    The same output as ``{{ text|markdown:"emphasis,lists" }}``; a note stored before a limit existed is shown as
    escaped text with its line breaks.
    """
    if not text:
        return ""
    try:
        html = render_html(text, features=patient_forms.NOTE_FEATURES)
    except MarkdownTooLong:
        html = linebreaks(text)
    return mark_safe(f'<div class="markdown">{html}</div>')  # noqa: S308 - render_html escapes the text


def patient_reading(patient: Any) -> tuple[Any, dict[str, Any]]:
    """The registration read on the grid it is edited on (#162): the edit form filled with the patient.

    The values the form would show raw come formatted: CPF and CEP with their punctuation, the phones
    and the e-mail as links, the notes formatted as their editor wrote them (#375). Empty reads "—" (the core's value grid).
    """
    from .templatetags.med_patients_labels import _postal_code, patient_cpf, patient_phone

    fields = patient_forms.PatientForm.base_fields
    form = patient_forms.PatientForm(initial={name: getattr(patient, name) for name in fields})
    values = {
        "cpf": patient_cpf(patient.cpf),
        "postal_code": _postal_code(patient.postal_code or ""),
        "phone": _link("tel", patient.phone, patient_phone(patient.phone)),
        "phone_secondary": _link("tel", patient.phone_secondary, patient_phone(patient.phone_secondary)),
        "email": _link("mailto", patient.email, patient.email),
        "notes": _note_html(patient.notes),
    }
    return form, values


@clinic_page()
def patient_edit(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The registration in one page, the contact first (#461).

    ``?part=contact`` puts the cursor on the phone; ``back=summary`` goes back to Resumo, where "Alterar
    contato" may have been chosen, and anything else to Cadastro.
    """
    patient = _patient_or_404(request, patient_id)
    if not patient.writable:
        raise Http404
    initial = {name: getattr(patient, name) for name in patient_forms.PatientForm.base_fields}
    form = patient_forms.PatientForm(request.POST or None, initial=initial)
    if request.method == "GET" and request.GET.get("part") == "contact":
        form.fields["phone"].widget.attrs["autofocus"] = True
    back = "summary" if (request.POST.get("back") or request.GET.get("back")) == "summary" else ""
    back_route = "med_patients:detail" if back else "med_patients:registration"
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            # The service compares after normalizing and writes only what really changed.
            changes = tuple(
                (name, value if value is not None or name == "birth_date" else "")
                for name, value in form.cleaned_data.items()
            )
            try:
                with transaction.atomic():
                    _service().update(
                        actor=request.user, patient_id=patient_id, changes=changes, expected_revision=_revision(request)
                    )
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(_conflict_field(error), conflict_text(error))
            else:
                messages.success(request, gettext("Cadastro atualizado."))
                return redirect(back_route, organization_id, patient_id)
    context = patient_context(request, organization_id, patient, "registration")
    return render(
        request,
        "med_patients/form.html",
        {
            **context,
            "form": form,
            "back": back,
            "back_url": reverse(back_route, args=(organization_id, patient_id)),
            "heading": gettext("Alterar cadastro"),
            "breadcrumbs": [
                {"label": gettext("Pacientes"), "url": reverse("med_patients:list", args=(organization_id,))},
                {
                    "label": patient.display_name,
                    "url": reverse("med_patients:detail", args=(organization_id, patient.sysid)),
                },
                {"label": gettext("Alterar cadastro")},
            ],
        },
        status=status,
    )


def _status_page(request: HttpRequest, organization_id: UUID, patient: Any, form: Any, status: int = 200) -> Any:
    context = patient_context(request, organization_id, patient, "registration")
    context.update(
        {
            "row": patient,
            "form": form,
            "heading": gettext("Alterar situação"),
            "subject": gettext("Um cadastro inativo ou de paciente falecido continua guardado e não recebe consultas."),
            "submit_label": gettext("Alterar situação"),
            "submit_icon": "check",
            "back_url": reverse("med_patients:registration", args=(organization_id, patient.sysid)),
            "header_actions": [],
        }
    )
    return render(request, "med_patients/row_form.html", context, status=status)


@clinic_page()
def patient_status(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """Make the patient active, inactive or deceased: a page of its own (#461); the death asks to confirm."""
    if request.method != "POST":
        patient = _changeable_or_404(request, patient_id)
        form = patient_forms.StatusForm(initial={"status": patient.status, "deceased_on": patient.deceased_on})
        return _status_page(request, organization_id, patient, form)
    form = patient_forms.StatusForm(request.POST)
    if form.is_valid() and form.cleaned_data["status"] == "deceased" and not form.cleaned_data["deceased_on"]:
        form.add_error("deceased_on", gettext("Informe a data do óbito."))
    if not form.is_valid():
        return _status_page(request, organization_id, _changeable_or_404(request, patient_id), form, status=400)
    if form.cleaned_data["status"] == "deceased" and request.POST.get("confirmed") != "1":
        from django.urls import reverse

        patient = _summary_or_404(request, patient_id)
        when = form.cleaned_data["deceased_on"]
        confirmation = Confirmation(
            title=gettext("Registrar o óbito"),
            eyebrow=patient.code,
            subject=patient.display_name,
            message=gettext(
                "O cadastro passa a constar como falecido em %(when)s. O prontuário e o histórico continuam guardados."
            )
            % {"when": f"{when:%d/%m/%Y}"},
            submit_label=gettext("Registrar o óbito"),
            cancel_url=reverse("med_patients:registration", args=(organization_id, patient_id)),
            hidden={
                "confirmed": "1",
                "status": "deceased",
                "deceased_on": when.isoformat(),
                "revision": request.POST.get("revision", ""),
            },
        )
        return confirmation_page(request, confirmation)
    try:
        with transaction.atomic():
            _service().set_status(
                actor=request.user,
                patient_id=patient_id,
                status=form.cleaned_data["status"],
                deceased_on=form.cleaned_data["deceased_on"],
                expected_revision=_revision(request),
            )
    except (Forbidden, NotFound):
        raise Http404 from None
    except InvalidInput as error:
        patient_forms.apply_service_errors(form, error)
    except Conflict as error:
        if error.code == "stale_revision":
            # On purpose: nobody saves over a registration they did not see.
            messages.error(request, conflict_text(error))
            return redirect("med_patients:registration", organization_id, patient_id)
        form.add_error(None, conflict_text(error))
    else:
        messages.success(request, gettext("Situação atualizada."))
        return redirect("med_patients:registration", organization_id, patient_id)
    return _status_page(request, organization_id, _changeable_or_404(request, patient_id), form, status=400)


# The list tabs under Cadastro (#149) and the page that adds to each (#241): (template, add label, add route).
CHILD_LISTS = {
    "guardians": ("med_patients/guardians.html", gettext_noop("Incluir responsável"), "med_patients:guardian-new"),
    "coverages": ("med_patients/coverages.html", gettext_noop("Incluir convênio"), "med_patients:coverage-new"),
    "consents": ("med_patients/consents.html", gettext_noop("Registrar consentimento"), "med_patients:consent-new"),
}


def _changeable_or_404(request: HttpRequest, patient_id: UUID) -> Any:
    """The patient whose rows the person adds or changes: only who changes the patient, never an anonymized one."""
    patient = _patient_or_404(request, patient_id)
    if not patient.writable or getattr(patient, "anonymized_at", None):
        raise Http404
    return patient


def _child_list(
    request: HttpRequest, organization_id: UUID, patient_id: UUID, *, tab: str, rows: Any, extra: Any = None
) -> HttpResponse:
    """A list tab of guardians, coverages or consents (#241): the rows, and "Incluir …" in the header.

    The add button opens its own page with the one form (``_child_new``); who only reads the patient
    sees the rows and no button.
    """
    patient = _patient_or_404(request, patient_id)
    template, add_label, add_route = CHILD_LISTS[tab]
    context = patient_context(request, organization_id, patient, tab)
    context["can_change"] = patient.writable and not getattr(patient, "anonymized_at", None)
    if context["can_change"]:
        context["header_actions"].append(
            {
                "label": gettext(add_label),
                "url": reverse(add_route, args=(organization_id, patient.sysid)),
                "primary": True,
                "action_icon": "plus",
            }
        )
    try:
        context["rows"] = rows()
        context.update(extra() if extra is not None else {})
    except (Forbidden, NotFound):
        raise Http404 from None
    return render(request, template, context)


def _child_new(
    request: HttpRequest,
    organization_id: UUID,
    patient_id: UUID,
    *,
    tab: str,
    form: Any,
    add: Any,
    done: str,
    after: Any = None,
) -> HttpResponse:
    """The page that adds a guardian, a coverage or a consent (#241): one form, back to the list once saved.

    Refused, it comes back with status 400 and the errors on the fields (#158). ``after`` is called
    with what ``add`` returned, once it is saved: the coverage warns there (#211).
    """
    patient = _changeable_or_404(request, patient_id)
    _template, add_label, _route = CHILD_LISTS[tab]
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    added = add(form.cleaned_data)
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, done)
                if after is not None:
                    after(added)
                return redirect(f"med_patients:{tab}", organization_id, patient_id)
    context = patient_context(request, organization_id, patient, tab)
    context.update(
        {
            "form": form,
            "heading": gettext(add_label),
            "submit_label": gettext(add_label),
            "submit_icon": "plus",
            "header_actions": [],
            "idempotency_key": _key(request),
            "back_url": reverse(f"med_patients:{tab}", args=(organization_id, patient_id)),
        }
    )
    return render(request, "med_patients/row_form.html", context, status=status)


@require_GET
@clinic_page()
def patient_guardians(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    return _child_list(
        request,
        organization_id,
        patient_id,
        tab="guardians",
        rows=lambda: _service().guardians(actor=request.user, patient_id=patient_id),
    )


@clinic_page()
def guardian_new(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    def add(data: dict[str, Any]) -> Any:
        return _service().add_guardian(
            actor=request.user, patient_id=patient_id, data=GuardianInput(**data), idempotency_key=_key(request)
        )

    return _child_new(
        request,
        organization_id,
        patient_id,
        tab="guardians",
        form=patient_forms.GuardianForm(request.POST or None),
        add=add,
        done=gettext("Responsável incluído."),
    )


@require_GET
@clinic_page()
def patient_coverages(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    return _child_list(
        request,
        organization_id,
        patient_id,
        tab="coverages",
        rows=lambda: _service().coverages(actor=request.user, patient_id=patient_id),
        # The validities count from the clinic's day (#217), read by the service as the Resumo panel does (#399).
        extra=lambda: {"today": clinic_today(actor=request.user)},
    )


@clinic_page()
def coverage_new(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    def add(data: dict[str, Any]) -> Any:
        return _service().add_coverage(
            actor=request.user, patient_id=patient_id, data=CoverageInput(**data), idempotency_key=_key(request)
        )

    return _child_new(
        request,
        organization_id,
        patient_id,
        tab="coverages",
        form=patient_forms.CoverageForm(request.POST or None),
        add=add,
        done=gettext("Convênio incluído."),
        after=lambda coverage: _warn_expired(request, coverage),
    )


def _warn_expired(request: HttpRequest, coverage: Any) -> None:
    """A coverage saved with a validity already past is kept, with a warning (#211): it shows as "Vencido".

    Past on the clinic's day (#217, #399), whatever zone is active.
    """
    if coverage.valid_until is not None and coverage.valid_until < clinic_today(actor=request.user):
        messages.warning(
            request,
            gettext("A validade da carteirinha já passou: o convênio foi salvo e aparece como vencido."),
        )


# The edit page of each row of the guardians and coverages tabs (#211): its form, input, service call and texts.
ROW_EDITS = {
    "guardians": {
        "form": patient_forms.GuardianForm,
        "input": GuardianInput,
        "heading": gettext_noop("Alterar o responsável"),
        "done": gettext_noop("Responsável salvo."),
        "remove": gettext_noop("Remover o responsável"),
    },
    "coverages": {
        "form": patient_forms.CoverageForm,
        "input": CoverageInput,
        "heading": gettext_noop("Alterar o convênio"),
        "done": gettext_noop("Convênio salvo."),
        "remove": gettext_noop("Remover o convênio"),
    },
}


def _row_edit(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID, tab: str) -> HttpResponse:
    """Change a guardian or a coverage of a patient (#211), with CAS; only who changes the patient opens it."""
    patient = _changeable_or_404(request, patient_id)
    spec = ROW_EDITS[tab]
    try:
        rows = (
            _service().guardians(actor=request.user, patient_id=patient_id)
            if tab == "guardians"
            else _service().coverages(actor=request.user, patient_id=patient_id)
        )
    except (Forbidden, NotFound):
        raise Http404 from None
    row = next((item for item in rows if item.sysid == row_id), None)
    if row is None:
        raise Http404
    form_class = spec["form"]
    form = form_class(request.POST or None, initial={name: getattr(row, name) for name in form_class.base_fields})
    here = reverse(f"med_patients:{tab[:-1]}-edit", args=(organization_id, patient_id, row_id))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            data = spec["input"](**form.cleaned_data)
            try:
                with transaction.atomic():
                    if tab == "guardians":
                        saved = _service().update_guardian(
                            actor=request.user, guardian_id=row_id, data=data, expected_revision=_revision(request)
                        )
                    else:
                        saved = _service().update_coverage(
                            actor=request.user, coverage_id=row_id, data=data, expected_revision=_revision(request)
                        )
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error)
            except Conflict as error:
                if error.code != "stale_revision":
                    form.add_error(None, conflict_text(error))
                else:
                    # On purpose: the page reopens with the row as it is now, so nobody saves over what they did not see.
                    messages.error(request, conflict_text(error))
                    return redirect(here)
            else:
                messages.success(request, gettext(spec["done"]))
                if tab == "coverages":
                    _warn_expired(request, saved)
                return redirect(f"med_patients:{tab}", organization_id, patient_id)
    context = patient_context(request, organization_id, patient, tab)
    back = reverse(f"med_patients:{tab}", args=(organization_id, patient_id))
    context.update(
        {
            "row": row,
            "form": form,
            "heading": gettext(spec["heading"]),
            "submit_label": gettext("Salvar alterações"),
            "submit_icon": "check",
            "header_actions": [],
            # #461: the row of the list opens this page; taking it out is here, after its own confirmation.
            "remove_url": reverse(f"med_patients:{tab[:-1]}-remove", args=(organization_id, patient_id, row_id)),
            "remove_label": gettext(spec["remove"]),
            "back_url": back,
        }
    )
    return render(request, "med_patients/row_form.html", context, status=status)


@clinic_page()
def guardian_edit(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID) -> HttpResponse:
    return _row_edit(request, organization_id, patient_id, row_id, "guardians")


@clinic_page()
def coverage_edit(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID) -> HttpResponse:
    return _row_edit(request, organization_id, patient_id, row_id, "coverages")


def _consent_rows(request: HttpRequest, patient_id: UUID) -> list[dict[str, Any]]:
    from skeleton.service_api.files import FileService

    files = FileService()
    return [
        {
            "consent": consent,
            "attachments": files.list(
                actor=request.user, table_key="med_patients.consent", record_id=consent.sysid
            ).items,
        }
        for consent in _service().consents(actor=request.user, patient_id=patient_id)
    ]


def _purpose_labels(request: HttpRequest) -> dict[str, Any]:
    return {purpose.code: purpose.label for purpose in _service().consent_purposes(actor=request.user)}


@require_GET
@clinic_page()
def patient_consents(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    return _child_list(
        request,
        organization_id,
        patient_id,
        tab="consents",
        rows=lambda: _consent_rows(request, patient_id),
        extra=lambda: {"labels": _purpose_labels(request)},
    )


@clinic_page()
def consent_new(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    purposes = _service().consent_purposes(actor=request.user)

    def add(data: dict[str, Any]) -> Any:
        return _service().grant_consent(
            actor=request.user, patient_id=patient_id, idempotency_key=_key(request), **data
        )

    return _child_new(
        request,
        organization_id,
        patient_id,
        tab="consents",
        form=patient_forms.ConsentForm(request.POST or None, purposes=purposes),
        add=add,
        done=gettext("Consentimento registrado."),
    )


ROW_CONFIRMATIONS = {
    # tab: (title, message, submit label)
    "guardians": (
        gettext("Remover o responsável"),
        gettext("O responsável deixa de constar no cadastro do paciente."),
        gettext("Remover o responsável"),
    ),
    "coverages": (
        gettext("Remover o convênio"),
        gettext("O convênio deixa de constar no cadastro do paciente. O que já foi atendido e cobrado não muda."),
        gettext("Remover o convênio"),
    ),
    "consents": (
        gettext("Revogar o consentimento"),
        gettext(
            "A finalidade deixa de valer a partir de agora. O registro do consentimento e da revogação fica guardado."
        ),
        gettext("Revogar o consentimento"),
    ),
}


def _summary_or_404(request: HttpRequest, patient_id: UUID) -> Any:
    try:
        return _service().summary(actor=request.user, patient_id=patient_id)
    except (Forbidden, NotFound):
        raise Http404 from None


def _row_confirmation(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID, tab: str) -> Any:
    from django.urls import reverse

    patient = _summary_or_404(request, patient_id)
    try:
        if tab == "guardians":
            rows = _service().guardians(actor=request.user, patient_id=patient_id)
            row = next((item for item in rows if item.sysid == row_id), None)
            subject = row.name if row else ""
        elif tab == "coverages":
            rows = _service().coverages(actor=request.user, patient_id=patient_id)
            row = next((item for item in rows if item.sysid == row_id), None)
            subject = f"{row.insurer_name} · {row.card_number}" if row else ""
        else:
            rows = _service().consents(actor=request.user, patient_id=patient_id)
            row = next((item for item in rows if item.sysid == row_id and item.status == "granted"), None)
            labels = {purpose.code: purpose.label for purpose in _service().consent_purposes(actor=request.user)}
            subject = str(labels.get(row.purpose, row.purpose)) if row else ""
    except (Forbidden, NotFound):
        raise Http404 from None
    if row is None:
        raise Http404
    title, message, label = ROW_CONFIRMATIONS[tab]
    return Confirmation(
        title=title,
        eyebrow=f"{patient.code} · {patient.display_name}",
        subject=subject,
        message=message,
        submit_label=label,
        cancel_url=reverse(f"med_patients:{tab}", args=(organization_id, patient_id)),
        hidden={"revision": row.revision},
    )


def _describe_guardian_remove(request, organization_id, patient_id, row_id):
    return _row_confirmation(request, organization_id, patient_id, row_id, "guardians")


def _describe_coverage_remove(request, organization_id, patient_id, row_id):
    return _row_confirmation(request, organization_id, patient_id, row_id, "coverages")


def _describe_consent_revoke(request, organization_id, patient_id, row_id):
    return _row_confirmation(request, organization_id, patient_id, row_id, "consents")


def _remove(
    request: HttpRequest, organization_id: UUID, patient_id: UUID, *, tab: str, call: Any, done: str
) -> HttpResponse:
    try:
        with transaction.atomic():
            call()
    except (Forbidden, NotFound):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, done)
    return redirect(f"med_patients:{tab}", organization_id, patient_id)


@clinic_page()
@confirmation_step(_describe_guardian_remove)
@require_POST
def guardian_remove(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID) -> HttpResponse:
    return _remove(
        request,
        organization_id,
        patient_id,
        tab="guardians",
        call=lambda: _service().remove_guardian(
            actor=request.user, guardian_id=row_id, expected_revision=_revision(request)
        ),
        done=gettext("Responsável removido."),
    )


@clinic_page()
@confirmation_step(_describe_coverage_remove)
@require_POST
def coverage_remove(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID) -> HttpResponse:
    return _remove(
        request,
        organization_id,
        patient_id,
        tab="coverages",
        call=lambda: _service().remove_coverage(
            actor=request.user, coverage_id=row_id, expected_revision=_revision(request)
        ),
        done=gettext("Convênio removido."),
    )


@clinic_page()
@confirmation_step(_describe_consent_revoke)
@require_POST
def consent_revoke(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID) -> HttpResponse:
    return _remove(
        request,
        organization_id,
        patient_id,
        tab="consents",
        call=lambda: _service().revoke_consent(
            actor=request.user, consent_id=row_id, expected_revision=_revision(request)
        ),
        done=gettext("Consentimento revogado."),
    )


@clinic_page()
def consent_term(request: HttpRequest, organization_id: UUID, patient_id: UUID, row_id: UUID) -> HttpResponse:
    """The page that attaches the signed term to a granted consent (#241): one file field.

    Opened by "Anexar o termo" on the row; only who changes the patient, for a consent of this
    patient still granted. Refused, the same page with status 400 and the error on the file (#158).
    """
    from skeleton.service_api.files import FileService

    patient = _changeable_or_404(request, patient_id)
    try:
        consents = _service().consents(actor=request.user, patient_id=patient_id)
    except (Forbidden, NotFound):
        raise Http404 from None
    consent = next((item for item in consents if item.sysid == row_id and item.status == "granted"), None)
    if consent is None:
        raise Http404
    # Bound on every POST: a post without the file is refused on the field, never shown as a fresh form.
    form = patient_forms.TermForm(*((request.POST, request.FILES) if request.method == "POST" else ()))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            upload = form.cleaned_data["term"]
            extension = upload.name.rsplit(".", 1)[-1].lower()[:5] if "." in upload.name else "pdf"
            try:
                with transaction.atomic():
                    # A fixed name: the original file name may carry the patient's name.
                    FileService().attach(
                        actor=request.user,
                        table_key="med_patients.consent",
                        record_id=row_id,
                        filename=f"termo-de-consentimento.{extension}",
                        stream=upload,
                        content_type=upload.content_type,
                    )
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                form.add_error("term", _messages_of(error))
            else:
                messages.success(request, gettext("Termo anexado."))
                return redirect("med_patients:consents", organization_id, patient_id)
    context = patient_context(request, organization_id, patient, "consents")
    context.update(
        {
            "form": form,
            "heading": gettext("Anexar o termo"),
            "subject": _purpose_labels(request).get(consent.purpose, consent.purpose),
            "submit_label": gettext("Anexar o termo"),
            "header_actions": [],
            "multipart": True,
            "back_url": reverse("med_patients:consents", args=(organization_id, patient_id)),
        }
    )
    return render(request, "med_patients/row_form.html", context, status=status)


@clinic_page()
def attachment_download(request: HttpRequest, organization_id: UUID, attachment_id: UUID) -> HttpResponse:
    from skeleton.service_api.files import FileService

    try:
        return redirect(FileService().download_url(actor=request.user, attachment_id=attachment_id))
    except (Forbidden, NotFound, InvalidInput):
        raise Http404 from None


@clinic_page()
def patient_timeline(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The "Linha do tempo" tab: the header at once, the entries in a region loaded after the page (#311)."""
    from skeleton.web.fragments import deferred_region_html

    patient = _patient_or_404(request, patient_id)
    url = reverse("med_patients:timeline-entries", args=(organization_id, patient.sysid))
    cursor = request.GET.get("cursor") or ""
    if cursor:
        url += "?" + urlencode({"cursor": cursor})  # The cursor is opaque text: always encoded.
    context = patient_context(request, organization_id, patient, "timeline")
    context["entries_region"] = deferred_region_html(
        url, request=request, label=gettext("Carregando a linha do tempo…"), title=gettext("Linha do tempo")
    )
    return render(request, "med_patients/timeline.html", context)


@clinic_page()
def patient_timeline_entries(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The entries of the timeline, a page of them (#311): a request of its own, which reads the patient again."""
    from skeleton.web.fragments import render_fragment

    patient = _patient_or_404(request, patient_id)
    back = reverse("med_patients:timeline", args=(organization_id, patient.sysid))
    try:
        page = _service().timeline(actor=request.user, patient_id=patient_id, cursor=request.GET.get("cursor") or None)
    except InvalidInput:
        return _bad_request(request, organization_id, gettext("Página inválida."))
    entries = []
    for entry in page.items:
        url = ""
        if entry.url_name:
            try:
                url = reverse(entry.url_name, args=(organization_id, *entry.url_args))
            except NoReverseMatch:
                url = ""
        # The app that wrote it (#461): a provider's code starts with its app's label.
        entries.append({"entry": entry, "url": url, "app": patient_section_title(entry.source.partition(".")[0])})
    # "Mais antigos" opens the tab on the next page, whose region asks for it (a link, never the fragment).
    next_url = f"{back}?{urlencode({'cursor': page.next_cursor})}" if page.next_cursor else ""
    return render_fragment(
        request,
        "med_patients/_timeline_entries.html",
        {"entries": entries, "page": page, "next_url": next_url},
        title=gettext("Linha do tempo"),
        back_url=back,
    )


def _profile_initial(request: HttpRequest, form_class: Any) -> dict[str, list[str]]:
    """The groups of the suite's access profiles a setup form comes with, checked (#181).

    The organization keeps one group per profile once the profile's app is active; a profile
    without its group yet (its app was never active here) checks nothing. A posted form keeps
    what was posted.
    """
    from skeleton.service_api.access import AccessService

    if request.method == "POST":
        return {}
    access = AccessService()
    initial = {}
    for field, profile_ids in form_class.profile_defaults.items():
        groups = (access.profile_group(actor=request.user, profile_id=profile_id) for profile_id in profile_ids)
        initial[field] = [str(group.sysid) for group in groups if group is not None]
    return initial


# The functions of the clinic, in the order the assistant shows them: the profile and what it does there.
SUITE_PROFILES = (
    ("med_patients.reception", gettext_lazy("Cadastra, marca e recebe; não lê o prontuário")),
    ("med_patients.physician", gettext_lazy("Atende e escreve no prontuário")),
    ("med_patients.health_professional", gettext_lazy("Atende em outra profissão e escreve no prontuário")),
    ("med_finance.finance", gettext_lazy("Contas, preços e relatórios; não lê o prontuário")),
    ("med_patients.clinic_admin", gettext_lazy("Consulta os cadastros da clínica")),
)
CLINICAL_PROFILES = ("med_patients.physician", "med_patients.health_professional")


@clinic_page()
def team_setup(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Step 1 "Equipe" of the clinic setup assistant (#242): who does what, by the group of each profile.

    ``action=join`` (#463) puts whoever sets the clinic up in the group Médico, without leaving the
    page: the owner who also sees patients. The core checks ``access.manage`` and audits it.
    """
    from skeleton.service_api.access import AccessService
    from skeleton.service_api.organizations import OrganizationService

    flow = _setup_flow(request, "med_patients.team")
    access, org = AccessService(), OrganizationService()
    physicians = access.profile_group(actor=request.user, profile_id=CLINICAL_PROFILES[0])
    if request.method == "POST":
        if request.POST.get("action") != "join" or physicians is None:
            raise Http404
        try:
            with transaction.atomic():
                access.add_group_member(actor=request.user, group_id=physicians.sysid, user_id=request.user.pk)
        except (Forbidden, NotFound):
            raise Http404 from None
        except InvalidInput:
            messages.error(request, gettext("Não foi possível entrar no grupo. Inclua-se pela tela do grupo."))
        else:
            messages.success(request, gettext("Você entrou no grupo %(group)s.") % {"group": physicians.name})
        return redirect("med_patients:setup-team", organization_id)
    profile_groups = []
    attends = False
    for profile_id, what in SUITE_PROFILES:
        group = access.profile_group(actor=request.user, profile_id=profile_id)
        if group is None:
            continue
        members = org.members(actor=request.user, group_id=group.sysid, page_size=50).items
        attends = attends or (
            profile_id in CLINICAL_PROFILES and any(person.sysid == request.user.pk for person in members)
        )
        profile_groups.append(
            {
                "group": group,
                "members": members,
                "what": what,
                "needed": profile_id == CLINICAL_PROFILES[0] and not flow.steps[0].done,
            }
        )
    return render(
        request,
        "med_patients/setup_team.html",
        {
            "organization_id": organization_id,
            "setup_flow": flow,
            "profile_groups": profile_groups,
            "join_group": None if attends else physicians,
        },
    )


@clinic_page()
def registry_setup(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Cadastro de pacientes" of the clinic setup assistant (#242): the registry and its groups."""
    from skeleton.service_api.organizations import OrganizationService

    flow = _setup_flow(request, "med_patients.registry")
    if flow.blocked and flow.pending is not None:
        messages.info(request, gettext("Conclua primeiro o passo “%(step)s”.") % {"step": flow.pending.label})
        return redirect(flow.pending.url_name, organization_id)
    registries = _service().registries(actor=request.user)
    context: dict[str, Any] = {"organization_id": organization_id, "setup_flow": flow, "registry": None}
    if registries:
        return render(request, "med_patients/setup.html", {**context, "registry": registries[0]})
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = patient_forms.SetupForm(
        request.POST or None, groups=groups, initial=_profile_initial(request, patient_forms.SetupForm)
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().setup(
                        actor=request.user,
                        name=data["name"],
                        writer_group_ids=tuple(UUID(value) for value in data["writer_groups"]),
                        reader_group_ids=tuple(UUID(value) for value in data["reader_groups"]),
                        idempotency_key=f"page-setup-{organization_id}",
                    )
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                return _after_setup(request, organization_id, gettext("Cadastro de pacientes criado."))
    return render(request, "med_patients/setup.html", {**context, "form": form}, status=status)


# --------------------------------------------------------------------------------------- API


def _json(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _dto_json(item: Any) -> dict[str, Any]:
    return {name: _json(getattr(item, name)) for name in item.__dataclass_fields__}


def _if_match(request: Any) -> int:
    header = request.headers.get("If-Match", "").strip().removeprefix("W/")
    try:
        return int(header.strip('"'))
    except ValueError:
        raise InvalidInput({"If-Match": [gettext("Envie a revisão atual no cabeçalho If-Match.")]}) from None


def _with_etag(response: Response, revision: int) -> Response:
    response["ETag"] = f'"{revision}"'
    return response


def _api_fields(request: Any) -> dict[str, Any]:
    fields = request_fields(request)
    unknown = sorted(set(fields) - set(INPUT_FIELDS))
    if unknown:
        raise InvalidInput({name: [gettext("Campo não aceito.")] for name in unknown})
    if fields.get("birth_date"):
        try:
            fields["birth_date"] = date.fromisoformat(str(fields["birth_date"]))
        except ValueError:
            raise InvalidInput({"birth_date": [gettext("Use uma data válida (AAAA-MM-DD).")]}) from None
    return fields


SEARCH_QUERY = (
    ("q", {"type": "string"}, "Nome, código ou documento"),
    ("status", {"type": "string"}, "Situação do cadastro"),
    ("cursor", {"type": "string"}, "Cursor devolvido pela página anterior"),
    ("page_size", {"type": "integer"}, "Tamanho da página"),
)


class PatientsAPI(ScopedAPI):
    token_methods = ("GET", "POST")
    token_scopes = {"GET": SCOPE_READ, "POST": SCOPE_WRITE}
    openapi = {
        "GET": Operation(
            "Busca de pacientes",
            lambda: cursor_page(dto_schema(PatientSummary)),
            query=SEARCH_QUERY,
            scope=SCOPE_READ,
        ),
        "POST": Operation(
            "Cadastro de paciente (aceita Idempotency-Key)",
            lambda: dto_schema(PatientInfo),
            status=201,
            request=lambda: dto_schema(PatientInput, required=("full_name",)),
            etag=True,
            scope=SCOPE_WRITE,
        ),
    }

    def get(self, request, organization_id):
        size = request.query_params.get("page_size", "")
        page = _service().search(
            actor=request.user,
            query=request.query_params.get("q", "")[:200],
            status=request.query_params.get("status") or None,
            cursor=request.query_params.get("cursor") or None,
            page_size=int(size) if size.isdigit() else PAGE_SIZE,
        )
        return Response({"results": [_dto_json(item) for item in page.items], "next_cursor": page.next_cursor})

    def post(self, request, organization_id):
        fields = _api_fields(request)
        if not fields.get("full_name"):
            raise InvalidInput({"full_name": [gettext("Informe o nome completo.")]})
        with transaction.atomic():
            info = _service().create(
                actor=request.user,
                data=_input(fields),
                idempotency_key=request.headers.get("Idempotency-Key") or None,
            )
        return _with_etag(Response(_dto_json(info), status=201), info.revision)


class PatientAPI(ScopedAPI):
    token_methods = ("GET", "PATCH")
    token_scopes = {"GET": SCOPE_READ, "PATCH": SCOPE_WRITE}
    openapi = {
        "GET": Operation("Ficha do paciente", lambda: dto_schema(PatientInfo), etag=True, scope=SCOPE_READ),
        "PATCH": Operation(
            "Alteração do paciente",
            lambda: dto_schema(PatientInfo),
            request=lambda: dto_schema(PatientInput, required=()),
            etag=True,
            if_match=True,
            scope=SCOPE_WRITE,
        ),
    }

    def get(self, request, organization_id, patient_id):
        info = _service().get(actor=request.user, patient_id=patient_id)
        return _with_etag(Response(_dto_json(info)), info.revision)

    def patch(self, request, organization_id, patient_id):
        revision = _if_match(request)
        fields = _api_fields(request)
        with transaction.atomic():
            info = _service().update(
                actor=request.user, patient_id=patient_id, changes=tuple(fields.items()), expected_revision=revision
            )
        return _with_etag(Response(_dto_json(info)), info.revision)


class GuardiansAPI(ScopedAPI):
    token_methods = ("GET",)
    token_scopes = {"GET": SCOPE_READ}
    openapi = {
        "GET": Operation("Responsáveis do paciente", lambda: results(dto_schema(GuardianInfo)), scope=SCOPE_READ)
    }

    def get(self, request, organization_id, patient_id):
        rows = _service().guardians(actor=request.user, patient_id=patient_id)
        return Response({"results": [_dto_json(row) for row in rows]})


class CoveragesAPI(ScopedAPI):
    token_methods = ("GET",)
    token_scopes = {"GET": SCOPE_READ}
    openapi = {"GET": Operation("Convênios do paciente", lambda: results(dto_schema(CoverageInfo)), scope=SCOPE_READ)}

    def get(self, request, organization_id, patient_id):
        rows = _service().coverages(actor=request.user, patient_id=patient_id)
        return Response({"results": [_dto_json(row) for row in rows]})


# ------------------------------------------------------------------------------------ import

IMPORT_FIELDS = (
    ("full_name", gettext("Nome completo")),
    ("social_name", gettext("Nome social")),
    ("birth_date", gettext("Data de nascimento (AAAA-MM-DD)")),
    ("sex", gettext("Sexo")),
    ("cpf", gettext("CPF")),
    ("national_health_card", gettext("Cartão Nacional de Saúde")),
    ("identity_document", gettext("Documento de identidade")),
    ("mother_name", gettext("Nome da mãe")),
    ("phone", gettext("Telefone")),
    ("phone_secondary", gettext("Outro telefone")),
    ("email", gettext("Email")),
    ("postal_code", gettext("CEP")),
    ("street", gettext("Logradouro")),
    ("number", gettext("Número")),
    ("complement", gettext("Complemento")),
    ("district", gettext("Bairro")),
    ("city", gettext("Cidade")),
    ("state", gettext("UF")),
    ("notes", gettext("Observações")),
)


# ----------------------------------------------------------------------------------- settings
# Configurações › Pacientes (#241, docs/interface.md): Cadastro · Importação, with the settings menu
# (``med_patients/patients_settings_page.html``). ``settings_section`` marks the tab.


@require_GET
@clinic_page()
def settings_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The entry of Configurações › Pacientes: the core guards it with ``apps.manage`` (the screen of
    the manifest); it only leads to the first tab the person opens, each tab keeping its own authorization."""
    first = _settings_tab(request, organization_id)
    if not first:
        raise Http404
    return redirect(first)


def _settings_context(organization_id: UUID, section: str, **values: Any) -> dict[str, Any]:
    return {"organization_id": organization_id, "settings_section": section, **values}


def _grantees(request: HttpRequest, record_id: UUID) -> tuple[list[str], list[str]]:
    """Who registers (reads and changes) and who only consults the registry, by name: groups, people and roles."""
    from skeleton.service_api.access import AccessService
    from skeleton.service_api.identity import IdentityService
    from skeleton.service_api.organizations import OrganizationService

    grants = AccessService().record_grants(
        actor=request.user, table_key="med_patients.patientregistry", record_id=record_id
    )
    groups = {item.sysid: item.name for item in OrganizationService().groups(actor=request.user, page_size=100).items}
    user_ids = tuple({item.membership_user_id for item in grants if item.membership_user_id is not None})
    people = (
        {item.sysid: item.display_name for item in IdentityService().people(actor=request.user, user_ids=user_ids)}
        if user_ids
        else {}
    )

    def name(grant: Any) -> str:
        if grant.group_id is not None:
            return groups.get(grant.group_id, gettext("Grupo indisponível"))
        if grant.membership_user_id is not None:
            return people.get(grant.membership_user_id, gettext("Pessoa indisponível"))
        return gettext("Um papel")

    by_action: dict[str, list[str]] = {"read": [], "update": []}
    for grant in grants:
        if grant.action in by_action and name(grant) not in by_action[grant.action]:
            by_action[grant.action].append(name(grant))
    writers = sorted(by_action["update"], key=str.casefold)
    readers = sorted((item for item in by_action["read"] if item not in writers), key=str.casefold)
    return writers, readers


@clinic_page()
def settings_registry(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The tab Cadastro: the registry's name, who registers and who only consults (#241).

    For who manages the access (as the setup), others get 404. Without a registry yet, the one form
    that creates it (name and groups, the setup's own form and ``PatientService.setup``); with it, what
    it is and the way to the core's record grants, where the groups change.
    """
    from skeleton.service_api.organizations import OrganizationService

    if not _manages_access(request):
        raise Http404
    try:
        registries = _service().registries(actor=request.user)
    except (Forbidden, NotFound):
        raise Http404 from None
    if registries:
        rows = []
        try:
            for registry in registries:
                writers, readers = _grantees(request, registry.sysid)
                rows.append({"registry": registry, "writers": writers, "readers": readers})
        except (Forbidden, NotFound):
            raise Http404 from None
        return render(
            request, "med_patients/settings_registry.html", _settings_context(organization_id, "registry", rows=rows)
        )
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = patient_forms.SetupForm(
        request.POST or None, groups=groups, initial=_profile_initial(request, patient_forms.SetupForm)
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().setup(
                        actor=request.user,
                        name=data["name"],
                        writer_group_ids=tuple(UUID(value) for value in data["writer_groups"]),
                        reader_group_ids=tuple(UUID(value) for value in data["reader_groups"]),
                        idempotency_key=f"page-setup-{organization_id}",
                    )
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Cadastro de pacientes configurado."))
                return redirect("med_patients:settings-registry", organization_id)
    return render(
        request,
        "med_patients/settings_registry.html",
        _settings_context(organization_id, "registry", form=form),
        status=status,
    )


@require_GET
@clinic_page()
def imports(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The tab Importação: the imports the person reads, and "Nova importação" for who writes (#241)."""
    try:
        rows = _service().imports(actor=request.user)
        registries = _service().registries(actor=request.user)
    except (Forbidden, NotFound):
        raise Http404 from None
    return render(
        request,
        "med_patients/settings_imports.html",
        _settings_context(
            organization_id, "imports", rows=rows, can_import=any(registry.writable for registry in registries)
        ),
    )


@clinic_page()
def import_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The page that sends a CSV (#241): one file field; sent, the batch opens for the mapping.

    Only who writes in a registry opens it (the service refuses the others anyway).
    """
    try:
        registries = _service().registries(actor=request.user)
    except (Forbidden, NotFound):
        raise Http404 from None
    if not any(registry.writable for registry in registries):
        raise Http404
    form = patient_forms.ImportUploadForm(*((request.POST, request.FILES) if request.method == "POST" else ()))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    batch = _service().start_import(
                        actor=request.user, stream=form.cleaned_data["file"], idempotency_key=_key(request)
                    )
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error)
            else:
                return redirect("med_patients:settings-import", organization_id, batch.sysid)
    return render(
        request,
        "med_patients/settings_import_new.html",
        _settings_context(
            organization_id, "imports", form=form, idempotency_key=_key(request), steps=_import_steps("sending")
        ),
        status=status,
    )


@require_GET
@clinic_page()
def import_model(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The model spreadsheet of the import (#463): the columns the system reads and an invented example row."""
    from .importer import model_file

    try:
        registries = _service().registries(actor=request.user)
    except (Forbidden, NotFound):
        raise Http404 from None
    if not any(registry.writable for registry in registries):
        raise Http404
    response = HttpResponse(model_file(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="modelo-pacientes.csv"'
    return response


# A batch in these states is being worked on by a job: its page shows the progress and refreshes (#134).
IMPORT_RUNNING = ("validating", "importing")


# The step of the import each state of the batch is at; a batch that ended has every step behind it.
IMPORT_STEPS = {"sending": 1, "uploaded": 2, "validating": 3, "validated": 3, "importing": 4, "failed": 4}


def _import_steps(state: str) -> list[dict[str, Any]]:
    """The steps of an import for the core's ``flow-steps.html``, with the one the batch is at."""
    labels = (gettext("Enviar arquivo"), gettext("Mapear colunas"), gettext("Conferir"), gettext("Importar"))
    now = IMPORT_STEPS.get(state, len(labels) + 1)
    return [
        {"number": number, "label": label, "current": number == now, "done": number < now}
        for number, label in enumerate(labels, start=1)
    ]


def _import_processed(batch: Any) -> int:
    """Rows already worked on: the applied ones while importing; validation reports only at the end."""
    return batch.applied_rows if batch.status in ("importing", "completed") else 0


@clinic_page()
def import_detail(request: HttpRequest, organization_id: UUID, batch_id: UUID) -> HttpResponse:
    try:
        batch = _service().import_status(actor=request.user, batch_id=batch_id)
    except (Forbidden, NotFound, InvalidInput):
        raise Http404 from None
    from .importer import suggested_mapping

    # A file that follows the model comes with its columns already pointed at their fields (#463).
    mapping = dict(batch.mapping) or suggested_mapping(batch.columns)
    form = patient_forms.ImportMappingForm(
        request.POST or None, columns=batch.columns, mapping=mapping, fields=IMPORT_FIELDS
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().map_import(
                        actor=request.user,
                        batch_id=batch_id,
                        mapping=form.mapping(),
                        expected_revision=_revision(request),
                    )
            except (Forbidden, NotFound):
                raise Http404 from None
            except InvalidInput as error:
                patient_forms.apply_service_errors(form, error, {"mapping": "column_0", "full_name": "column_0"})
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Mapeamento salvo. A validação das linhas está na fila."))
                return redirect("med_patients:settings-import", organization_id, batch_id)
    return render(
        request,
        "med_patients/settings_import.html",
        _settings_context(
            organization_id,
            "imports",
            batch=batch,
            form=form,
            mappable=batch.status in ("uploaded", "validated"),
            running=batch.status in IMPORT_RUNNING,
            processed=_import_processed(batch),
            steps=_import_steps(batch.status),
        ),
        status=status,
    )


@require_POST
@clinic_page()
def import_apply(request: HttpRequest, organization_id: UUID, batch_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().apply_import(actor=request.user, batch_id=batch_id, expected_revision=_revision(request))
    except (Forbidden, NotFound):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, gettext("Importação iniciada. Acompanhe o andamento nesta página."))
    return redirect("med_patients:settings-import", organization_id, batch_id)


@clinic_page()
def import_report(request: HttpRequest, organization_id: UUID, batch_id: UUID) -> HttpResponse:
    """The rows left out, as a CSV (#463): the row of the file, the name it gives the person and why."""
    import csv

    from .importer import safe_cell
    from .templatetags.med_patients_labels import IMPORT_REASONS

    try:
        batch = _service().import_status(actor=request.user, batch_id=batch_id)
    except (Forbidden, NotFound, InvalidInput):
        raise Http404 from None
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="relatorio-importacao.csv"'
    writer = csv.writer(response)
    writer.writerow([gettext("linha"), gettext("paciente"), gettext("motivo"), gettext("código")])
    for item in batch.refused:
        reason = IMPORT_REASONS.get(item.code) or gettext("Linha recusada")
        writer.writerow([item.row, safe_cell(item.name), str(reason), safe_cell(item.code)])
    return response


# ----------------------------------------------------------------------------------- privacy


def _data_report(request: HttpRequest, patient_id: UUID) -> Any:
    try:
        return _service().data_report(actor=request.user, patient_id=patient_id)
    except (Forbidden, NotFound):
        raise Http404 from None


def _report_contents(report: Any) -> list[dict[str, Any]]:
    """What the report holds besides the registration, a line per app with how much there is (#461)."""
    own = len(report.guardians) + len(report.coverages) + len(report.consents)
    rows = [{"title": gettext("Responsáveis, convênios e consentimentos"), "count": own, "available": True}]
    for section in report.sections:
        rows.append(
            {
                "title": patient_section_title(section.title),
                "count": len(section.lines),
                "available": section.available,
            }
        )
    return rows


@require_GET
@clinic_page()
def patient_privacy(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """ "Cadastro › Privacidade" (#461): the restriction, what the apps add, the report and, when allowed, the end.

    The retention guards answer now, before the attempt (#134): while one holds, the page says why and until
    when, and does not offer the anonymization.
    """
    from .slots import PRIVACY

    patient = _patient_or_404(request, patient_id)
    report = _data_report(request, patient_id)
    holds: tuple[Any, ...] = ()
    if patient.anonymized_at is None:
        holds = _service().anonymization_holds(actor=request.user, patient_id=patient_id)
    context = patient_context(request, organization_id, patient, "privacy")
    context["header_actions"] = [
        {
            "label": gettext("Imprimir relatório"),
            "url": reverse("med_patients:privacy-report", args=(organization_id, patient_id)),
            "icon": "documents",
            "primary": True,
        }
    ]
    context.update(
        {
            "report": report,
            "contents": _report_contents(report),
            "holds": holds,
            # The longest hold comes first; one without a date hides the day, because nobody knows when it ends.
            "kept_until": holds[0].until if holds else None,
            "can_anonymize": patient.anonymized_at is None and not holds and patient.writable,
            "panels": _slot_panels(request, organization_id, patient.sysid, PRIVACY, _request_frame(request)),
        }
    )
    return render(request, "med_patients/privacy.html", context)


@require_GET
@clinic_page()
def patient_privacy_report(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The data subject report on a page to print (LGPD art. 18): everything the suite keeps about the patient."""
    return render(
        request,
        "med_patients/privacy_report.html",
        {
            "organization_id": organization_id,
            "patient": _patient_or_404(request, patient_id),
            "report": _data_report(request, patient_id),
            "labels": _purpose_labels(request),
        },
    )


@require_POST
@clinic_page()
def patient_restrict(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """Restrict the processing of the patient's data, or lift it: done at once, with "Desfazer" (#461)."""
    from skeleton.web.undo import undo_message

    restricted = request.POST.get("restricted") == "1"
    try:
        with transaction.atomic():
            patient = _service().restrict_processing(
                actor=request.user,
                patient_id=patient_id,
                restricted=restricted,
                expected_revision=_revision(request),
            )
    except (Forbidden, NotFound):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        undo_message(
            request,
            gettext("Tratamento restrito.") if restricted else gettext("Restrição retirada."),
            reverse("med_patients:restrict", args=(organization_id, patient_id)),
            fields={"restricted": "0" if restricted else "1", "revision": patient.revision},
        )
    return redirect("med_patients:privacy", organization_id, patient_id)


def _describe_anonymize(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> Confirmation:
    """What the anonymization erases, said exactly as ``PatientService.anonymize`` does it (#461)."""
    patient = _patient_or_404(request, patient_id)
    return Confirmation(
        title=gettext("Anonimizar cadastro"),
        eyebrow=patient.code,
        subject=patient.display_name,
        message=gettext("A identificação deste paciente é apagada de vez. Não dá para desfazer."),
        consequences=(
            gettext("O nome vira “Paciente anonimizado %(code)s”.") % {"code": patient.code},
            gettext("O nascimento, o sexo, os documentos, os contatos, o endereço e as observações são apagados."),
            gettext("Os responsáveis e os convênios saem do cadastro."),
            gettext("Os consentimentos continuam registrados, sem a anotação de como foram colhidos."),
            gettext("O cadastro fica inativo e só para consulta."),
        ),
        confirm_word=patient.code,
        submit_label=gettext("Anonimizar cadastro"),
        cancel_url=reverse("med_patients:privacy", args=(organization_id, patient_id)),
        hidden={"revision": patient.revision},
    )


@clinic_page()
def patient_anonymize(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The confirmation of the anonymization or, while a retention guard holds, why it cannot be done (#461)."""
    patient = _patient_or_404(request, patient_id)
    try:
        holds = _service().anonymization_holds(actor=request.user, patient_id=patient_id)
    except (Forbidden, NotFound):
        raise Http404 from None
    if patient.anonymized_at is not None:
        return redirect("med_patients:privacy", organization_id, patient_id)
    if holds:
        return _anonymize_refused(request, organization_id, patient, holds)
    if not patient.writable:
        raise Http404
    return _anonymize(request, organization_id, patient_id)


def _anonymize_refused(request: HttpRequest, organization_id: UUID, patient: Any, holds: Any) -> HttpResponse:
    privacy = reverse("med_patients:privacy", args=(organization_id, patient.sysid))
    context = {
        "organization_id": organization_id,
        "patient": patient,
        "holds": holds,
        "back_url": privacy,
        "breadcrumbs": [
            {"label": gettext("Pacientes"), "url": reverse("med_patients:list", args=(organization_id,))},
            {
                "label": patient.display_name,
                "url": reverse("med_patients:detail", args=(organization_id, patient.sysid)),
            },
            {"label": gettext("Privacidade"), "url": privacy},
            {"label": gettext("Anonimizar")},
        ],
    }
    status = 400 if request.method == "POST" else 200
    return render(request, "med_patients/anonymize_refused.html", context, status=status)


@confirmation_step(_describe_anonymize, word=True)
@require_POST
def _anonymize(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().anonymize(actor=request.user, patient_id=patient_id, expected_revision=_revision(request))
    except (Forbidden, NotFound):
        raise Http404 from None
    except Conflict as error:
        # A guard that began to hold in the meantime sends to the page that explains it.
        messages.error(request, str(error.detail) if error.code == "retention" else conflict_text(error))
    else:
        messages.success(request, gettext("Paciente anonimizado."))
    return redirect("med_patients:privacy", organization_id, patient_id)


def _setup_flow(request: HttpRequest, code: str = "") -> Any:
    """The clinic setup assistant (#242) seen from the step ``code``; 404 for who does not manage the access."""
    try:
        return _service().setup_flow(actor=request.user, current=code)
    except Forbidden:
        raise Http404 from None


@clinic_page()
def clinic_setup(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The clinic setup assistant (#242): the first pending step, in order, or the clinic ready to use.

    Each step is a page of the app that owns it and opens only after the steps before it. Once every
    step is done, this page offers what can be done now ("Marcar a primeira consulta") and, without
    any order, what the add-ons turn on (#463). The Medvita brand is a reminder while the instance shows another
    brand: the platform's administrator turns the theme on, never the clinic.
    """
    flow = _setup_flow(request)
    if flow.pending is not None:
        try:
            return redirect(reverse(flow.pending.url_name, args=(organization_id,)))
        except NoReverseMatch:
            pass
    shortcuts = []
    for name, label, icon in (
        ("med_patients:settings-import-new", gettext("Importar pacientes"), ""),
        ("med_patients:create", gettext("Cadastrar paciente"), "patient"),
        ("med_scheduling:book", gettext("Marcar a primeira consulta"), "booking"),
    ):
        try:
            shortcuts.append({"url": reverse(name, args=(organization_id,)), "label": label, "icon": icon})
        except NoReverseMatch:
            continue
    return render(
        request,
        "med_patients/clinic_setup.html",
        {"organization_id": organization_id, "setup_flow": flow, "shortcuts": shortcuts, "brand_name": MEDVITA_BRAND},
    )


# The product name the Medvita theme gives the instance (themes/medvita/theme.json, "brand").
MEDVITA_BRAND = "Medvita"


def _after_setup(request: HttpRequest, organization_id: UUID, done_text: str) -> HttpResponse:
    """After a step of the clinic setup (#242): on to the assistant, which opens the next pending step."""
    messages.success(request, done_text)
    return redirect("med_patients:clinic_setup", organization_id)
