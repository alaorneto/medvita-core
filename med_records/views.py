"""Pages of the records app: every read and write goes through RecordsService (and the other apps' services).

Clinical pages answer ``Cache-Control: no-store`` (``never_cache``), show clinical text escaped
(line breaks by CSS, never ``|safe``) and never put the patient's name in the page title, a URL
or a flash message. A chart, encounter or document the actor cannot read answers 404.
"""

from __future__ import annotations

import json
import logging
import posixpath
import uuid
from collections.abc import Callable
from functools import wraps
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.utils.formats import number_format
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext, gettext_lazy, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from applications.med_patients.service_api import PatientService, clinic_page
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.confirm import Confirmation, confirmation_step
from skeleton.web.live_search import live_search_response

from . import forms as record_forms
from .extension import SECTION_TYPES, active_section_types, common_document_kinds, document_editor
from .pickers import LIVE_LIMIT, ExamsField, IcdChoice, loinc_field, search_icd_options, search_loinc_options
from .pickers import live_exams as live_exams_search
from .reading import sections as _sections
from .sections import derived_rows
from .service_api import ARCHIVE_TABLE, ConsumptionInput, RecordsService, TemplateSectionInput, record_kind_label
from .slots import DOCUMENT_PANELS, ENCOUNTER_PANELS

logger = logging.getLogger(__name__)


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
            # A list goes back as one field per item, as the core's page sends it (#198: the allergies cited).
            "hidden": [
                (name, item)
                for name, value in sorted(confirmation.hidden.items())
                for item in (value if isinstance(value, list | tuple) else (value,))
            ],
            "reason_label": confirmation.reason_label,
            "reason_required": confirmation.reason_required,
            "error": error,
            **confirmation.context,
        },
        status=status,
    )


def _service() -> RecordsService:
    return RecordsService()


def conflict_text(error: Conflict) -> str:
    texts = {
        "stale_revision": gettext("O registro mudou desde que a página abriu. Atualize a página e tente de novo."),
        "signed": gettext("O atendimento já foi assinado e não muda; use um adendo."),
        "issued": gettext("O documento já foi emitido e não muda; substitua-o."),
        "empty": gettext("Preencha ao menos uma seção antes de assinar."),
        "professional_required": gettext("Só um profissional com conselho cadastrado na agenda assina."),
        "not_signed": gettext("Só um atendimento assinado recebe adendo."),
        "not_issued": gettext("Só um documento emitido é substituído."),
        "already_set_up": gettext("O prontuário já foi configurado nesta organização."),
        "app_inactive": gettext("O aplicativo que escreve este documento está desativado; ele fica só para leitura."),
        "allergy": gettext("Marque a confirmação do aviso de alergia para emitir; o texto foi mantido."),
    }
    return texts.get(error.code, gettext("A operação conflita com o estado atual."))


def _errors(error: InvalidInput) -> str:
    return " ".join(text for texts in error.errors.values() for text in texts)


def _revision(request: HttpRequest, name: str = "revision") -> int:
    try:
        return int(request.POST.get(name, ""))
    except ValueError:
        return 0


def _key(request: HttpRequest) -> str:
    return (request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex


def _posted(request: HttpRequest) -> Any:
    """The data of a page's form: bound on any POST, even an empty one, so it is refused with its errors."""
    return request.POST if request.method == "POST" else None


# The extensions of the files the chart takes (AttachForm); the core checks the content against the extension.
ATTACHMENT_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png")


def _stored_name(base: str, upload: Any) -> str:
    """The name kept for an uploaded file: ``base`` and the extension sent, never the name (#194).

    The name sent may carry the patient's, so it is never kept; the extension is, because the core
    accepts a file only when its content matches its extension (a name without one was always refused).
    """
    from pathlib import PurePath

    extension = PurePath(upload.name or "").suffix.lower()
    return base + extension if extension in ATTACHMENT_EXTENSIONS else base


def _uuid(value: Any) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        raise Http404 from None


def _patient(request: HttpRequest, patient_id: UUID) -> Any:
    """The patient header of med_patients (#136): name, code, age, sex, status and warnings; None if unreadable."""
    try:
        return PatientService().header(actor=request.user, patient_id=patient_id)
    except (NotFound, Forbidden):
        return None


def _strip_allergies(request: HttpRequest, chart_id: UUID) -> tuple[Any, ...] | None:
    """The active allergies of the chart for the clinical strip (#137), severe first; the read is in the trail.

    ``None`` when they could not be read: the strip says so, never that the patient has no allergy.
    """
    try:
        rows = _service().allergies(actor=request.user, chart_id=chart_id)
    except (NotFound, Forbidden):
        return None
    return tuple(row for row in rows if row.status == "active")


def _panels(request: HttpRequest, organization_id: UUID, slot_name: str, **target: UUID) -> list[dict[str, Any]]:
    """The panels of a signed encounter or an issued document (#176), in this page's frame, by ``order`` then name.

    The contributions to the slot (``med_records.encounter_panels``, ``med_records.document_panels``; the deprecated
    registries contribute there too, #178) run through the core (``resolve_slot``: apps effective,
    gate, ``visible`` and ``context`` in the request's context, failures isolated). Only the
    ``sysid`` of the record goes to them.
    """
    from skeleton.web.slots import resolve_slot

    from .slots import page_code

    shown = []
    for item in resolve_slot(request, slot_name, **target):
        html = _slot_panel_html(request, organization_id, slot_name, item, target)
        if html is not None:
            contribution = item.contribution
            shown.append({"code": page_code(contribution), "label": contribution.label, "html": html})
    return shown


def _slot_panel_html(
    request: HttpRequest, organization_id: UUID, slot_name: str, item: Any, target: dict[str, UUID]
) -> str | None:
    """A panel of a slot in this page's frame: its template with what its ``context`` returned and the sysid."""
    from django.template.loader import render_to_string

    from .slots import BY_NAME

    values = {
        **dict(item.data),
        "organization_id": organization_id,
        "slot": BY_NAME[slot_name],
        "contribution": item.contribution,
        **target,
    }
    try:
        with transaction.atomic():  # The template may still run lazy queries of the app.
            return render_to_string(item.contribution.template, values, request=request)
    except Exception as exc:  # noqa: BLE001 - one app's panel never breaks a clinical page
        logger.warning(
            "med_records.panel_failed", extra={"contribution": item.contribution.name, "error": type(exc).__name__}
        )
        return None


def _context(organization_id: UUID, **values: Any) -> dict[str, Any]:
    return {"organization_id": organization_id, **values}


# ------------------------------------------------------------------------------------ home and setup


SEARCH_LENGTH = 100


def _draft_rows(request: HttpRequest, organization_id: UUID, drafts: tuple[Any, ...]) -> list[dict[str, Any]]:
    """The actor's drafts with the patient each one is about (by PatientService) and the page that resumes it."""
    from django.urls import reverse

    names = {}
    if drafts:
        try:
            patients = PatientService().summaries(
                actor=request.user, patient_ids=tuple(dict.fromkeys(item.patient_id for item in drafts))[:200]
            )
        except (Forbidden, InvalidInput):
            patients = ()
        names = {item.sysid: item for item in patients}
    rows = []
    for item in drafts:
        if item.kind == "encounter":
            label = ""  # The template names the kind of encounter (records_label "encounter_kind").
            url = reverse("med_records:encounter_edit", args=(organization_id, item.sysid))
        else:
            label = item.title or record_kind_label(item.subtype)
            url = _document_draft_url(request, organization_id, item.subtype, item.sysid)
        days = _waiting_days(request, item.updated_at)
        rows.append(
            {
                "draft": item,
                "label": label,
                "url": url,
                "patient": names.get(item.patient_id),
                "days": days,
                "wait": waiting_text(days),
                "tone": "danger" if days >= LATE_DAYS else "warning" if days else "neutral",
            }
        )
    return rows


# From how many days on something that waits for the person is late: the badge asks attention.
LATE_DAYS = 3


def _waiting_days(request: HttpRequest, since: Any) -> int:
    """How many days of the clinic's calendar something waits: 0 for today."""
    from applications.med_patients.service_api import clinic_local, clinic_today

    actor = request.user
    return max(0, (clinic_today(actor=actor) - clinic_local(since, actor=actor).date()).days)


def waiting_text(days: int) -> str:
    if days <= 0:
        return gettext("Hoje")
    return ngettext("Há %(days)d dia", "Há %(days)d dias", days) % {"days": days}


def _settings_link(request: HttpRequest, organization_id: UUID, archives: tuple[Any, ...]) -> str:
    """The explicit way to Configurações › Prontuário (#240), for who changes something there.

    Who manages the access or writes an archive, once the records are set up; empty for anyone else.
    """
    from django.urls import reverse

    reading = _service().reading(actor=request.user)
    if not reading.configured or not (reading.manages or any(item.writable for item in archives)):
        return ""
    entry = settings_entry(request)
    return reverse(entry, args=(organization_id,)) if entry else ""


@clinic_page()
def home(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The entry of the records: for who reads an archive, what waits for that person ("Meus rascunhos", #464).

    Who reads no clinical archive reads why (#218): who works in the charts may ask for an archive;
    anyone else reads that the chart is for the health professionals, with no invitation to ask for
    an access it should not have. A search posted here still answers (the address before #464).
    """
    archives = _service().archives(actor=request.user)
    if archives and request.method != "POST":
        return redirect("med_records:drafts", organization_id)
    return _search_page(request, organization_id, archives)


@clinic_page()
def search_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """ "Buscar no prontuário" (#133, #464): find a patient to open the chart; only for who reads an archive."""
    archives = _service().archives(actor=request.user)
    if not archives:
        raise Http404
    return _search_page(request, organization_id, archives)


def _search_page(request: HttpRequest, organization_id: UUID, archives: tuple[Any, ...]) -> HttpResponse:
    """The search goes by POST: the term (a name, a CPF) never lands in the URL, the history, a log or the title."""
    reading = _service().reading(actor=request.user)
    settings_url = _settings_link(request, organization_id, archives)
    context = _context(
        organization_id,
        records_section="search",
        archives=archives,
        manager=reading.manages,
        reading=reading,
        settings_url=settings_url,
        query="",
        results=None,
        search_error="",
    )
    if archives:
        query = (request.POST.get("q") or "").strip()[:SEARCH_LENGTH] if request.method == "POST" else ""
        if query:
            context["query"] = query
            try:
                context["results"] = PatientService().search(actor=request.user, query=query, page_size=20).items
            except Forbidden:
                context["search_error"] = gettext("Você não tem acesso ao cadastro de pacientes.")
            except InvalidInput as error:
                context["search_error"] = _errors(error)
    return render(request, "med_records/home.html", context)


@clinic_page()
def drafts_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """ "Meus rascunhos" (#313, #464): what the actor started and did not sign, and what else waits for the actor.

    Only the actor's own, with the patient of each one in the body and never in the title; who
    reads no clinical archive has no such page. The drafts of other apps come by the slot
    ``med_records.drafts``.
    """
    archives = _service().archives(actor=request.user)
    if not archives:
        raise Http404
    drafts = _draft_rows(request, organization_id, _service().my_drafts(actor=request.user))
    return render(
        request,
        "med_records/drafts.html",
        _context(
            organization_id,
            records_section="drafts",
            drafts=drafts,
            summary=_drafts_summary(drafts),
            waiting=_waiting_rows(request, organization_id, archives),
            settings_url=_settings_link(request, organization_id, archives),
        ),
    )


def _drafts_summary(drafts: list[dict[str, Any]]) -> str:
    """ "5 rascunhos: 3 atendimentos e 2 documentos. O mais antigo espera há 3 dias." """
    if not drafts:
        return ""
    encounters = sum(1 for row in drafts if row["draft"].kind == "encounter")
    documents = len(drafts) - encounters
    parts = []
    if encounters:
        parts.append(ngettext("%(count)d atendimento", "%(count)d atendimentos", encounters) % {"count": encounters})
    if documents:
        parts.append(ngettext("%(count)d documento", "%(count)d documentos", documents) % {"count": documents})
    total = ngettext("%(count)d rascunho", "%(count)d rascunhos", len(drafts)) % {"count": len(drafts)}
    text = f"{total}: {gettext(' e ').join(parts)}."
    days = max(row["days"] for row in drafts)
    if not days:
        return text
    oldest = ngettext("O mais antigo espera há %(days)d dia.", "O mais antigo espera há %(days)d dias.", days)
    return f"{text} {oldest % {'days': days}}"


def _waiting_rows(request: HttpRequest, organization_id: UUID, archives: tuple[Any, ...]) -> list[dict[str, Any]]:
    """ "Também esperam você": the reports queue of the archives the actor writes, with how long the oldest waits."""
    from django.urls import reverse

    if not any(item.writable for item in archives):
        return []
    queue = _service().pending_reports(actor=request.user)
    # The draft of another professional waits for its author, not for the actor.
    items = [item for item in queue if item.kind != "draft" or item.author_id == request.user.pk]
    if not items:
        return []
    count = len(items)
    days = _waiting_days(request, items[0].since)
    title = ngettext("%(count)d laudo pendente", "%(count)d laudos pendentes", count) % {"count": count}
    detail = (
        ngettext("O mais antigo há %(days)d dia", "O mais antigo há %(days)d dias", days) % {"days": days}
        if days
        else gettext("Desde hoje")
    )
    return [
        {
            "title": title,
            "detail": detail,
            "icon": "files",
            "tone": "warning" if days >= LATE_DAYS else "",
            "action": {
                "label": gettext("Abrir"),
                "url": reverse("med_records:reports_pending", args=(organization_id,)),
                "subject": title,
            },
        }
    ]


def _managed_archives(request: HttpRequest) -> tuple[Any, ...]:
    """The archives of the organization for who manages their access (#218), or none for anyone else."""
    try:
        return _service().managed_archives(actor=request.user)
    except Forbidden:
        return ()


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


def _setup_flow(request: HttpRequest, code: str) -> Any:
    """The clinic setup assistant at the step ``code`` (#242); 404 for who does not manage the access."""
    try:
        return PatientService().setup_flow(actor=request.user, current=code)
    except Forbidden:
        raise Http404 from None


@clinic_page()
def setup_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Prontuário" of the clinic setup assistant (#242): the clinic's archive and who writes in it."""
    from skeleton.service_api.organizations import OrganizationService

    flow = _setup_flow(request, "med_records.archives")
    if flow.blocked and flow.pending is not None:
        messages.info(request, gettext("Conclua primeiro o passo “%(step)s”.") % {"step": flow.pending.label})
        return redirect(flow.pending.url_name, organization_id)
    archives = _managed_archives(request)
    if archives:
        return render(
            request, "med_records/setup.html", _context(organization_id, setup_flow=flow, archive=archives[0])
        )
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = record_forms.SetupForm(
        request.POST or None, groups=groups, initial=_profile_initial(request, record_forms.SetupForm)
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().setup(
                        actor=request.user,
                        mode=values["mode"],
                        name=values["name"],
                        member_group_ids=tuple(UUID(value) for value in values["member_groups"]),
                        idempotency_key=f"page-setup-{organization_id}",
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Prontuário criado."))
                return redirect("med_patients:clinic_setup", organization_id)
    return render(
        request,
        "med_records/setup.html",
        _context(organization_id, setup_flow=flow, archive=None, form=form),
        status=status,
    )


def _grantees(request: HttpRequest, table_key: str, record_id: UUID) -> tuple[list[str], list[str]]:
    """Who writes (reads and changes) and who only reads a record, by name: groups, people and roles (#219)."""
    from skeleton.service_api.access import AccessService
    from skeleton.service_api.identity import IdentityService
    from skeleton.service_api.organizations import OrganizationService

    grants = AccessService().record_grants(actor=request.user, table_key=table_key, record_id=record_id)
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


# ------------------------------------------------------------------------ Configurações › Prontuário (#240)


def _manages_access(request: HttpRequest) -> bool:
    from skeleton.service_api.access import AccessService

    return "access.manage" in AccessService().capabilities(actor=request.user)


def settings_entry(request: HttpRequest) -> str:
    """The first tab of Configurações › Prontuário the actor opens, or "" (#240).

    The clinical archives for who manages the access; the clinic's templates for who reads an
    archive. Only presentation: every tab keeps its own authorization.
    """
    if _manages_access(request):
        return "med_records:settings_archives"
    if _service().archives(actor=request.user):
        return "med_records:settings_templates"
    return ""


def _settings_context(request: HttpRequest, organization_id: UUID, section: str, **values: Any) -> dict[str, Any]:
    """What every page of Configurações › Prontuário shares: its tab and the tabs the actor opens (#240)."""
    reads = bool(_service().archives(actor=request.user))
    manages = _manages_access(request)
    return _context(
        organization_id,
        settings_section=section,
        settings_tabs={
            "archives": manages,
            "templates": reads,
            "reports": reads,
            "labs": reads or manages,
            "references": reads or manages,
        },
        **values,
    )


@require_GET
@clinic_page()
def settings_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Configurações › Medvita › Prontuário (#240): the first tab the actor opens.

    The core guards this route with ``apps.manage`` (the screen of the manifest); each tab keeps
    its own authorization, so who configures without administering arrives by the routine's link.
    """
    entry = settings_entry(request)
    if not entry:
        raise Http404
    return redirect(entry, organization_id)


@never_cache
@clinic_page()
def settings_archives(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The clinical archives that exist (#219, #240): who reads and writes each one, and its name.

    Only who manages the access (``managed_archives``); never a chart or clinical content (#218).
    Without an archive yet, the first form of the setup. Renaming has its own page.
    """
    archives = _managed_archives(request)
    if not archives:
        if not _manages_access(request):
            raise Http404
        return redirect("med_records:setup", organization_id)
    rows = []
    for archive in archives:
        writers, readers = _grantees(request, ARCHIVE_TABLE, archive.sysid)
        rows.append({"archive": archive, "writers": writers, "readers": readers})
    return render(
        request,
        "med_records/settings_archives.html",
        _settings_context(request, organization_id, "archives", rows=rows),
    )


@never_cache
@clinic_page()
def settings_archive(request: HttpRequest, organization_id: UUID, archive_id: UUID) -> HttpResponse:
    """Rename a clinical archive (#219, #240), in its own page, with its revision as CAS."""
    archive = next((item for item in _managed_archives(request) if item.sysid == archive_id), None)
    if archive is None or not archive.writable:
        raise Http404
    form = record_forms.ArchiveNameForm(_posted(request), initial={"name": archive.name})
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().rename_archive(
                        actor=request.user,
                        archive_id=archive.sysid,
                        name=form.cleaned_data["name"],
                        expected_revision=_revision_of(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Arquivo clínico renomeado."))
                return redirect("med_records:settings_archives", organization_id)
    return render(
        request,
        "med_records/settings_archive.html",
        _settings_context(
            request,
            organization_id,
            "archives",
            archive=archive,
            form=form,
            revision=request.POST.get("expected_revision") or archive.revision,
        ),
        status=status,
    )


def _revision_of(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("expected_revision") or "")
    except ValueError:
        return 0


# ------------------------------------------------------------------------------------ lab catalog

LAB_FORMS = {
    "range": record_forms.LabRangeForm,
    "marker": record_forms.LabMarkerForm,
    "panel": record_forms.LabPanelForm,
}
# The list of each kind of the catalog, and what its "Nova …" page says (#240).
LAB_LISTS = {
    "range": "med_records:settings_lab_ranges",
    "marker": "med_records:settings_lab_markers",
    "panel": "med_records:settings_lab_panels",
}
LAB_NEW = {
    # kind: (heading, submit)
    "range": (gettext_lazy("Nova faixa do laboratório"), gettext_lazy("Salvar faixa")),
    "marker": (gettext_lazy("Novo marcador"), gettext_lazy("Salvar marcador")),
    "panel": (gettext_lazy("Novo painel"), gettext_lazy("Salvar painel")),
}


def _lab_saved(kind: str) -> str:
    return {
        "range": gettext("Faixa do laboratório salva."),
        "marker": gettext("Marcador salvo."),
        "panel": gettext("Painel salvo."),
    }[kind]


def _years(value: int | None) -> int | None:
    return None if value is None else value * 12


def _create_lab_item(request: HttpRequest, kind: str, archive_id: UUID, form: Any) -> None:
    values = form.cleaned_data
    service, key = _service(), _key(request)
    if kind == "range":
        service.create_lab_range(
            actor=request.user,
            archive_id=archive_id,
            marker_ref=values["marker"],
            lab_name=values["lab_name"],
            sex=values["sex"],
            pregnancy=values["pregnancy"],
            age_min_months=_years(values["age_min_years"]),
            age_max_months=_years(values["age_max_years"]),
            low=values["low"],
            high=values["high"],
            label=values["label"],
            idempotency_key=key,
        )
    elif kind == "marker":
        service.create_lab_marker(actor=request.user, archive_id=archive_id, idempotency_key=key, **values)
    else:
        chosen = set(values["markers"])
        # The panel keeps the order of the list on the page, not the order the browser posted.
        refs = tuple(ref for ref, _label in form.fields["markers"].choices if ref in chosen)
        service.create_lab_panel(
            actor=request.user,
            archive_id=archive_id,
            code=values["code"],
            name=values["name"],
            marker_refs=refs,
            personal=values["personal"],
            idempotency_key=key,
        )


def _limits_text(item: Any) -> str:
    low, high = item.low.replace(".", ","), item.high.replace(".", ",")
    if low and high:
        return f"{low} – {high}"
    return f"≥ {low}" if low else f"≤ {high}"


def _age_text(months: int) -> str:
    if months % 12 == 0:
        return gettext("%(years)s anos") % {"years": months // 12}
    return gettext("%(months)s meses") % {"months": months}


def _ages_text(item: Any) -> str:
    low, high = item.age_min_months, item.age_max_months
    if low is None and high is None:
        return gettext("Qualquer idade")
    if high is None:
        return gettext("A partir de %(age)s") % {"age": _age_text(low)}
    if low is None:
        return gettext("Antes de %(age)s") % {"age": _age_text(high)}
    return gettext("De %(low)s até antes de %(high)s") % {"low": _age_text(low), "high": _age_text(high)}


def _lab_archive(request: HttpRequest) -> tuple[tuple[Any, ...], Any]:
    """The archives of the lab catalog and the one of the page: ``archive`` posted or in the query, else the first.

    Who reads an archive sees its catalog; who manages the access configures the catalog of every
    archive without reading the charts (#218). Anyone else gets 404.
    """
    archives = _service().archives(actor=request.user) or _managed_archives(request)
    if not archives:
        raise Http404
    chosen = request.POST.get("archive") or request.GET.get("archive") or ""
    return archives, next((item for item in archives if str(item.sysid) == chosen), archives[0])


def _marker_names(request: HttpRequest, archive: Any) -> dict[str, Any]:
    return {
        item.ref: item
        for item in _service().lab_markers(actor=request.user, archive_id=archive.sysid, include_inactive=True)
    }


def _lab_list(
    request: HttpRequest, organization_id: UUID, kind: str, archives: Any, archive: Any, **values: Any
) -> HttpResponse:
    """A list of the archive's own lab catalog (#186, #240): its sub-tab, the archive choice and "Nova …"."""
    markers = _service().lab_markers(actor=request.user, archive_id=archive.sysid)
    return render(
        request,
        f"med_records/settings_lab_{kind}s.html",
        _settings_context(
            request,
            organization_id,
            "labs",
            lab_section=kind,
            archives=archives,
            archive=archive,
            catalog_size=sum(1 for item in markers if item.origin == "catalog"),
            **values,
        ),
    )


# The reference tables of the page "Bases de referência" (#377), in this order: key of
# ``reference_tables``, the table's name (a proper name, not translated), what it holds and who publishes it.
_REFERENCE_TABLES = (
    ("icd10", "CID-10", gettext_lazy("Diagnósticos"), "DATASUS"),
    ("tuss", "TUSS", gettext_lazy("Exames laboratoriais do catálogo de referência"), "ANS"),
    ("loinc", "LOINC", gettext_lazy("Termos de laboratório"), "Regenstrief Institute"),
)


@never_cache
@clinic_page()
def settings_references(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Configurações › Prontuário › Bases de referência (#377): the public tables that come with the installation.

    CID-10, TUSS and LOINC with release and size, and the notice the LOINC license asks for wherever
    its content is shown. Who configures the archive sees it, as the laboratory catalog.
    """
    context = _settings_context(request, organization_id, "references")
    if not context["settings_tabs"]["references"]:
        raise Http404
    tables = {item.key: item for item in _service().reference_tables(actor=request.user)}
    context["rows"] = [
        {
            "name": name,
            "detail": detail,
            "source": source,
            "version": tables[key].version,
            "size": number_format(tables[key].size, force_grouping=True),
            "loaded": bool(tables[key].size),
        }
        for key, name, detail, source in _REFERENCE_TABLES
    ]
    return render(request, "med_records/settings_references.html", context)


@never_cache
@clinic_page()
def settings_lab_ranges(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The clinic's laboratory ranges of the archive (#186, #240); the reference catalog never changes here."""
    archives, archive = _lab_archive(request)
    names = _marker_names(request, archive)
    ranges = [
        {"item": item, "marker": names.get(item.marker_ref), "limits": _limits_text(item), "ages": _ages_text(item)}
        for item in _service().lab_ranges(
            actor=request.user, archive_id=archive.sysid, own_only=True, include_inactive=True
        )
    ]
    return _lab_list(request, organization_id, "range", archives, archive, ranges=ranges)


@never_cache
@clinic_page()
def settings_lab_markers(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The archive's own markers (#186, #240)."""
    archives, archive = _lab_archive(request)
    own_markers = _service().lab_markers(
        actor=request.user, archive_id=archive.sysid, own_only=True, include_inactive=True
    )
    # A LOINC code is shown only with the official name of its term (#377), read once for the whole list.
    terms = {
        term.code: term
        for term in _service().loinc_terms(actor=request.user, codes=sorted({m.loinc for m in own_markers if m.loinc}))
    }
    rows = [{"item": item, "loinc": terms.get(item.loinc)} for item in own_markers]
    return _lab_list(request, organization_id, "marker", archives, archive, own_markers=rows)


@never_cache
@clinic_page()
def settings_lab_panels(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The archive's own panels (#186, #240)."""
    archives, archive = _lab_archive(request)
    names = _marker_names(request, archive)
    panels = [
        {"item": item, "markers": ", ".join(names[ref].name for ref in item.marker_refs if ref in names)}
        for item in _service().lab_panels(
            actor=request.user, archive_id=archive.sysid, own_only=True, include_inactive=True
        )
    ]
    return _lab_list(request, organization_id, "panel", archives, archive, panels=panels)


def _lab_new(request: HttpRequest, organization_id: UUID, kind: str) -> HttpResponse:
    """A new item of the archive's own lab catalog, in its own page (#186, #240): saved, back to its list."""
    from django.urls import reverse

    archives, archive = _lab_archive(request)
    if not archive.writable:
        raise Http404
    if kind == "marker":
        source = reverse("med_records:live_loinc", args=(organization_id,))
        extra = {"loinc": loinc_field(source=source, actor=request.user)}
    else:
        extra = {"markers": _service().lab_markers(actor=request.user, archive_id=archive.sysid)}
    form = LAB_FORMS[kind](_posted(request), **extra)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _create_lab_item(request, kind, archive.sysid, form)
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error, record_forms.LAB_ALIASES)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, _lab_saved(kind))
                return redirect(f"{reverse(LAB_LISTS[kind], args=(organization_id,))}?archive={archive.sysid}")
    heading, submit = LAB_NEW[kind]
    return render(
        request,
        "med_records/settings_lab_new.html",
        _settings_context(
            request,
            organization_id,
            "labs",
            lab_section=kind,
            archive=archive,
            form=form,
            heading=heading,
            submit_label=submit,
            back_url=f"{reverse(LAB_LISTS[kind], args=(organization_id,))}?archive={archive.sysid}",
            idempotency_key=request.POST.get("idempotency_key") or uuid.uuid4().hex,
        ),
        status=status,
    )


@never_cache
@clinic_page()
def settings_lab_range_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return _lab_new(request, organization_id, "range")


@never_cache
@clinic_page()
def settings_lab_marker_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return _lab_new(request, organization_id, "marker")


@never_cache
@clinic_page()
def settings_lab_panel_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return _lab_new(request, organization_id, "panel")


# ------------------------------------------------------------------------------------ patient tab


def _patient_tab_context(
    request: HttpRequest, organization_id: UUID, patient_id: UUID, current: str, archive_id: str | None = None
) -> dict[str, Any]:
    """What the two tabs of this app on the patient page share: the patient header, the row of tabs and the archive.

    Who reads no clinical archive (the reception, the finance) or not the patient gets 404. The
    archive is ``archive_id`` or ``?archive=<sysid>``, else the first one the actor reads; ``chart``
    is the patient's chart in it, or ``None``.
    """
    from django.urls import NoReverseMatch, reverse

    patient = _patient(request, patient_id)
    archives = _service().archives(actor=request.user)
    if patient is None or not archives:
        raise Http404
    tabs = []
    for tab in PatientService().page_tabs(actor=request.user, patient_id=patient_id):
        try:
            url = reverse(tab.url_name, args=(organization_id, patient_id))
        except NoReverseMatch:
            continue
        tabs.append({"label": tab.label, "icon": tab.icon, "url": url, "current": tab.code == current})
    chosen = archive_id or request.GET.get("archive")
    archive = next((item for item in archives if str(item.sysid) == chosen), archives[0])
    charts = {
        chart.archive_id: chart for chart in _service().charts_for_patient(actor=request.user, patient_id=patient_id)
    }
    return _context(
        organization_id,
        patient=patient,
        patient_header=patient,
        header_actions=[],
        tabs=tabs,
        archives=archives,
        archive=archive,
        chart=charts.get(archive.sysid),
    )


def _appointments_of(request: HttpRequest, appointment_ids: list[UUID | None]) -> dict[UUID, Any]:
    """The appointments the encounters came from (#199), read by the agenda: code and start, by id.

    One read for the page (#310), whose history holds at most 50 encounters; an appointment the
    actor does not read is left out (the row then says nothing of it).
    """
    from applications.med_scheduling.service_api import SchedulingService

    wanted = tuple(dict.fromkeys(item for item in appointment_ids if item is not None))
    if not wanted:
        return {}
    try:
        found = SchedulingService().appointments_by_id(actor=request.user, appointment_ids=wanted)
    except (NotFound, Forbidden):
        return {}
    return {item.sysid: item for item in found}


def _chart_actions(organization_id: UUID, chart: Any, *, primary: bool = True) -> list[dict[str, Any]]:
    """What who writes in the chart starts from the patient's tabs (#240): each action opens its own page."""
    from django.urls import reverse

    if not chart.writable:
        return []
    return [
        {
            "label": gettext("Novo atendimento"),
            "url": reverse("med_records:encounter_new", args=(organization_id, chart.sysid)),
            "icon": "encounter",
            "primary": primary,
        },
        {
            "label": gettext("Pedir exames"),
            "url": reverse("med_records:lab_order_new", args=(organization_id, chart.sysid)),
            "icon": "diagnosis",
        },
        {
            "label": gettext("Novo documento"),
            "url": reverse("med_records:document_new", args=(organization_id, chart.sysid)),
            "icon": "clinical_document",
            "more": True,
        },
        {
            "label": gettext("Lançar resultados"),
            "url": reverse("med_records:lab_results_new", args=(organization_id, chart.sysid)),
            "icon": "diagnosis",
            "more": True,
        },
        {
            "label": gettext("Emitir laudo"),
            "url": reverse("med_records:report_new", args=(organization_id, chart.sysid)),
            "icon": "diagnosis",
            "more": True,
        },
        {
            "label": gettext("Anexar arquivo"),
            "url": reverse("med_records:chart_attach", args=(organization_id, chart.sysid)),
            "icon": "files",
            "more": True,
        },
    ]


def _lab_actions(organization_id: UUID, chart: Any) -> list[dict[str, Any]]:
    """What who writes in the chart starts from its exams (#464): the results first, then an order or a report."""
    from django.urls import reverse

    if not chart.writable:
        return []
    args = (organization_id, chart.sysid)
    return [
        {
            "label": gettext("Lançar resultados"),
            "url": reverse("med_records:lab_results_new", args=args),
            "icon": "diagnosis",
            "primary": True,
        },
        {"label": gettext("Pedir exames"), "url": reverse("med_records:lab_order_new", args=args), "icon": "diagnosis"},
        {"label": gettext("Emitir laudo"), "url": reverse("med_records:report_new", args=args), "icon": "diagnosis"},
    ]


def _slot_chart_actions(request: HttpRequest, chart: Any) -> list[dict[str, Any]]:
    """The actions other apps put on the chart (``med_records.chart_actions``, #464), as buttons of the header.

    Only for who writes in the chart; each one is a link to a page of its app, which authorizes again.
    """
    from skeleton.web.slots import resolve_slot

    from .slots import CHART_ACTIONS

    if not chart.writable:
        return []
    return [
        {"label": item.contribution.label, "url": item.url, "action_icon": "arrow-right"}
        for item in resolve_slot(request, CHART_ACTIONS, patient_id=chart.patient_id, chart_id=chart.sysid)
        if item.enabled and item.url and item.contribution.method == "get"
    ]


@never_cache
@clinic_page()
def patient_section(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The "Prontuário" tab of the patient page: the chart of the chosen archive, as a timeline (#354).

    No form of its own (#240): a new encounter, document, lab order, results or attachment is an
    action of the header, each with its own page.
    """
    from django.urls import reverse

    from skeleton.service_api.search import record_recent_access
    from skeleton.web.fragments import deferred_region_html

    context = _patient_tab_context(request, organization_id, patient_id, "med_records.chart")
    chart = context["chart"]
    if chart is not None:
        if request.method == "GET":
            record_recent_access(actor=request.user, concept="med_records.chart", ref=chart.patient_id)
        drafts = _service().my_drafts(actor=request.user, chart_id=chart.sysid, limit=1)
        resume_url = ""
        if drafts:
            draft = drafts[0]
            resume_url = (
                reverse("med_records:encounter_edit", args=(organization_id, draft.sysid))
                if draft.kind == "encounter"
                else _document_draft_url(request, organization_id, draft.subtype, draft.sysid)
            )
        if resume_url:
            context["header_actions"].append(
                {"label": gettext("Retomar rascunho"), "url": resume_url, "icon": "encounter", "primary": True}
            )
        actions = _chart_actions(organization_id, chart, primary=not resume_url)
        # #464: what other apps start in the chart ("Nova receita") comes after "Pedir exames", in sight.
        context["header_actions"] += actions[:2] + _slot_chart_actions(request, chart) + actions[2:]
        if resume_url and actions:
            actions[0]["more"] = True  # The own draft is the main action: a new encounter goes to the menu.
        context["header_actions"].append(
            {
                "label": gettext("Alergias e medicamentos"),
                "url": reverse("med_records:lists", args=(organization_id, chart.sysid)),
                "icon": "allergy",
                "more": True,
            }
        )
        if chart.can_read_access_log:
            # #202: only for who opens the trail (the owner of the archive or an administrator).
            context["header_actions"].append(
                {
                    "label": gettext("Trilha de leitura"),
                    "url": reverse("med_records:access_log", args=(organization_id, chart.sysid)),
                    "icon": "audit",
                    "more": True,
                }
            )
        # The alerts strip shows the active allergies and medications only (#372): the lists of the
        # chart, not ``chart_summary``, which also reads the latest encounters the timeline reads again.
        context.update(
            summary={
                "allergies": [
                    item
                    for item in _service().allergies(actor=request.user, chart_id=chart.sysid)
                    if item.status == "active"
                ],
                "medications": [
                    item
                    for item in _service().medications(actor=request.user, chart_id=chart.sysid)
                    if item.status == "active"
                ],
            },
            resume_url=resume_url,
            lab_views=_lab_views(organization_id, chart, current=""),
            attachments_region=deferred_region_html(
                reverse("med_records:chart_attachments", args=(organization_id, chart.sysid)),
                request=request,
                label=gettext("Carregando os anexos…"),
                title=gettext("Anexos do prontuário"),
            ),
            **_timeline(request, organization_id, chart),
        )
    return render(request, "med_records/patient_section.html", context)


@never_cache
@require_GET
@clinic_page()
def chart_attachments(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The files of the chart beside its timeline, a deferred region (#464)."""
    from django.urls import reverse

    from skeleton.web.fragments import render_fragment

    try:
        chart = _service().chart(actor=request.user, chart_id=chart_id)
        attachments = _service().attachments(actor=request.user, chart_id=chart_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return render_fragment(
        request,
        "med_records/_chart_attachments.html",
        {"organization_id": organization_id, "chart": chart, "attachments": attachments},
        title=gettext("Anexos do prontuário"),
        back_url=reverse("med_records:patient_section", args=(organization_id, chart.patient_id)),
    )


# ---------------------------------------------------------------------- the timeline of the chart (#354)

TIMELINE_PAGE = 20
TIMELINE_SALT = "med_records.timeline"
TIMELINE_SHOW = {
    "all": gettext_lazy("Tudo"),
    "encounters": gettext_lazy("Atendimentos"),
    "documents": gettext_lazy("Documentos"),
    "labs": gettext_lazy("Exames"),
}


def _timeline_cursor(token: str) -> tuple[str | None, Any]:
    """The encounter cursor and the upper bound of a page of the timeline, from the signed token of its link.

    The token carries no patient data (a cursor of the service and a moment), and it is signed so a
    hand-made one cannot widen the page: a bad one is a 404.
    """
    from datetime import datetime

    from django.core import signing

    if not token:
        return None, None
    try:
        value = signing.loads(token, salt=TIMELINE_SALT)
        return str(value["c"]), datetime.fromisoformat(value["u"])
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise Http404 from None


def _encounter_summary(info: Any) -> tuple[str, str]:
    """The chief complaint and the principal diagnosis of an encounter, for its line in the timeline."""
    reason = diagnosis = ""
    for section in info.sections:
        kind = SECTION_TYPES.get(section.section_type, section.type_version)
        data = json.loads(section.data_json)
        if not reason and section.section_type == "med_records.anamnesis":
            reason = str(data.get("chief_complaint") or "").strip()
        for field in kind.fields if kind and not diagnosis else ():
            if field.kind == "icd10_list" and data.get(field.name):
                first = next((item for item in data[field.name] if item.get("primary")), data[field.name][0])
                diagnosis = f"{first.get('code', '')} {first.get('description', '')}".strip()
                break
    return reason, diagnosis


def _local_moment(value: Any) -> Any:
    """A date or a moment as an aware moment, for the order and the month of the timeline."""
    from datetime import date, datetime, time

    from django.utils import timezone

    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return timezone.make_aware(datetime.combine(value, time.min))
    return timezone.now()  # A draft document has no issue yet: it is the newest record.


def _timeline(request: HttpRequest, organization_id: UUID, chart: Any) -> dict[str, Any]:
    """The "Prontuário" tab as one line of time (#354): encounters, documents, lab orders and results by month.

    "Tudo" and "Atendimentos" page by the encounters (20 at a time, their content in one read of the
    service, which records the trail); the documents and exams of a page are those between the oldest
    encounter of the page and the one of the page before, so every record appears on exactly one page.
    "Documentos" and "Exames" list theirs whole, as the tables did. Each entry carries ``at``, the moment
    shown in the "Quando" column of the trail (#376): none for a draft document, a date for the results.
    """
    from django.core import signing
    from django.utils import timezone
    from django.utils.formats import date_format

    show = request.GET.get("show", "all")
    if show not in TIMELINE_SHOW:
        show = "all"
    cursor, upper = _timeline_cursor(request.GET.get("cursor", ""))
    service = _service()
    entries: list[dict[str, Any]] = []
    next_token = ""
    lower = None
    if show in ("all", "encounters"):
        try:
            page = service.encounter_timeline(
                actor=request.user, chart_id=chart.sysid, cursor=cursor, page_size=TIMELINE_PAGE
            )
        except InvalidInput:
            raise Http404 from None
        if page.next_cursor:
            lower = page.items[-1].header.occurred_at
            next_token = signing.dumps({"c": page.next_cursor, "u": lower.isoformat()}, salt=TIMELINE_SALT)
        origins = _appointments_of(request, [info.header.appointment_id for info in page.items])
        for info in page.items:
            reason, diagnosis = _encounter_summary(info)
            entries.append(
                {
                    "kind": "encounter",
                    "when": info.header.occurred_at,
                    "at": info.header.occurred_at,
                    "item": info.header,
                    "info": info,
                    "sections": _sections(info),
                    "reason": reason,
                    "diagnosis": diagnosis,
                    "appointment": origins.get(info.header.appointment_id),
                }
            )
    others: list[dict[str, Any]] = []
    if show in ("all", "documents"):
        for item in service.documents(actor=request.user, chart_id=chart.sysid):
            # #477: the own draft of a kind with its own editor goes on there; the rest opens its page.
            mine = not item.issued and item.author_id == request.user.pk
            others.append(
                {
                    "kind": "document",
                    "when": _local_moment(item.issued_at),
                    "at": item.issued_at,
                    "item": item,
                    "url": (_own_editor(request, organization_id, item.kind, item.sysid) if mine else "") or "",
                }
            )
    if show in ("all", "labs"):
        for item in service.lab_orders(actor=request.user, chart_id=chart.sysid):
            others.append({"kind": "lab_order", "when": item.requested_at, "at": item.requested_at, "item": item})
        for item in service.lab_results(actor=request.user, chart_id=chart.sysid):
            others.append(
                {
                    "kind": "lab_results",
                    "when": _local_moment(item.collected_on),
                    "at": item.collected_on,
                    "item": item,
                }
            )
    if show == "all":
        others = [
            entry
            for entry in others
            if (lower is None or entry["when"] >= lower) and (upper is None or entry["when"] < upper)
        ]
    entries += others
    entries.sort(key=lambda entry: entry["when"], reverse=True)
    if entries and not cursor:
        # #376: the marker of the newest record of the chart is full; the others are hollow.
        entries[0]["latest"] = True
    if show in ("all", "encounters") and not cursor:
        # The newest encounter comes open, with what was registered; the others, in one line each.
        first = next((entry for entry in entries if entry["kind"] == "encounter"), None)
        if first is not None:
            first["open"] = True
    months: list[dict[str, Any]] = []
    for entry in entries:
        local = timezone.localtime(entry["when"])
        key = (local.year, local.month)
        if not months or months[-1]["key"] != key:
            months.append({"key": key, "label": date_format(local, "F \\d\\e Y"), "entries": []})
        months[-1]["entries"].append(entry)
    base = {"archive": str(chart.archive_id)}
    filters = []
    for value, label in TIMELINE_SHOW.items():
        query = {**base, **({"show": value} if value != "all" else {})}
        filters.append({"label": label, "url": "?" + _urlencode(query) + "#timeline-heading", "current": value == show})
    next_url = ""
    if next_token:
        query = {**base, **({"show": show} if show != "all" else {}), "cursor": next_token}
        next_url = "?" + _urlencode(query) + "#timeline-heading"
    latest_url = "?" + _urlencode({**base, **({"show": show} if show != "all" else {})}) + "#timeline-heading"
    return {
        "timeline": months,
        "timeline_show": show,
        "timeline_filters": filters,
        "next_url": next_url,
        "paged": bool(cursor),
        "latest_url": latest_url,
    }


def _urlencode(query: dict[str, str]) -> str:
    from urllib.parse import urlencode

    return urlencode(query)


# ---------------------------------------------------------------------- the "Exames" tab and the chart (#189)

# The collections the table of the tab shows at once; the chart of each exam has all of them.
LAB_TABLE_COLUMNS = 8
OUT_OF_RANGE = ("low", "high")
TRENDS = {
    "up": ("↑", gettext_lazy("Subiu")),
    "down": ("↓", gettext_lazy("Caiu")),
    "stable": ("→", gettext_lazy("Estável")),
}


# The views of the exams of a chart (#464), by the value of ``?view=``.
LAB_VIEWS = {
    "evolution": gettext_lazy("Evolução"),
    "orders": gettext_lazy("Pedidos"),
    "results": gettext_lazy("Resultados"),
    "reports": gettext_lazy("Laudos"),
}


def _labs_url(organization_id: UUID, patient_id: UUID, view: str) -> str:
    """The exams of the patient open on one of the ``LAB_VIEWS``."""
    from django.urls import reverse

    return f"{reverse('med_records:patient_labs', args=(organization_id, patient_id))}?view={view}"


def _lab_views(organization_id: UUID, chart: Any, *, current: str) -> list[dict[str, Any]]:
    from django.urls import reverse

    address = reverse("med_records:patient_labs", args=(organization_id, chart.patient_id))
    rows = []
    for view, label in LAB_VIEWS.items():
        query = {"archive": str(chart.archive_id), **({"view": view} if view != "evolution" else {})}
        rows.append({"label": label, "url": f"{address}?{_urlencode(query)}", "current": view == current})
    return rows


def _out_mark(flag: str) -> str:
    """The word written next to a value out of its range, so the mark is not colour alone."""
    return {"low": gettext("baixo"), "high": gettext("alto")}.get(flag, "")


def _lab_grid(table: Any) -> list[dict[str, Any]]:
    """The rows of the table of markers by collection, as the tab draws them."""
    rows = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            if cell is None:
                cells.append(None)
                continue
            cells.append(
                {
                    "value": _decimal_shown(cell.value),
                    "text": cell.value_text,
                    "out": cell.flag in OUT_OF_RANGE,
                    "mark": _out_mark(cell.flag),
                }
            )
        arrow, label = TRENDS.get(row.trend, ("", ""))
        rows.append(
            {
                "panel": row.panel_name or gettext("Outros exames"),
                "name": row.marker_name,
                "unit": row.unit,
                "marker_id": row.marker_ref.split(":", 1)[1],
                "cells": cells,
                "trend": row.trend,
                "trend_arrow": arrow,
                "trend_label": label,
            }
        )
    return rows


@never_cache
@clinic_page()
def patient_labs(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The exams of the chart, inside the "Prontuário" tab (#189, #464): one view at a time.

    ``?view=`` chooses the evolution by collection (the default), the lab orders, the result sets or the
    reports. The same header, tabs and archive choice as the chart; reading the evolution goes to the
    chart's trail. Who reads no clinical archive gets 404.
    """
    context = _patient_tab_context(request, organization_id, patient_id, "med_records.chart")
    chart = context["chart"]
    if chart is not None:
        view = request.GET.get("view", "")
        if view not in LAB_VIEWS:
            view = "evolution"
        # #240: each action opens its own page, from the header.
        context["header_actions"] += _lab_actions(organization_id, chart)
        context.update(lab_view=view, lab_views=_lab_views(organization_id, chart, current=view))
        if view == "evolution":
            table = _service().lab_table(actor=request.user, chart_id=chart.sysid, columns=LAB_TABLE_COLUMNS)
            context.update(
                table=table,
                grid=_lab_grid(table),
                hidden_sets=table.set_count - sum(len(column.set_ids) for column in table.columns),
                # #201: a column may hold the sets of one day; the panel rows span the whole table.
                columns=[
                    {
                        "collected_on": column.collected_on,
                        "sets": list(zip(column.set_ids, column.set_codes, strict=True)),
                        "lab_name": column.lab_name,
                    }
                    for column in table.columns
                ],
                column_span=len(table.columns) + 2,
            )
        elif view == "orders":
            context["lab_orders"] = _service().lab_orders(actor=request.user, chart_id=chart.sysid)
        elif view == "results":
            context["lab_results"] = _service().lab_results(actor=request.user, chart_id=chart.sysid)
        else:
            # #362: the chart's reports, the issued ones and the actor's drafts.
            context["reports"] = _service().reports(actor=request.user, chart_id=chart.sysid)
    return render(request, "med_records/patient_labs.html", context)


def _evolution(request: HttpRequest, chart_id: UUID, marker_id: UUID) -> Any:
    """The evolution of a marker of the catalog or of the archive: the route carries only its ``sysid``."""
    for kind in ("g", "a"):
        try:
            return _service().lab_evolution(actor=request.user, chart_id=chart_id, marker_ref=f"{kind}:{marker_id}")
        except NotFound:
            continue
        except (Forbidden, InvalidInput):
            break
    raise Http404


def _chart_description(points: list[Any]) -> str:
    """What the chart shows, for who does not see it: how many points, when, how many out of the range."""
    from django.utils import formats

    if not points:
        return ""
    first = formats.date_format(points[0].at, "SHORT_DATE_FORMAT")
    last = formats.date_format(points[-1].at, "SHORT_DATE_FORMAT")
    total, out = len(points), sum(1 for point in points if point.out)
    count = ngettext("%(count)s resultado numérico", "%(count)s resultados numéricos", total) % {"count": total}
    when = (
        gettext("em %(date)s") % {"date": first}
        if first == last
        else gettext("de %(first)s a %(last)s") % {"first": first, "last": last}
    )
    outside = ngettext("%(count)s fora da faixa de referência", "%(count)s fora da faixa de referência", out) % {
        "count": out
    }
    legend = gettext("A faixa de referência aparece sombreada; um ponto quadrado está fora dela.")
    return f"{count} {when}; {outside}. {legend}"


@never_cache
@clinic_page()
def lab_marker_chart(request: HttpRequest, organization_id: UUID, chart_id: UUID, marker_id: UUID) -> HttpResponse:
    """The evolution of one marker in the chart (#189): an SVG drawn on the server and a table with the same values.

    Only the confirmed sets in use (a corrected set gives way to its correction); a qualitative
    result is in the table, not in the chart. The read goes to the chart's trail.
    """
    from django.utils import formats

    from .charts import ChartPoint, line_chart
    from .labs import parse_decimal
    from .templatetags.med_records_labels import records_label

    evolution = _evolution(request, chart_id, marker_id)
    chart = _service().chart(actor=request.user, chart_id=chart_id)
    rows, points = [], []
    for point in evolution.points:
        out = point.flag in OUT_OF_RANGE
        date_label = formats.date_format(point.collected_on, "SHORT_DATE_FORMAT")
        value_label = f"{_decimal_shown(point.value)} {point.unit}".strip() if point.value else ""
        flag_label = records_label(point.flag, "lab_flag")
        rows.append({"point": point, "value": value_label, "range": _photo_text(point), "flag_label": flag_label})
        value = parse_decimal(point.value)
        if value is not None:
            points.append(
                ChartPoint(
                    at=point.collected_on,
                    value=value,
                    date_label=date_label,
                    value_label=f"{value_label} ({flag_label})" if out else value_label,
                    low=parse_decimal(point.range_low),
                    high=parse_decimal(point.range_high),
                    out=out,
                )
            )
    context = _context(
        organization_id,
        evolution=evolution,
        chart=chart,
        patient=_patient(request, chart.patient_id),
        rows=rows[::-1],  # The table reads from the newest collection (#464); the chart, from the oldest.
        line=line_chart(points) if points else None,
        chart_title=gettext("Evolução de %(marker)s") % {"marker": evolution.marker_name},
        chart_description=_chart_description(points),
    )
    return render(request, "med_records/lab_marker_chart.html", context)


@require_POST
@clinic_page()
def chart_open(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    archive_id = request.POST.get("archive") or ""
    try:
        with transaction.atomic():
            chart = _service().open_chart(
                actor=request.user, patient_id=patient_id, archive_id=_uuid(archive_id) if archive_id else None
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput:
        messages.error(request, gettext("Escolha o arquivo clínico."))
        return redirect("med_records:patient_section", organization_id, patient_id)
    response = redirect("med_records:patient_section", organization_id, patient_id)
    response["Location"] += f"?archive={chart.archive_id}"
    return response


def _writable_chart_context(
    request: HttpRequest, organization_id: UUID, chart_id: UUID, **values: Any
) -> dict[str, Any]:
    """What a page that starts something in a chart shows (#240): the chart, the patient's code and the way back.

    Only who writes in the chart opens it; anyone else gets 404, as the action itself answers.
    """
    from django.urls import reverse

    try:
        chart = _service().chart(actor=request.user, chart_id=chart_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if not chart.writable:
        raise Http404
    back_url = reverse("med_records:patient_section", args=(organization_id, chart.patient_id))
    return _context(
        organization_id,
        chart=chart,
        patient=_patient(request, chart.patient_id),
        back_url=f"{back_url}?archive={chart.archive_id}",
        idempotency_key=request.POST.get("idempotency_key") or uuid.uuid4().hex,
        **values,
    )


def _to_chart(organization_id: UUID, chart: Any) -> HttpResponse:
    response = redirect("med_records:patient_section", organization_id, chart.patient_id)
    response["Location"] += f"?archive={chart.archive_id}"
    return response


@never_cache
@clinic_page()
def chart_attach(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Attach an exam or an outside document to the chart (#240): its own page; refused, the error on the file."""
    context = _writable_chart_context(request, organization_id, chart_id)
    chart = context["chart"]
    form = record_forms.AttachForm(_posted(request), request.FILES if request.method == "POST" else None, auto_id="%s")
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            upload = form.cleaned_data["file"]
            try:
                with transaction.atomic():
                    _service().attach_to_chart(
                        actor=request.user,
                        chart_id=chart_id,
                        filename=_stored_name("exame", upload),
                        stream=upload,
                        content_type=upload.content_type,
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            else:
                messages.success(request, gettext("Anexo incluído."))
                return _to_chart(organization_id, chart)
    return render(request, "med_records/chart_attach.html", {**context, "form": form}, status=status)


@never_cache
@clinic_page()
def attachment_download(request: HttpRequest, organization_id: UUID, attachment_id: UUID) -> HttpResponse:
    """Redirect to the core's authorized download of an attachment of a chart or encounter (trail recorded)."""
    target = {}
    if request.GET.get("chart"):
        target["chart_id"] = _uuid(request.GET["chart"])
    elif request.GET.get("encounter"):
        target["encounter_id"] = _uuid(request.GET["encounter"])
    else:
        raise Http404
    try:
        url = _service().attachment_url(actor=request.user, attachment_id=attachment_id, **target)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    return redirect(url)


# The keys of the services that start a draft whose field has another name on its page (#240).
NEW_DRAFT_ALIASES = {"template_id": "template"}


@never_cache
@clinic_page()
def encounter_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Start an encounter in the chart (#240): its own page with the kind and the template, then the editor."""
    context = _writable_chart_context(request, organization_id, chart_id)
    chart = context["chart"]
    form = record_forms.NewEncounterForm(
        _posted(request),
        prefix="encounter",
        templates=_service().templates(actor=request.user, archive_id=chart.archive_id, kind="encounter"),
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            template = form.cleaned_data["template"]
            try:
                with transaction.atomic():
                    info = _service().start_encounter(
                        actor=request.user,
                        chart_id=chart_id,
                        kind=form.cleaned_data["kind"],
                        template_id=_uuid(template) if template else None,
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error, NEW_DRAFT_ALIASES)
            else:
                return redirect("med_records:encounter_edit", organization_id, info.header.sysid)
    return render(request, "med_records/encounter_new.html", {**context, "form": form}, status=status)


@require_POST
@clinic_page()
def attend(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """From an appointment: open (or resume) the actor's draft encounter of that appointment.

    POST only, with CSRF (#131): it creates the chart and the draft and starts the appointment, so a
    GET (a prefetch, a crawler, a link) answers 405 and creates nothing.
    """
    from applications.med_scheduling.service_api import SchedulingService

    try:
        appointment = SchedulingService().appointment(actor=request.user, appointment_id=appointment_id).appointment
        with transaction.atomic():
            chart = _service().open_chart(actor=request.user, patient_id=appointment.patient_id)
            info = _service().start_encounter(
                actor=request.user,
                chart_id=chart.sysid,
                appointment_id=appointment.sysid,
                idempotency_key=f"attend-{appointment.sysid}",
            )
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    if info.header.signed:
        return redirect("med_records:encounter", organization_id, info.header.sysid)
    return redirect("med_records:encounter_edit", organization_id, info.header.sysid)


@never_cache
@require_GET
@clinic_page()
def appointment_draft(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """The actor's own draft of an appointment (#199), the link of the warning before concluding it.

    Only the author's draft: who has none (the reception, another professional) gets 404.
    """
    try:
        drafts = _service().appointment_drafts(actor=request.user, appointment_id=appointment_id)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    if drafts.own_id is None:
        raise Http404
    return redirect("med_records:encounter_edit", organization_id, drafts.own_id)


# ------------------------------------------------------------------------------------ encounters


def _encounter_context(
    request: HttpRequest, organization_id: UUID, encounter_id: UUID, *, strip: bool = False
) -> dict[str, Any]:
    try:
        info = _service().encounter(actor=request.user, encounter_id=encounter_id)
        attachments = _service().attachments(actor=request.user, encounter_id=encounter_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return _context(
        organization_id,
        info=info,
        header=info.header,
        sections=_sections(info),
        attachments=attachments,
        patient=_patient(request, info.header.patient_id),
        strip_allergies=_strip_allergies(request, info.header.chart_id) if strip else None,
    )


@never_cache
@clinic_page()
def encounter_view(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    return _encounter_page(request, organization_id, encounter_id)


def _encounter_page(
    request: HttpRequest, organization_id: UUID, encounter_id: UUID, addendum_form: Any = None, status: int = 200
) -> HttpResponse:
    """The signed encounter; a refused addendum comes back with what was typed (#158)."""
    context = _encounter_context(request, organization_id, encounter_id, strip=True)
    header = context["header"]
    context.update(
        outputs=_encounter_outputs(request, organization_id, header),
        next_step=_next_step(request, organization_id, header),
        addendum_form=addendum_form or record_forms.AddendumForm(),
        idempotency_key=uuid.uuid4().hex,
        # A draft has no panel (#176) and no PDF (#402).
        panels=_panels(request, organization_id, ENCOUNTER_PANELS, encounter_id=header.sysid) if header.signed else [],
        pdfs=_service().encounter_pdfs(actor=request.user, encounter_id=header.sysid) if header.signed else (),
        pdf_key=uuid.uuid4().hex,
    )
    return render(request, "med_records/encounter.html", context, status=status)


def _encounter_outputs(request: HttpRequest, organization_id: UUID, header: Any) -> list[dict[str, Any]]:
    """ "Para o paciente" (#464): the documents and the lab orders written in this encounter, with their next step.

    A draft of another professional is not listed: only its author resumes it.
    """
    from django.urls import reverse

    def url(name: str, sysid: UUID) -> str:
        return reverse(f"med_records:{name}", args=(organization_id, sysid))

    service, actor = _service(), request.user
    orders = [item for item in service.lab_orders(actor=actor, chart_id=header.chart_id)]
    # The document an issued lab order makes is the order itself, already listed.
    of_orders = {item.document_id for item in orders if item.document_id}
    rows = []
    for item in service.documents(actor=actor, chart_id=header.chart_id):
        own = item.issued or item.author_id == actor.pk
        if item.encounter_id != header.sysid or item.sysid in of_orders or not own:
            continue
        rows.append(
            {
                "title": item.title or record_kind_label(item.kind),
                "code": item.code,
                "draft": not item.issued,
                "url": url("document", item.sysid)
                if item.issued
                else _document_draft_url(request, organization_id, item.kind, item.sysid),
                "print_url": url("document_print", item.sysid) if item.issued else "",
            }
        )
    for item in orders:
        issued = item.status == "issued"
        if item.encounter_id != header.sysid or item.status == "discarded":
            continue
        if not issued and item.author_id != actor.pk:
            continue
        rows.append(
            {
                "title": gettext("Pedido de exames"),
                "code": item.code,
                "draft": not issued,
                "url": url("lab_order" if issued else "lab_order_edit", item.sysid),
                "print_url": url("lab_order_print", item.sysid) if issued else "",
            }
        )
    return rows


def _next_step(request: HttpRequest, organization_id: UUID, header: Any) -> dict[str, Any]:
    """After signing (#464): the next patient of the same schedule today, or the way back to the agenda.

    Only for the author of an encounter of an appointment of today; empty for anyone else, who came to read.
    The label has the first name and the time, in the body of the page only.
    """
    from django.urls import reverse

    from applications.med_patients.service_api import clinic_local, clinic_today
    from applications.med_scheduling.service_api import SchedulingService

    actor = request.user
    if not header.signed or header.appointment_id is None or header.author_id != actor.pk or header.amends_id:
        return {}
    today = clinic_today(actor=actor)
    if clinic_local(header.occurred_at, actor=actor).date() != today:
        return {}
    agenda = {
        "label": gettext("Voltar à agenda"),
        "url": reverse("med_scheduling:home", args=(organization_id,)),
        "icon": "arrow-left",
    }
    scheduling = SchedulingService()
    try:
        found = scheduling.appointments_by_id(actor=actor, appointment_ids=(header.appointment_id,))
        days = scheduling.day(actor=actor, date=today, schedule_ids=(found[0].schedule_id,)) if found else ()
    except (NotFound, Forbidden, InvalidInput):
        return {}
    row = _next_appointment(days, header.appointment_id)
    if row is None:
        return agenda
    try:
        patients = PatientService().summaries(actor=actor, patient_ids=(row.patient_id,))
    except (NotFound, Forbidden, InvalidInput):
        patients = ()
    if not patients:
        return agenda
    values = {
        "name": (patients[0].display_name.split() or [patients[0].code])[0],
        "time": f"{clinic_local(row.starts_at, actor=actor):%H:%M}",
    }
    # In a walk-in session there is no time of its own: the bounds of the period would mislead.
    label = (
        gettext("Próximo paciente: %(name)s")
        if row.mode == "walk_in"
        else gettext("Próximo paciente: %(name)s, %(time)s")
    )
    return {
        "label": label % values,
        "url": reverse("med_scheduling:appointment", args=(organization_id, row.sysid)),
        "icon": "arrow-right",
    }


def _next_appointment(days: Any, done_id: UUID) -> Any | None:
    """Who comes next in the day: who waits, in the order of the call, or else the next one booked."""
    rows = {row.sysid: row for day in days for row in day.appointments if row.sysid != done_id}
    called = [
        entry.appointment
        for day in days
        for session in day.sessions
        for entry in session.waiting
        if entry.appointment.sysid != done_id
    ]
    arrived = [row for row in rows.values() if row.status == "arrived" and row.mode != "walk_in"]
    if arrived:
        called.append(min(arrived, key=lambda row: (row.arrived_at or row.starts_at, row.code)))
    if called:
        return called[0]
    booked = [row for row in rows.values() if row.status in ("scheduled", "confirmed") and row.mode != "walk_in"]
    return min(booked, key=lambda row: (row.starts_at, row.code)) if booked else None


@never_cache
@require_GET
@clinic_page()
def encounter_previous(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    """ "Última consulta" beside the draft (#464), a deferred region: the visit before, or what an addendum corrects.

    Only for who writes the draft. The read of that encounter goes to the trail, as opening it does.
    """
    from django.urls import reverse

    from skeleton.web.fragments import render_fragment

    context = _encounter_context(request, organization_id, encounter_id)
    header = context["header"]
    if not context["info"].writable:
        raise Http404
    try:
        shown = (
            _service().encounter(actor=request.user, encounter_id=header.amends_id)
            if header.amends_id
            else _service().previous_encounter(actor=request.user, encounter_id=encounter_id)
        )
    except (NotFound, Forbidden):
        raise Http404 from None
    return render_fragment(
        request,
        "med_records/_previous_encounter.html",
        {
            "organization_id": organization_id,
            "previous": shown,
            "sections": [row for row in _sections(shown) if not row["empty"]] if shown is not None else [],
            "addendum": bool(header.amends_id),
        },
        title=gettext("Registro assinado") if header.amends_id else gettext("Última consulta"),
        back_url=reverse("med_records:encounter_edit", args=(organization_id, encounter_id)),
    )


@never_cache
@clinic_page()
def encounter_print(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    from applications.med_scheduling.service_api import SchedulingService

    context = _encounter_context(request, organization_id, encounter_id)
    try:
        context["practice"] = SchedulingService().practice(actor=request.user)
    except (NotFound, Forbidden):
        context["practice"] = None
    return render(request, "med_records/encounter_print.html", context)


def _pdf_queued(request: HttpRequest, issue: Any, message: str) -> None:
    """Queue a PDF (#402) and say so; a draft gets the service's sentence, an unreadable record a 404."""
    try:
        with transaction.atomic():
            issue()
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, str(error.detail))
    else:
        messages.success(request, message)


@clinic_page()
@require_POST
def encounter_pdf(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    """Queue the PDF of a signed encounter (#402); the page lists it and its download when it is ready."""
    _pdf_queued(
        request,
        lambda: _service().issue_encounter_pdf(
            actor=request.user, encounter_id=encounter_id, idempotency_key=_key(request)
        ),
        gettext("O PDF do atendimento está sendo gerado; atualize a página em instantes."),
    )
    return redirect("med_records:encounter", organization_id, encounter_id)


@require_GET
@clinic_page()
def encounter_pdf_download(
    request: HttpRequest, organization_id: UUID, encounter_id: UUID, pdf_id: UUID
) -> HttpResponse:
    try:
        url = _service().encounter_pdf_url(actor=request.user, encounter_id=encounter_id, pdf_id=pdf_id)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    return redirect(url)


ICD_LIST = "icd10_list"


def _icd_choice(request: HttpRequest, organization_id: UUID) -> IcdChoice:
    """The ICD-10 of the editor's diagnoses (#378): the search route, the actor and whether the catalog is loaded."""
    from django.urls import reverse

    return IcdChoice(
        source=reverse("med_records:live_icd10", args=[organization_id]),
        actor=request.user,
        loaded=_service().icd10_loaded(actor=request.user),
    )


def _card_prefix(index: int) -> str:
    return f"s{index}"


def _stored_cards(info: Any) -> list[dict[str, Any]]:
    """The cards of the stored sections, in order, with the values they were saved with."""
    cards = []
    for section in info.sections:
        kind = SECTION_TYPES.get(section.section_type)
        if kind is None:
            continue
        data = json.loads(section.data_json)
        cards.append(
            {
                "section": section,
                "kind": kind,
                "position": section.position,
                "initial": record_forms.section_initial(kind, data, section.text),
                # What the service computed on the last save (#200: the BMI), under the card's fields.
                "derived": derived_rows(section.section_type, data),
            }
        )
    return cards


def _posted_cards(request: HttpRequest, info: Any, types: dict, icd: IcdChoice) -> list[dict[str, Any]]:
    """The cards the editor sent: a stored section by its id, or a new one by type and position."""
    stored = {str(card["section"].sysid): card for card in _stored_cards(info)}
    try:
        count = min(int(request.POST.get("cards", "0")), 60)
    except ValueError:
        count = 0
    cards = []
    for index in range(count):
        prefix = _card_prefix(index)
        section_id = request.POST.get(f"{prefix}-section", "")
        if section_id:
            card = stored.get(section_id)
            if card is None:
                continue  # Removed meanwhile: the revision check of the next write reports it.
            card = dict(card)
        else:
            kind = types.get(request.POST.get(f"{prefix}-type", ""))
            if kind is None:
                raise Http404
            try:
                position = int(request.POST.get(f"{prefix}-position", "0"))
            except ValueError:
                position = 0
            card = {"section": None, "kind": kind, "position": position, "initial": {}}
        card["form"] = record_forms.section_form(
            card["kind"], request.POST, prefix=prefix, initial=card["initial"], icd=icd
        )
        cards.append(card)
    return cards


LAB_ACTIONS = ("lab_panel", "lab_remove")


def _encounter_lab(request: HttpRequest, header: Any) -> dict[str, Any]:
    """The lab order of an encounter, in its editor (#352): the author's draft and the orders already issued.

    The draft is the newest one of the author tied to this encounter; an addendum has none.
    """
    if header.kind == "addendum":
        return {}
    try:
        orders = _service().lab_orders(actor=request.user, chart_id=header.chart_id)
    except (NotFound, Forbidden):
        return {}
    own = [order for order in orders if order.encounter_id == header.sysid]
    draft = next((order for order in own if order.status == "draft" and order.author_id == request.user.pk), None)
    info = _service().lab_order(actor=request.user, order_id=draft.sysid) if draft is not None else None
    return {"order": info, "issued": [order for order in own if order.status == "issued"]}


def _save_lab(request: HttpRequest, header: Any, form: Any, action: str, lab: dict[str, Any]) -> None:
    """Save the encounter's lab order after the cards (#352): the indication, the exams ticked, then the button.

    The draft is created by the first exam, panel or indication; until then nothing is written. The order's
    revision comes with the page (``lab-revision``), so a change made elsewhere meanwhile is told, not lost.
    Errors carry the form, so the editor tells them on its fields.
    """
    kind, _sep, target = action.partition(":")
    picks = tuple(form.cleaned_data.get("exams") or ())
    indication = form.cleaned_data.get("clinical_indication") or ""
    order = lab.get("order")
    service = _service()
    try:
        if order is None:
            if not (picks or indication.strip() or kind == "lab_panel"):
                return
            order = service.draft_lab_order(
                actor=request.user,
                chart_id=header.chart_id,
                encounter_id=header.sysid,
                clinical_indication=indication,
                idempotency_key=f"{_key(request)}-lab",
            )
        else:
            posted = request.POST.get("lab-order") == str(order.header.sysid)
            revision = _revision(request, "lab-revision") if posted else order.header.revision
            if indication != order.clinical_indication or posted:
                order = service.update_lab_order(
                    actor=request.user,
                    order_id=order.header.sysid,
                    clinical_indication=indication,
                    expected_revision=revision,
                )
        if kind == "lab_panel" and target:
            order = service.add_lab_order_items(
                actor=request.user,
                order_id=order.header.sysid,
                panel_code=target,
                expected_revision=order.header.revision,
            )
        if picks:
            markers, exams = _split_refs(picks)
            order = service.add_lab_order_items(
                actor=request.user,
                order_id=order.header.sysid,
                marker_refs=markers,
                exam_codes=exams,
                expected_revision=order.header.revision,
            )
        if kind == "lab_remove":
            service.remove_lab_order_item(
                actor=request.user,
                order_id=order.header.sysid,
                item_id=_uuid(target),
                expected_revision=order.header.revision,
            )
    except (InvalidInput, Conflict, Forbidden) as error:
        error.form = form  # type: ignore[attr-defined]
        error.aliases = {"marker_refs": "exams", "panel_code": "exams", "exam_codes": "exams"}  # type: ignore[attr-defined]
        raise


def _lab_page(
    request: HttpRequest, organization_id: UUID, header: Any, lab: dict[str, Any], form: Any
) -> dict[str, Any]:
    """What the editor draws of the lab order: its items under their panels, the region of the panels and the exam field."""
    from django.urls import reverse

    from skeleton.web.fragments import deferred_region_html

    order = lab.get("order")
    return {
        "lab": lab,
        "lab_form": form,
        "lab_groups": _item_groups(order.items) if order is not None else [],
        "lab_panels_region": deferred_region_html(
            reverse("med_records:encounter_lab_panels", args=(organization_id, header.sysid)),
            request=request,
            label=gettext("Carregando os painéis…"),
            title=gettext("Painéis de exames"),
        )
        if lab
        else "",
    }


@never_cache
@require_http_methods(["GET", "POST"])
@clinic_page()
def encounter_lab_panels(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    """ "Painéis" of the lab order in the editor, a deferred region (#464): the closed list reads every marker.

    In the page, each button belongs to the draft's form, so the text is saved before the panel enters the
    order. Opened by itself (no script), the page has a form of its own, whose POST adds the panel to the
    order and goes back to the draft (#482).
    """
    from django.urls import reverse

    from skeleton.web.fragments import is_fragment_request, render_fragment

    try:
        info = _service().encounter(actor=request.user, encounter_id=encounter_id)
        if not info.writable or info.header.kind == "addendum":
            raise Http404
        if request.method == "POST":
            _add_lab_panel(request, info.header, request.POST.get("panel", ""))
            return redirect("med_records:encounter_edit", organization_id, encounter_id)
        panels = _lab_options(request, info.header.chart_id, set(), "")["panels"]
    except (NotFound, Forbidden):
        raise Http404 from None
    return render_fragment(
        request,
        "med_records/_lab_panels.html",
        {"lab_panels": panels, "in_editor": is_fragment_request(request), "idempotency_key": uuid.uuid4().hex},
        title=gettext("Painéis de exames"),
        back_url=reverse("med_records:encounter_edit", args=(organization_id, encounter_id)),
    )


def _add_lab_panel(request: HttpRequest, header: Any, code: str) -> None:
    """Add a panel to the encounter's lab order from the page of the panels (#482), started if there is none."""
    order = _encounter_lab(request, header).get("order")
    try:
        with transaction.atomic():
            if order is None:
                order = _service().draft_lab_order(
                    actor=request.user,
                    chart_id=header.chart_id,
                    encounter_id=header.sysid,
                    idempotency_key=f"{_key(request)}-lab",
                )
            _service().add_lab_order_items(
                actor=request.user,
                order_id=order.header.sysid,
                panel_code=code,
                expected_revision=order.header.revision,
            )
    except Forbidden as error:
        if error.code != "lab_scope":
            raise
        messages.error(request, lab_scope_text())
    except InvalidInput:
        messages.error(request, gettext("Este painel não está mais disponível."))
    except Conflict as error:
        messages.error(request, lab_order_conflict_text(error))
    else:
        messages.success(request, gettext("Painel acrescentado ao pedido de exames."))


def _exams_field(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> ExamsField:
    """The exams to add to the order (#378): searched on the chart's route, checked again when sent."""
    from django.urls import reverse

    return ExamsField(
        label=gettext("Exames"),
        help_text=gettext("Busque pelo nome, pelo código ou pelo LOINC; os escolhidos entram no pedido ao salvar."),
        source=reverse("med_records:live_exams", args=[organization_id, chart_id]),
        resolve_items=lambda refs: _lab_refs(request, chart_id, refs),
    )


@clinic_page()
def live_exams(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The exams found as the person types (#378): only those inside the scope of the clinic's rules.

    The core's ``live_search_response``: only ``POST`` with the CSRF token, the term never in a URL nor in a
    log. Needs the reading of the chart; the exams already in the order are left out by ``resolve``.
    """
    try:
        _service().chart(actor=request.user, chart_id=chart_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return live_search_response(
        request, live_exams_search(lambda term: _lab_options(request, chart_id, set(), term)["found"]), limit=LIVE_LIMIT
    )


@clinic_page()
def live_icd10(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The ICD-10 codes found as the person types (#378); the catalog is public, as ``search_icd10`` says."""
    return live_search_response(request, lambda term: search_icd_options(request.user, term), limit=LIVE_LIMIT)


@clinic_page()
def live_loinc(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The LOINC terms found as the person types the code of a marker (#377); the table is public and global."""
    return live_search_response(request, lambda term: search_loinc_options(request.user, term), limit=LIVE_LIMIT)


def _save_cards(request: HttpRequest, encounter_id: UUID, cards: list[dict[str, Any]], revision: int) -> int:
    """Save every card that changed, in order; return the revision after the last save."""
    for card in cards:
        form = card["form"]
        if card["section"] is not None and not form.has_changed():
            continue
        data = record_forms.section_data(card["kind"], form.cleaned_data)
        text = form.cleaned_data.get("text", "") or ""
        if card["section"] is None and not data and not text.strip():
            card["pending"] = True  # A new card left empty is not a section: the page keeps it open.
            continue
        try:
            info = _service().save_section(
                actor=request.user,
                encounter_id=encounter_id,
                section_type=card["kind"].code,
                data=data,
                text=text,
                position=card["position"],
                expected_revision=revision,
            )
        except InvalidInput as error:
            error.form = form  # The editor tells it on the field of this card (#157).
            raise
        revision = info.header.revision
    return revision


def _encounter_action(
    request: HttpRequest, organization_id: UUID, encounter_id: UUID, action: str, revision: int
) -> HttpResponse | None:
    """Run the action of the button after the sections were saved; ``None`` renders the editor again."""
    kind, _sep, target = action.partition(":")
    if kind == "remove":
        return redirect("med_records:section_remove", organization_id, encounter_id, _uuid(target))
    elif kind == "consumption_add":
        provider, _sep, ref = request.POST.get("item", "").partition("|")
        _service().add_consumption(
            actor=request.user,
            encounter_id=encounter_id,
            item=ConsumptionInput(
                provider=provider,
                item_ref=ref,
                quantity=(request.POST.get("quantity") or "").strip()[:20],
                lot=(request.POST.get("lot") or "")[:41],
            ),
            expected_revision=revision,
        )
        messages.success(request, gettext("Item consumido incluído."))
    elif kind == "consumption_remove":
        # What was typed is saved; the removal asks first, as a section's does (#160).
        return redirect("med_records:consumption_remove", organization_id, encounter_id, _uuid(target))
    elif kind == "template":
        current = _service().encounter(actor=request.user, encounter_id=encounter_id)
        _service().create_template(
            actor=request.user,
            name=(request.POST.get("template_name") or "").strip()[:120] or gettext("Modelo"),
            kind="encounter",
            sections=tuple(
                TemplateSectionInput(section.section_type, section.text, tuple(json.loads(section.data_json).items()))
                for section in current.sections
            ),
            personal=request.POST.get("personal") == "on",
            idempotency_key=_key(request),
        )
        messages.success(request, gettext("Modelo salvo."))
    elif kind == "add":
        response = redirect("med_records:encounter_edit", organization_id, encounter_id)
        new = request.POST.get("add_type", "")
        if new:
            response["Location"] += f"?add={new}"
        return response
    elif kind == "sign":
        return redirect("med_records:encounter_sign", organization_id, encounter_id)
    elif kind == "save":
        messages.success(request, gettext("Rascunho salvo."))
    elif kind == "document":
        # #464: what was typed is saved; the document of this encounter opens in its own editor.
        if target not in {item.code for item in common_document_kinds(request.user)}:
            raise Http404
        header = _service().encounter(actor=request.user, encounter_id=encounter_id).header
        info = _service().draft_document(
            actor=request.user,
            chart_id=header.chart_id,
            kind=target,
            encounter_id=encounter_id,
            idempotency_key=f"{_key(request)}-document",
        )
        return redirect("med_records:document_edit", organization_id, info.header.sysid)
    elif kind in LAB_ACTIONS:
        return None
    else:
        raise Http404
    return redirect("med_records:encounter_edit", organization_id, encounter_id)


def _editor_page(
    request: HttpRequest,
    organization_id: UUID,
    encounter_id: UUID,
    context: dict[str, Any],
    types: dict,
    *,
    cards: list[dict[str, Any]] | None = None,
    pending: tuple[dict[str, Any], ...] = (),
    icd: IcdChoice | None = None,
    lab: dict[str, Any] | None = None,
    lab_form: Any = None,
    side: dict[str, Any] | None = None,
    general: tuple[str, ...] = (),
    status: int = 200,
) -> HttpResponse:
    from django.urls import reverse

    from skeleton.web.fragments import deferred_region_html

    info = context["info"]
    if cards is None:
        cards = _stored_cards(info)
        cards += [{**card, "initial": {}} for card in pending]
        used: dict[str, int] = {}
        for section in info.sections:
            used[section.section_type] = max(used.get(section.section_type, -1), section.position)
        new = request.GET.get("add", "")
        if new in types:
            cards.append({"section": None, "kind": types[new], "position": used.get(new, -1) + 1, "initial": {}})
        icd = icd or _icd_choice(request, organization_id)
        for index, card in enumerate(cards):
            card["form"] = record_forms.section_form(
                card["kind"], prefix=_card_prefix(index), initial=card["initial"], icd=icd
            )
    for index, card in enumerate(cards):
        card["prefix"] = _card_prefix(index)
        # Marks only where a field is required: the basic sections have none (#157).
        card["all_optional"] = not any(field.required for field in card["kind"].fields)
    try:
        consumables = _service().consumable_items(actor=request.user, encounter_id=encounter_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    side = side or _side_forms(None)
    side["consumption"].offer(consumables)
    # #464: the agenda is read by the deferred region; here only for the form a refusal gives back.
    refused = side.get("return")
    returns = _return_section(request, info.header, refused) if refused is not None else {}
    groups = [(card["kind"].label, card["form"]) for card in cards]
    groups += [
        (gettext("Itens consumidos"), side["consumption"]),
        (gettext("Modelo"), side["template"]),
        (gettext("Anexos"), side["attach"]),
    ]
    if returns.get("form") is not None:
        groups.append((gettext("Retorno"), returns["form"]))
    # #352: the lab order of the encounter is part of the editor; its draft is read again after a save.
    if lab is None:
        lab = _encounter_lab(request, info.header)
    if lab and lab_form is None:
        order = lab.get("order")
        indication = order.clinical_indication if order is not None else ""
        lab_form = record_forms.EncounterLabForm(
            prefix="lab",
            initial={"clinical_indication": indication},
            exams=_exams_field(request, organization_id, info.header.chart_id),
        )
    groups.append((gettext("Pedido de exames"), lab_form))
    context.update(**_lab_page(request, organization_id, info.header, lab, lab_form))
    context.update(
        editor_errors=record_forms.EditorErrors(groups, general),
        consumption_form=side["consumption"],
        template_form=side["template"],
        attach_form=side["attach"],
        cards=cards,
        types=list(types.values()),
        idempotency_key=uuid.uuid4().hex,
        consumables=consumables,
        return_section=returns,
        return_region=deferred_region_html(
            reverse("med_records:encounter_return_section", args=(organization_id, encounter_id)),
            request=request,
            label=gettext("Carregando o retorno…"),
            title=gettext("Retorno"),
        )
        if refused is None and _asks_return(info.header)
        else "",
        outputs=_encounter_outputs(request, organization_id, info.header),
        document_kinds=_editor_documents(request, info.header),
        saved_today=info.header.updated_at is not None and _waiting_days(request, info.header.updated_at) == 0,
        previous_region=deferred_region_html(
            reverse("med_records:encounter_previous", args=(organization_id, encounter_id)),
            request=request,
            label=gettext("Carregando a última consulta…"),
            title=gettext("Última consulta"),
        ),
    )
    return render(request, "med_records/encounter_edit.html", context, status=status)


# The document the editor offers by its own button; the others are in "Outro documento" (#464).
CERTIFICATE = "med_records.certificate"
# An exam is asked in the lab order of the editor, never in a text of its own beside it.
NOT_OFFERED = ("med_records.exam_request",)


def _editor_documents(request: HttpRequest, header: Any) -> dict[str, Any]:
    """The kinds of document the draft offers: the certificate by itself and the others in a list."""
    if header.kind == "addendum":
        return {}
    kinds = [kind for kind in common_document_kinds(request.user) if kind.code not in NOT_OFFERED]
    return {
        "main": next((kind for kind in kinds if kind.code == CERTIFICATE), None),
        "others": [kind for kind in kinds if kind.code != CERTIFICATE],
    }


def _asks_return(header: Any) -> bool:
    return header.kind != "addendum" and header.appointment_id is not None


def _return_section(request: HttpRequest, header: Any, form: Any = None) -> dict[str, Any]:
    """ "Pedir retorno" in the editor (#203): only for an encounter of an appointment the actor books in.

    The return already asked for shows instead of the form. What goes to the agenda is the number of
    days, the kind and a short note, through its service; nothing of the record.
    """
    from applications.med_scheduling.service_api import SchedulingService

    if not _asks_return(header):
        return {}
    scheduling = SchedulingService()
    try:
        detail = scheduling.appointment(actor=request.user, appointment_id=header.appointment_id)
        if not detail.writable:
            return {}
        asked = scheduling.return_requests(actor=request.user, origin_id=header.appointment_id, page_size=1).items
        types = scheduling.appointment_types(actor=request.user)
    except (NotFound, Forbidden):
        return {}
    if asked:
        return {"asked": asked[0]}
    return {"form": form or record_forms.ReturnForm(types=types, prefix="return")}


def _asked_return(request: HttpRequest, header: Any) -> Any:
    """The return already asked for from this encounter (#203), of an agenda the actor books in, or ``None``."""
    from applications.med_scheduling.service_api import SchedulingService

    if not _asks_return(header):
        return None
    try:
        asked = SchedulingService().return_requests(actor=request.user, origin_id=header.appointment_id, page_size=1)
    except (NotFound, Forbidden):
        return None
    return next(iter(asked.items), None)


def _side_forms(request: HttpRequest | None) -> dict[str, Any]:
    """The forms beside the cards: the item used and the template's name (#157), and the file.

    The first two are bound to the POST, so what was typed comes back after an error. The file has a
    ``<form>`` of its own, outside the editor's (#194): its required field stopped every button.
    """
    data = request.POST if request is not None else None
    return {
        "consumption": record_forms.ConsumptionForm(data, auto_id="%s"),
        "template": record_forms.TemplateNameForm(data, auto_id="%s"),
        "attach": record_forms.AttachForm(auto_id="%s"),
    }


# Where a refusal of a side action goes: the form, and the field of each key of the service (#157).
SIDE_ERRORS = {
    "consumption_add": ("consumption", {"item_ref": "item", "provider": "item"}),
    "template": ("template", {"name": "template_name"}),
}


@never_cache
@clinic_page()
def encounter_edit(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    """The draft editor: one form for every section; each button saves what was typed, then acts."""
    context = _encounter_context(request, organization_id, encounter_id, strip=True)
    info = context["info"]
    if not info.writable:
        return redirect("med_records:encounter", organization_id, encounter_id)
    types = {item.code: item for item in active_section_types(request.user)}
    if request.method != "POST":
        return _editor_page(request, organization_id, encounter_id, context, types)
    action = request.POST.get("action", "save")
    icd = _icd_choice(request, organization_id)
    cards = _posted_cards(request, info, types, icd)
    side = _side_forms(request)
    lab = _encounter_lab(request, info.header)
    lab_form = (
        record_forms.EncounterLabForm(
            request.POST,
            prefix="lab",
            exams=_exams_field(request, organization_id, info.header.chart_id),
        )
        if lab
        else None
    )
    if lab_form is None and action.partition(":")[0] in LAB_ACTIONS:
        raise Http404
    page = {"cards": cards, "icd": icd, "side": side, "lab": lab, "lab_form": lab_form}
    cards_valid = all([card["form"].is_valid() for card in cards] + [lab_form is None or lab_form.is_valid()])
    if not cards_valid:
        general = (gettext("Nada foi salvo. Corrija os campos abaixo."),)
        return _editor_page(request, organization_id, encounter_id, context, types, **page, general=general, status=400)
    try:
        with transaction.atomic():
            revision = _save_cards(request, encounter_id, cards, _revision(request))
            if lab_form is not None:
                _save_lab(request, info.header, lab_form, action, lab)
            response = _encounter_action(request, organization_id, encounter_id, action, revision)
    except NotFound:
        raise Http404 from None
    except Forbidden as error:
        if getattr(error, "form", None) is None or error.code != "lab_scope":
            raise Http404 from None
        general = (lab_scope_text(),)
    except InvalidInput as error:
        # On the field it is about: the card that was saving, the lab order, or the form of the side action (#157).
        target, aliases = getattr(error, "form", None), getattr(error, "aliases", {})
        if target is None and action.partition(":")[0] in SIDE_ERRORS:
            name, aliases = SIDE_ERRORS[action.partition(":")[0]]
            target = side[name]
        if target is not None:
            target.is_valid()
            record_forms.apply_service_errors(target, error, aliases)
            general = (gettext("Nada foi salvo. Corrija os campos abaixo."),)
        else:
            general = (_errors(error),)
    except Conflict as error:
        general = (lab_order_conflict_text(error) if getattr(error, "form", None) else conflict_text(error),)
    else:
        if response is not None:
            return response
        context = _encounter_context(request, organization_id, encounter_id, strip=True)
        pending = tuple(card for card in cards if card.get("pending"))
        return _editor_page(
            request,
            organization_id,
            encounter_id,
            context,
            types,
            pending=pending,
            icd=icd,
        )
    # One transaction: nothing was saved. The page keeps what was typed, with the reason.
    return _editor_page(request, organization_id, encounter_id, context, types, **page, general=general, status=400)


@require_POST
@clinic_page()
def encounter_attach(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    """A file for the draft, from its own form (#194): the editor comes back with what was saved."""
    context = _encounter_context(request, organization_id, encounter_id, strip=True)
    if not context["info"].writable:
        raise Http404  # Only the author of the draft attaches to it, as only the author edits it.
    form = record_forms.AttachForm(request.POST, request.FILES, auto_id="%s")
    general: tuple[str, ...] = ()
    if form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            with transaction.atomic():
                _service().attach_to_encounter(
                    actor=request.user,
                    encounter_id=encounter_id,
                    filename=_stored_name("anexo", upload),
                    stream=upload,
                    content_type=upload.content_type,
                )
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            record_forms.apply_service_errors(form, error)
        except Conflict as error:
            general = (conflict_text(error),)
        else:
            messages.success(request, gettext("Anexo incluído."))
            return redirect("med_records:encounter_edit", organization_id, encounter_id)
    types = {item.code: item for item in active_section_types(request.user)}
    side = {**_side_forms(None), "attach": form}
    return _editor_page(request, organization_id, encounter_id, context, types, side=side, general=general, status=400)


@never_cache
@require_GET
@clinic_page()
def encounter_return_section(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    """ "Retorno" beside the draft (#203), a deferred region (#464): what the agenda has, for who writes the draft."""
    from django.urls import reverse

    from skeleton.web.fragments import render_fragment

    context = _encounter_context(request, organization_id, encounter_id)
    if not context["info"].writable:
        raise Http404
    return render_fragment(
        request,
        "med_records/_return_section.html",
        {
            "organization_id": organization_id,
            "header": context["header"],
            "return_section": _return_section(request, context["header"]),
            "idempotency_key": uuid.uuid4().hex,
        },
        title=gettext("Retorno"),
        back_url=reverse("med_records:encounter_edit", args=(organization_id, encounter_id)),
    )


@require_POST
@clinic_page()
def encounter_return(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    """ "Retorno em N dias" from the editor (#203), a form of its own (#194): it asks the agenda.

    Only the author of a draft of an appointment; the text of the draft is not saved by this button
    (the page says so). A refusal comes back on the editor with the error on its field.
    """
    from applications.med_scheduling.service_api import SchedulingService

    context = _encounter_context(request, organization_id, encounter_id, strip=True)
    header = context["info"].header
    if not context["info"].writable or header.appointment_id is None or header.kind == "addendum":
        raise Http404
    scheduling = SchedulingService()
    try:
        types = scheduling.appointment_types(actor=request.user)
    except (NotFound, Forbidden):
        raise Http404 from None
    form = record_forms.ReturnForm(request.POST, types=types, prefix="return")
    general: tuple[str, ...] = ()
    if form.is_valid():
        values = form.cleaned_data
        try:
            with transaction.atomic():
                scheduling.request_return(
                    actor=request.user,
                    appointment_id=header.appointment_id,
                    days=values["days"],
                    appointment_type_id=_uuid(values["appointment_type"]) if values["appointment_type"] else None,
                    note=values["note"],
                    idempotency_key=_key(request),
                )
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            record_forms.apply_service_errors(form, error, {"appointment_type_id": "appointment_type"})
        except Conflict as error:
            general = (conflict_text(error),)
        else:
            messages.success(request, gettext("Retorno pedido à recepção."))
            return redirect("med_records:encounter_edit", organization_id, encounter_id)
    types_of = {item.code: item for item in active_section_types(request.user)}
    side = {**_side_forms(None), "return": form}
    return _editor_page(
        request, organization_id, encounter_id, context, types_of, side=side, general=general, status=400
    )


def _describe_sign(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> Confirmation:
    from django.urls import reverse

    context = _encounter_context(request, organization_id, encounter_id, strip=True)
    header = context["header"]
    addendum = header.kind == "addendum"
    return Confirmation(
        title=gettext("Assinar a correção") if addendum else gettext("Assinar o atendimento"),
        eyebrow=header.code,
        message=gettext("Leia as seções acima: elas ficam assinadas como estão."),
        submit_label=gettext("Assinar a correção") if addendum else gettext("Assinar o atendimento"),
        cancel_url=reverse("med_records:encounter_edit", args=(organization_id, encounter_id)),
        hidden={"revision": header.revision},
        template="med_records/encounter_sign.html",
        context={
            "cancel_label": gettext("Voltar à correção") if addendum else gettext("Voltar ao atendimento"),
            "sections": context["sections"],
            "info": context["info"],
            "together": _signed_together(request, organization_id, header),
            "consequences": [
                gettext("A correção assinada não muda mais nem é excluída.")
                if addendum
                else gettext("O atendimento assinado não muda mais nem é excluído."),
                gettext("Outra correção entra como um novo adendo, também assinado.")
                if addendum
                else gettext("Uma correção entra como adendo, também assinado."),
            ],
            "organization_id": organization_id,
            "header": header,
            "patient": context["patient"],
            "strip_allergies": context["strip_allergies"],
        },
    )


def _signed_together(request: HttpRequest, organization_id: UUID, header: Any) -> list[str]:
    """ "O que acontece junto" (#464): what the signature takes along, one sentence each; the other apps' by slot."""
    from django.utils.formats import date_format

    rows = []
    if header.appointment_id is not None and header.kind != "addendum":
        rows.append(gettext("A consulta passa a atendida na agenda."))
    order = _encounter_lab(request, header).get("order")
    if order is not None and order.items:
        # #352: the lab order written in the editor is issued with the signature.
        rows.append(
            ngettext(
                "O pedido de exames %(code)s, com %(count)s exame, é emitido.",
                "O pedido de exames %(code)s, com %(count)s exames, é emitido.",
                len(order.items),
            )
            % {"code": order.header.code, "count": len(order.items)}
        )
    asked = _asked_return(request, header)
    if asked is not None:
        rows.append(
            gettext("A recepção marca o retorno pedido, para %(day)s.")
            % {"day": date_format(asked.target_date, "SHORT_DATE_FORMAT")}
        )
    drafts = [row for row in _encounter_outputs(request, organization_id, header) if row["draft"]]
    for row in drafts:
        if order is None or row["code"] != order.header.code:
            rows.append(
                gettext("%(title)s (%(code)s) continua em rascunho: a assinatura não emite documento.")
                % {"title": row["title"], "code": row["code"]}
            )
    return rows


@never_cache
@clinic_page()
@confirmation_step(_describe_sign)
@require_POST
def encounter_sign(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            signed = _service().sign_encounter(
                actor=request.user, encounter_id=encounter_id, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except (Conflict, InvalidInput) as error:
        text = conflict_text(error) if isinstance(error, Conflict) else _errors(error)
        confirmation = _describe_sign(request, organization_id, encounter_id)
        return confirmation_page(request, confirmation, error=text, status=409)
    messages.success(
        request,
        gettext("Correção assinada. Ela fica junto do registro.")
        if signed.header.amends_id
        else gettext("Atendimento assinado. Uma correção entra como adendo."),
    )
    if signed.header.appointment_id and not signed.appointment_completed:
        messages.warning(request, gettext("A consulta não foi concluída na agenda."))
    _issue_encounter_lab(request, signed.header)
    return redirect("med_records:encounter", organization_id, encounter_id)


def _issue_encounter_lab(request: HttpRequest, header: Any) -> None:
    """Issue the lab order written in the encounter's editor, once the encounter is sealed (#352).

    Its own transaction: a refusal (no professional with a council, a rule of the clinic) leaves the order as a
    draft, to be issued from its page, and says so; the signature stands. A draft without exams stays a draft.
    """
    order = _encounter_lab(request, header).get("order")
    if order is None or not order.items:
        return
    try:
        with transaction.atomic():
            _service().issue_lab_order(
                actor=request.user, order_id=order.header.sysid, expected_revision=order.header.revision
            )
    except (Conflict, Forbidden, InvalidInput, NotFound) as error:
        if isinstance(error, Conflict):
            reason = lab_order_conflict_text(error)
        elif isinstance(error, Forbidden) and error.code == "lab_scope":
            reason = lab_scope_text()
        else:
            reason = gettext("abra o pedido para emiti-lo.")
        messages.warning(
            request,
            gettext("O pedido de exames %(code)s ficou em rascunho: %(reason)s")
            % {"code": order.header.code, "reason": reason},
        )
        return
    messages.success(request, gettext("Pedido de exames %(code)s emitido.") % {"code": order.header.code})


def _describe_section_remove(
    request: HttpRequest, organization_id: UUID, encounter_id: UUID, section_id: UUID
) -> Confirmation:
    from django.urls import reverse

    context = _encounter_context(request, organization_id, encounter_id)
    row = next((item for item in context["sections"] if item["section"].sysid == section_id), None)
    if row is None or not context["info"].writable:
        raise Http404
    return Confirmation(
        title=gettext("Remover a seção"),
        eyebrow=context["header"].code,
        subject=str(row["label"]),
        message=gettext("A seção e o que foi escrito nela saem do rascunho."),
        submit_label=gettext("Remover a seção"),
        cancel_url=reverse("med_records:encounter_edit", args=(organization_id, encounter_id)),
        hidden={"revision": context["header"].revision},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_section_remove)
@require_POST
def section_remove(request: HttpRequest, organization_id: UUID, encounter_id: UUID, section_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().remove_section(
                actor=request.user,
                encounter_id=encounter_id,
                section_id=section_id,
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        confirmation = _describe_section_remove(request, organization_id, encounter_id, section_id)
        return confirmation_page(request, confirmation, error=conflict_text(error), status=409)
    messages.success(request, gettext("Seção removida."))
    return redirect("med_records:encounter_edit", organization_id, encounter_id)


def _describe_consumption_remove(
    request: HttpRequest, organization_id: UUID, encounter_id: UUID, consumption_id: UUID
) -> Confirmation:
    from django.urls import reverse

    context = _encounter_context(request, organization_id, encounter_id)
    item = next((row for row in context["info"].consumption if row.sysid == consumption_id), None)
    if item is None or not context["info"].writable:
        raise Http404
    return Confirmation(
        title=gettext("Remover o item consumido"),
        eyebrow=context["header"].code,
        subject=item.item_label,
        message=gettext("O item sai da lista deste atendimento. A app dona do item só é avisada na assinatura."),
        submit_label=gettext("Remover o item"),
        cancel_url=reverse("med_records:encounter_edit", args=(organization_id, encounter_id)),
        hidden={"revision": context["header"].revision},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_consumption_remove)
@require_POST
def consumption_remove(
    request: HttpRequest, organization_id: UUID, encounter_id: UUID, consumption_id: UUID
) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().remove_consumption(
                actor=request.user,
                encounter_id=encounter_id,
                consumption_id=consumption_id,
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        confirmation = _describe_consumption_remove(request, organization_id, encounter_id, consumption_id)
        return confirmation_page(request, confirmation, error=conflict_text(error), status=409)
    messages.success(request, gettext("Item consumido removido."))
    return redirect("med_records:encounter_edit", organization_id, encounter_id)


def _describe_discard(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> Confirmation:
    from django.urls import reverse

    header = _encounter_context(request, organization_id, encounter_id)["header"]
    return Confirmation(
        title=gettext("Descartar o rascunho"),
        eyebrow=header.code,
        message=gettext("O rascunho e as seções dele saem do prontuário. Isso não se desfaz."),
        submit_label=gettext("Descartar o rascunho"),
        cancel_url=reverse("med_records:encounter_edit", args=(organization_id, encounter_id)),
        hidden={"revision": header.revision},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_discard)
@require_POST
def encounter_discard(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    header = _encounter_context(request, organization_id, encounter_id)["header"]
    try:
        with transaction.atomic():
            _service().discard_draft(
                actor=request.user, encounter_id=encounter_id, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        confirmation = _describe_discard(request, organization_id, encounter_id)
        return confirmation_page(request, confirmation, error=conflict_text(error), status=409)
    messages.success(request, gettext("Rascunho descartado."))
    return redirect("med_records:patient_section", organization_id, header.patient_id)


@require_POST
@clinic_page()
def addendum(request: HttpRequest, organization_id: UUID, encounter_id: UUID) -> HttpResponse:
    form = record_forms.AddendumForm(request.POST)
    if not form.is_valid():
        return _encounter_page(request, organization_id, encounter_id, form, status=400)
    try:
        with transaction.atomic():
            info = _service().add_addendum(
                actor=request.user,
                encounter_id=encounter_id,
                text=form.cleaned_data["text"],
                idempotency_key=_key(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        record_forms.apply_service_errors(form, error)
        return _encounter_page(request, organization_id, encounter_id, form, status=400)
    except Conflict as error:
        form.add_error(None, conflict_text(error))
        return _encounter_page(request, organization_id, encounter_id, form, status=400)
    return redirect("med_records:encounter_edit", organization_id, info.header.sysid)


# ------------------------------------------------------------------------------------ clinical lists


LIST_ADDERS = {"allergy": "add_allergy", "medication": "add_medication"}
LIST_FORMS = {"allergy": record_forms.AllergyForm, "medication": record_forms.MedicationForm}


@never_cache
@require_GET
@clinic_page()
def lists_view(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The allergies and the medications of the chart; adding one has its own page (#240)."""
    try:
        chart = _service().chart(actor=request.user, chart_id=chart_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    allergies = _service().allergies(actor=request.user, chart_id=chart_id)
    return render(
        request,
        "med_records/lists.html",
        _context(
            organization_id,
            chart=chart,
            patient=_patient(request, chart.patient_id),
            allergies=allergies,
            strip_allergies=tuple(row for row in allergies if row.status == "active"),
            medications=_service().medications(actor=request.user, chart_id=chart_id),
        ),
    )


def _return_path(request: HttpRequest, organization_id: UUID) -> str:
    """The page asked by ``next`` to go back to (#464), or "": only a page of an app of this organization.

    Another host, ``//host``, a scheme, a backslash, a path that climbs out with ``..`` or the address
    of another organization is ignored; the page itself authorizes again.
    """
    from django.urls import reverse

    value = (request.POST.get("next") or request.GET.get("next") or "")[:2000]
    home, apps, _rest = reverse("med_records:home", args=(organization_id,)).partition("/apps/")
    prefix = home + apps
    if not value.startswith(prefix) or "\\" in value or any(ord(char) < 32 for char in value):
        return ""
    if not url_has_allowed_host_and_scheme(value, allowed_hosts=None, require_https=request.is_secure()):
        return ""
    path = unquote(urlsplit(value).path)  # A browser reads %2e%2e as "..".
    if not path.startswith(prefix) or posixpath.normpath(path).rstrip("/") != path.rstrip("/"):
        return ""
    return value


@never_cache
@clinic_page()
def list_add(request: HttpRequest, organization_id: UUID, chart_id: UUID, kind: str) -> HttpResponse:
    """Add an allergy or a medication to the chart (#240): its own page; refused, the error on its field (#158).

    ``?next=`` is where the person was (the encounter, a page of another app, #464): a path of this site
    only, taken back after saving; anything else is ignored and the lists open.
    """
    from django.urls import reverse

    if kind not in LIST_FORMS:
        raise Http404
    next_path = _return_path(request, organization_id)
    context = _writable_chart_context(request, organization_id, chart_id)
    form = LIST_FORMS[kind](_posted(request), prefix=kind)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    getattr(_service(), LIST_ADDERS[kind])(
                        actor=request.user, chart_id=chart_id, idempotency_key=_key(request), **form.cleaned_data
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(
                    request,
                    gettext("Alergia registrada.") if kind == "allergy" else gettext("Medicamento registrado."),
                )
                if next_path:
                    return HttpResponseRedirect(next_path)
                return redirect("med_records:lists", organization_id, chart_id)
    context["back_url"] = next_path or reverse("med_records:lists", args=(organization_id, chart_id))
    context["next_path"] = next_path
    return render(request, "med_records/list_add.html", {**context, "form": form, "kind": kind}, status=status)


LIST_ENDINGS = {
    # kind: (status written, title, message)
    "allergy": (
        "resolved",
        gettext("Marcar a alergia como resolvida"),
        gettext("A alergia sai do destaque do prontuário e dos avisos ao prescrever. Ela continua no histórico."),
    ),
    "medication": (
        "ended",
        gettext("Encerrar o medicamento"),
        gettext("O medicamento sai da lista de medicamentos em uso. Ele continua no histórico."),
    ),
}


def _list_item(request: HttpRequest, chart_id: UUID, kind: str, item_id: UUID) -> Any:
    try:
        items = (
            _service().allergies(actor=request.user, chart_id=chart_id)
            if kind == "allergy"
            else _service().medications(actor=request.user, chart_id=chart_id)
        )
    except (NotFound, Forbidden):
        raise Http404 from None
    item = next((row for row in items if row.sysid == item_id and row.status == "active"), None)
    if item is None:
        raise Http404
    return item


def _describe_list_end(request: HttpRequest, organization_id: UUID, chart_id: UUID, kind: str, item_id: UUID) -> Any:
    from django.urls import reverse

    if kind not in LIST_ENDINGS:
        raise Http404
    item = _list_item(request, chart_id, kind, item_id)
    _status, title, message = LIST_ENDINGS[kind]
    return Confirmation(
        title=title,
        subject=item.substance if kind == "allergy" else item.name,
        message=message,
        submit_label=title,
        cancel_url=reverse("med_records:lists", args=(organization_id, chart_id)),
        hidden={"revision": item.revision},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_list_end)
@require_POST
def list_end(request: HttpRequest, organization_id: UUID, chart_id: UUID, kind: str, item_id: UUID) -> HttpResponse:
    """Resolve an allergy or end a medication of the chart (#119)."""
    if kind not in LIST_ENDINGS:
        raise Http404
    _list_item(request, chart_id, kind, item_id)
    status, _title, _message = LIST_ENDINGS[kind]
    changes = (("status", status),)
    try:
        with transaction.atomic():
            if kind == "allergy":
                _service().update_allergy(
                    actor=request.user, allergy_id=item_id, changes=changes, expected_revision=_revision(request)
                )
            else:
                _service().update_medication(
                    actor=request.user, medication_id=item_id, changes=changes, expected_revision=_revision(request)
                )
    except (NotFound, Forbidden):
        raise Http404 from None
    except (Conflict, InvalidInput) as error:
        messages.error(request, conflict_text(error) if isinstance(error, Conflict) else _errors(error))
    else:
        messages.success(
            request,
            gettext("Alergia marcada como resolvida.") if kind == "allergy" else gettext("Medicamento encerrado."),
        )
    return redirect("med_records:lists", organization_id, chart_id)


# ------------------------------------------------------------------------------------ documents


@never_cache
@clinic_page()
def document_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Draft a document in the chart (#240): its own page with the kind and the template, then the editor."""
    context = _writable_chart_context(request, organization_id, chart_id)
    chart = context["chart"]
    kinds = common_document_kinds(request.user)
    codes = {kind.code for kind in kinds}
    templates = _service().templates(actor=request.user, archive_id=chart.archive_id, kind="document")
    form = record_forms.NewDocumentForm(
        _posted(request),
        prefix="document",
        kinds=kinds,
        templates=[item for item in templates if item.document_kind in codes],
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            template = form.cleaned_data["template"]
            try:
                with transaction.atomic():
                    info = _service().draft_document(
                        actor=request.user,
                        chart_id=chart_id,
                        kind=form.cleaned_data["kind"],
                        template_id=_uuid(template) if template else None,
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error, NEW_DRAFT_ALIASES)
            else:
                return redirect("med_records:document_edit", organization_id, info.header.sysid)
    return render(request, "med_records/document_new.html", {**context, "form": form}, status=status)


def _own_editor(request: HttpRequest, organization_id: UUID, kind: str, document_id: UUID) -> str | None:
    """The address of the editor of the app that owns the kind (#477).

    ``None`` when the common editor writes the kind; ``""`` when nobody does now (the app is off, or
    its route does not answer with the organization and the document): the document is only read.
    """
    from django.urls import NoReverseMatch, reverse

    route = document_editor(request.user, kind)
    if not route:
        return route
    try:
        return reverse(route, args=(organization_id, document_id))
    except NoReverseMatch:
        logger.warning("med_records.document_editor_unresolved", extra={"contribution": kind})
        return ""


def _document_draft_url(request: HttpRequest, organization_id: UUID, kind: str, document_id: UUID) -> str:
    """Where a draft document goes on: the editor of its kind, or its page to read when nobody writes it now."""
    from django.urls import reverse

    editor = _own_editor(request, organization_id, kind, document_id)
    if editor:
        return editor
    name = "document_edit" if editor is None else "document"
    return reverse(f"med_records:{name}", args=(organization_id, document_id))


def _common_editor_only(*, draft: bool) -> Callable[..., Any]:
    """A page that writes a document in the common editor never writes one of an app with its own (#477).

    Opening it leads to the app's editor (for a ``draft`` of the actor, or for an issued document to
    replace) or to the page of the document; a POST is refused, whatever it asks, and writes nothing.
    """

    def decorator(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
        @wraps(view)
        def wrapper(request: HttpRequest, organization_id: UUID, document_id: UUID) -> HttpResponse:
            try:
                header = _service().document_header(actor=request.user, document_id=document_id)
            except (NotFound, Forbidden):
                raise Http404 from None
            editor = _own_editor(request, organization_id, header.kind, document_id)
            if editor is None:
                return view(request, organization_id, document_id)
            if request.method not in ("GET", "HEAD"):
                error = (
                    gettext("Nada foi gravado: este documento é escrito em uma tela própria. Continue por ela.")
                    if editor
                    else ""  # The page itself says that the app is off.
                )
                return _document_page(request, organization_id, document_id, error=error, status=409)
            mine = header.author_id == request.user.pk and not header.issued
            if editor and (mine if draft else header.issued):
                return redirect(editor)
            return redirect("med_records:document", organization_id, document_id)

        return wrapper

    return decorator


def _document_context(
    request: HttpRequest, organization_id: UUID, document_id: UUID, *, printing: bool = False, strip: bool = False
) -> dict[str, Any]:
    try:
        info = _service().document(actor=request.user, document_id=document_id, printing=printing)
    except (NotFound, Forbidden):
        raise Http404 from None
    return _context(
        organization_id,
        info=info,
        header=info.header,
        kind_label=record_kind_label(info.header.kind),
        patient=_patient(request, info.header.patient_id),
        strip_allergies=_strip_allergies(request, info.header.chart_id) if strip else None,
        idempotency_key=uuid.uuid4().hex,
    )


def _encounter_url(organization_id: UUID, header: Any) -> str:
    """The encounter a document or a lab order was written in (#464): the editor while it is the actor's draft.

    The editor sends who does not write it to the signed encounter.
    """
    from django.urls import reverse

    if header.encounter_id is None:
        return ""
    return reverse("med_records:encounter_edit", args=(organization_id, header.encounter_id))


@never_cache
@clinic_page()
def document_view(request: HttpRequest, organization_id: UUID, document_id: UUID) -> HttpResponse:
    return _document_page(request, organization_id, document_id)


def _document_page(
    request: HttpRequest, organization_id: UUID, document_id: UUID, *, error: str = "", status: int = 200
) -> HttpResponse:
    from django.urls import reverse

    context = _document_context(request, organization_id, document_id, strip=True)
    header = context["header"]
    # #477: a kind with its own editor goes on, and is replaced, in the page of its app; with it off, only read.
    editor = _own_editor(request, organization_id, header.kind, document_id)
    context["error"] = error
    context["app_off"] = editor == ""
    context["edit_url"] = editor or reverse("med_records:document_edit", args=(organization_id, document_id))
    context["replace_url"] = editor or reverse("med_records:document_replace", args=(organization_id, document_id))
    context["encounter_url"] = _encounter_url(organization_id, header)
    # A draft has no panel (#176) and no PDF (#402).
    context["panels"] = (
        _panels(request, organization_id, DOCUMENT_PANELS, document_id=header.sysid) if header.issued else []
    )
    context["pdfs"] = _service().document_pdfs(actor=request.user, document_id=header.sysid) if header.issued else ()
    context["pdf_key"] = uuid.uuid4().hex
    return render(request, "med_records/document.html", context, status=status)


@never_cache
@clinic_page()
def document_print(request: HttpRequest, organization_id: UUID, document_id: UUID) -> HttpResponse:
    from applications.med_scheduling.service_api import SchedulingService

    context = _document_context(request, organization_id, document_id, printing=True)
    if not context["header"].issued:
        raise Http404
    try:
        context["practice"] = SchedulingService().practice(actor=request.user)
    except (NotFound, Forbidden):
        context["practice"] = None
    return render(request, "med_records/document_print.html", context)


@clinic_page()
@require_POST
def document_pdf(request: HttpRequest, organization_id: UUID, document_id: UUID) -> HttpResponse:
    """Queue the PDF of an issued document (#402); the page lists it and its download when it is ready."""
    _pdf_queued(
        request,
        lambda: _service().issue_document_pdf(
            actor=request.user, document_id=document_id, idempotency_key=_key(request)
        ),
        gettext("O PDF do documento está sendo gerado; atualize a página em instantes."),
    )
    return redirect("med_records:document", organization_id, document_id)


@require_GET
@clinic_page()
def document_pdf_download(request: HttpRequest, organization_id: UUID, document_id: UUID, pdf_id: UUID) -> HttpResponse:
    try:
        url = _service().document_pdf_url(actor=request.user, document_id=document_id, pdf_id=pdf_id)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    return redirect(url)


@never_cache
@clinic_page()
@_common_editor_only(draft=True)
def document_edit(request: HttpRequest, organization_id: UUID, document_id: UUID) -> HttpResponse:
    context = _document_context(request, organization_id, document_id, strip=True)
    info = context["info"]
    if not info.writable:
        return redirect("med_records:document", organization_id, document_id)
    form = record_forms.DocumentForm(request.POST or None, initial={"title": info.header.title, "body": info.body})
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().update_document(
                        actor=request.user,
                        document_id=document_id,
                        title=form.cleaned_data["title"],
                        body=form.cleaned_data["body"],
                        expected_revision=_revision(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                if request.POST.get("action") == "issue":
                    return redirect("med_records:document_issue", organization_id, document_id)
                messages.success(request, gettext("Rascunho salvo."))
                return redirect("med_records:document_edit", organization_id, document_id)
    context.update(form=form, encounter_url=_encounter_url(organization_id, info.header))
    return render(request, "med_records/document_edit.html", context, status=status)


def _describe_issue(request: HttpRequest, organization_id: UUID, document_id: UUID) -> Confirmation:
    """The review before issuing (#198): the allergy warning of the text, with its own confirmation box.

    Only the author of the draft reaches it (anyone else gets 404), so only who writes the document
    sees which allergy its text cites; the patient and the allergies stay in the clinical strip.
    """
    from django.urls import reverse

    context = _document_context(request, organization_id, document_id, strip=True)
    header = context["header"]
    if not context["info"].writable:
        raise Http404
    try:
        alerts = _service().document_allergy_alerts(actor=request.user, document_id=document_id)
    except (NotFound, Forbidden, Conflict):
        raise Http404 from None
    return Confirmation(
        title=gettext("Emitir: %(document)s") % {"document": context["kind_label"]},
        eyebrow=header.code,
        subject=header.title,
        message=gettext("Leia o texto acima: ele é emitido como está."),
        submit_label=gettext("Emitir e voltar ao atendimento")
        if header.encounter_id
        else gettext("Emitir o documento"),
        cancel_url=reverse("med_records:document_edit", args=(organization_id, document_id)),
        hidden={"revision": header.revision, "allergy": [str(item.sysid) for item in alerts]},
        template="med_records/document_issue.html",
        context={
            "cancel_label": gettext("Voltar ao rascunho"),
            "consequences": [
                gettext("O documento emitido não muda mais nem é excluído."),
                gettext("Uma correção sai por outro documento, que substitui este."),
            ],
            "alerts": alerts,
            "allergy_checked": request.method == "POST" and request.POST.get("confirm_allergy") == "on",
            "patient": context["patient"],
            "header": header,
            "organization_id": organization_id,
            "strip_allergies": context["strip_allergies"],
            # #201: the text that will be sealed, read in the review (the read is in the trail).
            "body": context["info"].body,
            "notice": context["info"].notice,
        },
    )


@never_cache
@clinic_page()
@_common_editor_only(draft=True)
@confirmation_step(_describe_issue)
@require_POST
def document_issue(request: HttpRequest, organization_id: UUID, document_id: UUID) -> HttpResponse:
    # The allergies cited go back only with the box ticked: the confirmation is explicit (#198).
    confirmed = request.POST.getlist("allergy")[:50] if request.POST.get("confirm_allergy") == "on" else []
    try:
        with transaction.atomic():
            issued = _service().issue_document(
                actor=request.user,
                document_id=document_id,
                expected_revision=_revision(request),
                confirmed_allergy_ids=tuple(_uuid(item) for item in confirmed),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except (Conflict, InvalidInput) as error:
        text = conflict_text(error) if isinstance(error, Conflict) else _errors(error)
        return confirmation_page(
            request, _describe_issue(request, organization_id, document_id), error=text, status=409
        )
    messages.success(request, gettext("Documento emitido."))
    if issued.header.encounter_id is not None:  # #464: written in an encounter, back to it.
        return redirect("med_records:encounter_edit", organization_id, issued.header.encounter_id)
    return redirect("med_records:document", organization_id, document_id)


def _describe_replace(request: HttpRequest, organization_id: UUID, document_id: UUID) -> Confirmation:
    from django.urls import reverse

    context = _document_context(request, organization_id, document_id)
    header = context["header"]
    # Who may not replace it (#218) gets the same 404 on the confirmation and on the POST.
    if not context["info"].can_replace:
        raise Http404
    return Confirmation(
        title=gettext("Substituir o documento"),
        eyebrow=f"{header.code} · {context['kind_label']}",
        subject=header.title,
        message=gettext(
            "Um rascunho novo nasce com o texto deste documento. Quando ele for emitido, este passa a constar "
            "como substituído; o original continua guardado."
        ),
        submit_label=gettext("Criar o rascunho substituto"),
        cancel_url=reverse("med_records:document", args=(organization_id, document_id)),
        hidden={"idempotency_key": uuid.uuid4().hex},
    )


@never_cache
@clinic_page()
@_common_editor_only(draft=False)
@confirmation_step(_describe_replace)
@require_POST
def document_replace(request: HttpRequest, organization_id: UUID, document_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            info = _service().replace_document(
                actor=request.user, document_id=document_id, idempotency_key=_key(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
        return redirect("med_records:document", organization_id, document_id)
    return redirect("med_records:document_edit", organization_id, info.header.sysid)


# ------------------------------------------------------------------------------------ lab orders (#187)

SEARCH_RESULTS = 30


def lab_scope_text() -> str:
    return gettext("Um ou mais exames estão fora do que uma regra da clínica deixa você pedir.")


@never_cache
@clinic_page()
def lab_order_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Start a lab order draft (#187): its own page from the patient's tabs (#240) or, with ``encounter``
    in the POST, the button of the encounter's editor. The exams are chosen in the draft's editor."""
    context = _writable_chart_context(request, organization_id, chart_id)
    status, error = 200, ""
    if request.method == "POST":
        encounter = request.POST.get("encounter") or ""
        try:
            with transaction.atomic():
                info = _service().draft_lab_order(
                    actor=request.user,
                    chart_id=chart_id,
                    encounter_id=_uuid(encounter) if encounter else None,
                    idempotency_key=_key(request),
                )
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as refused:
            status, error = 400, _errors(refused)
        else:
            return redirect("med_records:lab_order_edit", organization_id, info.header.sysid)
    return render(request, "med_records/lab_order_new.html", {**context, "error": error}, status=status)


def _item_groups(items: tuple[Any, ...]) -> list[dict[str, Any]]:
    """The items under the panel that brought them, in the order the panels first appear; loose ones last."""
    groups: dict[str, dict[str, Any]] = {}
    for item in items:
        key = item.panel_code or ""
        groups.setdefault(key, {"panel": item.panel_name or item.panel_code, "items": []})["items"].append(item)
    loose = groups.pop("", None)
    return [*groups.values(), *([loose] if loose else [])]


def _lab_order_context(
    request: HttpRequest, organization_id: UUID, order_id: UUID, *, printing: bool = False, strip: bool = False
) -> dict[str, Any]:
    try:
        info = _service().lab_order(actor=request.user, order_id=order_id, printing=printing)
    except (NotFound, Forbidden):
        raise Http404 from None
    return _context(
        organization_id,
        info=info,
        header=info.header,
        groups=_item_groups(info.items),
        patient=_patient(request, info.header.patient_id),
        strip_allergies=_strip_allergies(request, info.header.chart_id) if strip else None,
        idempotency_key=uuid.uuid4().hex,
    )


def _lab_options(request: HttpRequest, chart_id: UUID, present: set[str], query: str) -> dict[str, Any]:
    """The panels and the markers found that the actor may still add, inside the scope of the active rules.

    ``present`` holds the references the order already has: they are not offered again.
    """
    from .extension import active_lab_scope

    archive_id = _service().chart(actor=request.user, chart_id=chart_id).archive_id
    scope = active_lab_scope(request.user)
    names = {item.ref: item for item in _service().lab_markers(actor=request.user, archive_id=archive_id)}
    panels, seen = [], set()
    # The own panels come first: one of them shadows the catalog's of the same code (as the service does).
    for panel in sorted(
        _service().lab_panels(actor=request.user, archive_id=archive_id), key=lambda item: item.origin != "archive"
    ):
        markers = [names[ref] for ref in panel.marker_refs if ref in names]
        if panel.code in seen or not markers:
            continue
        seen.add(panel.code)
        if all(scope.allows(marker_code=item.code, panel_code=panel.code) for item in markers):
            panels.append({"panel": panel, "markers": ", ".join(item.name for item in markers)})
    found: list[Any] = []
    if query:
        try:
            matches = _service().lab_markers(actor=request.user, archive_id=archive_id, query=query)
        except InvalidInput:
            matches = ()
        found = [item for item in matches if item.ref not in present and scope.allows(marker_code=item.code)][
            :SEARCH_RESULTS
        ]
        found += _tuss_found(request, query, present, scope)
    return {"panels": sorted(panels, key=lambda row: str(row["panel"].name).lower()), "found": found}


def _tuss_found(request: HttpRequest, query: str, present: set[str], scope: Any) -> list[dict[str, str]]:
    """The TUSS laboratory exams of a search (#353), after the markers: what the health plan reads."""
    from .service_api import tuss_item_name

    try:
        exams = _service().search_lab_exams(actor=request.user, query=query)
    except InvalidInput:
        return []
    return [
        {"ref": exam.ref, "code": exam.code, "name": tuss_item_name(exam.code, exam.term), "unit": ""}
        for exam in exams
        if exam.ref not in present and scope.allows(marker_code=exam.code)
    ]


def _lab_refs(request: HttpRequest, chart_id: UUID, refs: Any) -> list[Any]:
    """The exams of ``refs`` the actor may order (#378): markers of the archive (``g:``/``a:``) and TUSS exams
    (``t:``), inside the scope of the active rules; any other reference is left out, so the field refuses it.

    One already in the order is kept: the service does not repeat it.
    """
    from .extension import active_lab_scope
    from .service_api import tuss_item_name

    wanted = list(dict.fromkeys(str(ref).strip() for ref in refs if str(ref).strip()))
    if not wanted:
        return []
    try:
        archive_id = _service().chart(actor=request.user, chart_id=chart_id).archive_id
    except (NotFound, Forbidden):
        return []
    scope = active_lab_scope(request.user)
    found: dict[str, Any] = {}
    if any(not ref.startswith("t:") for ref in wanted):
        for item in _service().lab_markers(actor=request.user, archive_id=archive_id):
            if item.ref in wanted and scope.allows(marker_code=item.code):
                found[item.ref] = item
    for ref in wanted:
        code = ref.removeprefix("t:")
        if not ref.startswith("t:") or not code.isdigit() or len(code) > 10:
            continue
        try:
            exams = _service().search_lab_exams(actor=request.user, query=code, limit=5)
        except InvalidInput:
            continue
        exam = next((item for item in exams if item.code == code), None)
        if exam is not None and scope.allows(marker_code=exam.code):
            found[ref] = {"ref": exam.ref, "code": exam.code, "name": tuss_item_name(exam.code, exam.term), "unit": ""}
    return [found[ref] for ref in wanted if ref in found]


def _split_refs(refs: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The refs ticked in a search, as ``(marker_refs, exam_codes)``: a TUSS exam is ``t:<code>`` (#353)."""
    markers = tuple(ref for ref in refs if not ref.startswith("t:"))
    exams = tuple(ref.removeprefix("t:") for ref in refs if ref.startswith("t:"))
    return markers, exams


def _lab_order_step(request: HttpRequest, order_id: UUID, action: str, revision: int, chosen: Any = ()) -> None:
    """Run the action of a button of the draft; the service checks the panel, the markers and the scope.

    The exams chosen in the field (``chosen``, #378) go in the order at any button, before its action.
    """
    service = _service()
    if chosen:
        markers, exams = _split_refs(tuple(chosen))
        revision = service.add_lab_order_items(
            actor=request.user, order_id=order_id, marker_refs=markers, exam_codes=exams, expected_revision=revision
        ).header.revision
    if action.startswith("panel:"):
        service.add_lab_order_items(
            actor=request.user, order_id=order_id, panel_code=action.removeprefix("panel:"), expected_revision=revision
        )
    elif action == "markers" and not chosen:
        raise InvalidInput({"markers": [gettext("Escolha ao menos um exame na busca.")]})
    elif action.startswith("remove:"):
        service.remove_lab_order_item(
            actor=request.user,
            order_id=order_id,
            item_id=_uuid(action.removeprefix("remove:")),
            expected_revision=revision,
        )


LAB_ORDER_DONE = {
    "save": gettext_lazy("Rascunho salvo."),
    "markers": gettext_lazy("Exames acrescentados."),
}


@never_cache
@clinic_page()
def lab_order_edit(request: HttpRequest, organization_id: UUID, order_id: UUID) -> HttpResponse:
    """The author's lab order draft: one form, every button saves the indication first, then acts (#187).

    Panels are buttons of the same form; the exams are the core's live field (#378), searched on the chart's
    route as the person types, and go in the order at any button.
    """
    context = _lab_order_context(request, organization_id, order_id, strip=True)
    info = context["info"]
    if not info.writable:
        return redirect("med_records:lab_order", organization_id, order_id)
    form = record_forms.LabOrderForm(
        request.POST or None,
        initial={"clinical_indication": info.clinical_indication},
        exams=_exams_field(request, organization_id, info.header.chart_id),
    )
    status = 200
    if request.method == "POST":
        status = 400
        action = request.POST.get("action") or "save"
        if form.is_valid():
            try:
                with transaction.atomic():
                    saved = _service().update_lab_order(
                        actor=request.user,
                        order_id=order_id,
                        clinical_indication=form.cleaned_data["clinical_indication"],
                        expected_revision=_revision(request),
                    )
                    _lab_order_step(request, order_id, action, saved.header.revision, form.cleaned_data["markers"])
            except NotFound:
                raise Http404 from None
            except Forbidden as error:
                if error.code != "lab_scope":
                    raise Http404 from None
                form.add_error(None, lab_scope_text())
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, lab_order_conflict_text(error))
            else:
                if action == "issue":
                    return redirect("med_records:lab_order_issue", organization_id, order_id)
                if action in LAB_ORDER_DONE:
                    messages.success(request, LAB_ORDER_DONE[action])
                return redirect("med_records:lab_order_edit", organization_id, order_id)
        # The page again, with what was typed and the current items.
        context = _lab_order_context(request, organization_id, order_id, strip=True)
        info = context["info"]
    present = {item.marker_ref for item in info.items}
    context.update(
        form=form,
        panels=_lab_options(request, info.header.chart_id, present, "")["panels"],
        encounter_url=_encounter_url(organization_id, info.header),
    )
    return render(request, "med_records/lab_order_edit.html", context, status=status)


@never_cache
@clinic_page()
def lab_order_view(request: HttpRequest, organization_id: UUID, order_id: UUID) -> HttpResponse:
    context = _lab_order_context(request, organization_id, order_id, strip=True)
    header = context["header"]
    # #188: an issued order receives its results, from the chart's writers.
    context["can_enter_results"] = (
        header.status == "issued" and _service().chart(actor=request.user, chart_id=header.chart_id).writable
    )
    # #359: the reports of the order (issued, and the actor's drafts); an issued order is reported from here.
    # #464: which exams already have a result, and where; and the way back to the encounter that asked.
    answered = (
        {item.marker_ref: item for item in _service().lab_order_results(actor=request.user, order_id=order_id)}
        if header.status == "issued"
        else {}
    )
    context["encounter_url"] = _encounter_url(organization_id, header)
    context["has_results"] = bool(answered)
    context["groups"] = [
        {
            "panel": group["panel"],
            "items": [{"item": item, "result": answered.get(item.marker_ref)} for item in group["items"]],
        }
        for group in context["groups"]
    ]
    context["reports"] = (
        [item for item in _service().reports(actor=request.user, chart_id=header.chart_id) if item.order_id == order_id]
        if header.status == "issued"
        else []
    )
    return render(request, "med_records/lab_order.html", context)


@never_cache
@clinic_page()
def lab_order_print(request: HttpRequest, organization_id: UUID, order_id: UUID) -> HttpResponse:
    from applications.med_scheduling.service_api import SchedulingService

    context = _lab_order_context(request, organization_id, order_id, printing=True)
    if context["header"].status != "issued" or context["info"].document is None:
        raise Http404
    try:
        context["practice"] = SchedulingService().practice(actor=request.user)
    except (NotFound, Forbidden):
        context["practice"] = None
    return render(request, "med_records/lab_order_print.html", context)


def _describe_lab_order_issue(request: HttpRequest, organization_id: UUID, order_id: UUID) -> Confirmation:
    from django.urls import reverse

    context = _lab_order_context(request, organization_id, order_id, strip=True)
    header = context["header"]
    if not context["info"].writable:
        raise Http404
    return Confirmation(
        title=gettext("Emitir o pedido de exames"),
        eyebrow=header.code,
        subject=ngettext("%(count)s exame", "%(count)s exames", header.item_count) % {"count": header.item_count},
        message=gettext("Confira os exames e a indicação acima: o pedido é emitido como está."),
        submit_label=gettext("Emitir o pedido"),
        cancel_url=reverse("med_records:lab_order_edit", args=(organization_id, order_id)),
        hidden={"revision": header.revision},
        # #201: the exams by panel and the indication, as the order will be sealed.
        template="med_records/lab_order_issue.html",
        context={
            "cancel_label": gettext("Voltar ao rascunho"),
            "consequences": [
                gettext("O pedido vira um documento do prontuário, com o seu nome e conselho."),
                gettext("Emitido, não muda mais: uma correção é um pedido novo ou a substituição do documento."),
            ],
            **{
                key: context[key]
                for key in ("organization_id", "info", "header", "groups", "patient", "strip_allergies")
            },
        },
    )


def _describe_lab_order_discard(request: HttpRequest, organization_id: UUID, order_id: UUID) -> Confirmation:
    from django.urls import reverse

    context = _lab_order_context(request, organization_id, order_id)
    header = context["header"]
    if not context["info"].writable:
        raise Http404  # An issued or discarded order, or someone else's: nothing to discard.
    return Confirmation(
        title=gettext("Descartar o rascunho do pedido"),
        eyebrow=header.code,
        message=gettext(
            "O rascunho sai das listas do prontuário e não pode mais ser emitido. Ele não é apagado: "
            "o número fica registrado como descartado."
        ),
        submit_label=gettext("Descartar o rascunho"),
        cancel_url=reverse("med_records:lab_order_edit", args=(organization_id, order_id)),
        hidden={"revision": header.revision},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_lab_order_discard)
@require_POST
def lab_order_discard(request: HttpRequest, organization_id: UUID, order_id: UUID) -> HttpResponse:
    """Discard the author's lab order draft (#201); an issued one is refused and stays as it was."""
    header = _lab_order_context(request, organization_id, order_id)["header"]
    try:
        with transaction.atomic():
            _service().discard_lab_order(actor=request.user, order_id=order_id, expected_revision=_revision(request))
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, lab_order_conflict_text(error))
        return redirect("med_records:lab_order", organization_id, order_id)
    messages.success(request, gettext("Rascunho do pedido descartado."))
    if header.encounter_id is not None:  # #464: asked in an encounter, back to it.
        return redirect("med_records:encounter_edit", organization_id, header.encounter_id)
    return HttpResponseRedirect(_labs_url(organization_id, header.patient_id, "orders"))


@never_cache
@clinic_page()
@confirmation_step(_describe_lab_order_issue)
@require_POST
def lab_order_issue(request: HttpRequest, organization_id: UUID, order_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            issued = _service().issue_lab_order(
                actor=request.user, order_id=order_id, expected_revision=_revision(request)
            )
    except NotFound:
        raise Http404 from None
    except (Forbidden, Conflict, InvalidInput) as error:
        if isinstance(error, Forbidden) and error.code != "lab_scope":
            raise Http404 from None
        if isinstance(error, Forbidden):
            text = lab_scope_text()
        elif isinstance(error, Conflict):
            text = lab_order_conflict_text(error)
        else:
            text = _errors(error)
        return confirmation_page(
            request, _describe_lab_order_issue(request, organization_id, order_id), error=text, status=409
        )
    messages.success(request, gettext("Pedido de exames emitido."))
    if issued.header.encounter_id is not None:  # #464: asked in an encounter, back to it.
        return redirect("med_records:encounter_edit", organization_id, issued.header.encounter_id)
    return redirect("med_records:lab_order", organization_id, order_id)


def lab_order_conflict_text(error: Conflict) -> str:
    texts = {
        "empty": gettext("Acrescente ao menos um exame antes de emitir."),
        "issued": gettext("O pedido já foi emitido e não muda."),
        "discarded": gettext("O rascunho do pedido foi descartado e não muda mais."),
        "professional_required": gettext("Só um profissional com conselho cadastrado na agenda emite o pedido."),
    }
    return texts.get(error.code) or conflict_text(error)


# ------------------------------------------------------------------------------------ lab results (#188)

LAB_RESULT_ROWS = 100


def lab_results_conflict_text(error: Conflict) -> str:
    texts = {
        "empty": gettext("Lance ao menos um resultado antes de confirmar."),
        "confirmed": gettext("Os resultados já foram confirmados e não mudam; corrija-os com um conjunto novo."),
        "not_confirmed": gettext("Só resultados confirmados são corrigidos."),
        "superseded": gettext("Esses resultados já foram corrigidos; corrija o conjunto mais recente."),
    }
    return texts.get(error.code) or conflict_text(error)


def _age_months_text(months: int | None) -> str:
    """``30 anos e 5 meses``, ``1 ano``, ``8 meses``; ``Não informada`` without a birth date."""
    if months is None:
        return gettext("Não informada")
    years, rest = divmod(months, 12)
    parts = []
    if years:
        parts.append(ngettext("%(count)s ano", "%(count)s anos", years) % {"count": years})
    if rest or not years:
        parts.append(ngettext("%(count)s mês", "%(count)s meses", rest) % {"count": rest})
    return gettext(" e ").join(parts)


def _decimal_shown(value: str) -> str:
    """A canonical decimal as the page shows it: comma for the decimal point."""
    return value.replace(".", ",")


def _photo_text(item: Any) -> str:
    """The photographed range of a result, as the page shows it; empty without a range."""
    low, high = _decimal_shown(item.range_low), _decimal_shown(item.range_high)
    if low and high:
        limits = f"{low} – {high}"
    elif low or high:
        limits = f"≥ {low}" if low else f"≤ {high}"
    else:
        return ""
    return f"{limits} {item.unit}".strip()


def _same_result(stored: Any, value: str, text: str) -> bool:
    """Whether what was typed is what the result already has (nothing to write)."""
    from .labs import decimal_text, parse_decimal

    try:
        typed = decimal_text(parse_decimal(value))
    except ValueError:
        return False
    return typed == stored.value and " ".join(text.split()) == stored.value_text


def _result_rows(
    info: Any, *, found: tuple[Any, ...] = (), posted: Any = None, errors: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """The rows of the editor: the results, then the ordered markers still pending, then the markers found."""
    rows: list[dict[str, Any]] = []
    present: set[tuple[str, str]] = set()

    def key(ref: str, code: str) -> tuple[str, str]:
        return ("g", code) if ref.startswith("g:") else ("a", ref)

    for item in info.results:
        present.add(key(item.marker_ref, item.marker_code))
        rows.append(
            {
                "ref": item.marker_ref,
                "name": item.marker_name,
                "unit": item.unit,
                "value": _decimal_shown(item.value),
                "value_text": item.value_text,
                "result": item,
                "range": _photo_text(item),
            }
        )
    for marker in (*info.pending, *found):
        if key(marker.ref, marker.code) in present:
            continue
        present.add(key(marker.ref, marker.code))
        rows.append({"ref": marker.ref, "name": marker.name, "unit": marker.unit, "value": "", "value_text": ""})
    for number, row in enumerate(rows[:LAB_RESULT_ROWS]):
        row["index"] = number
        if posted is not None:
            row["value"] = (posted.get(f"value-{row['ref']}") or "")[:30]
            row["value_text"] = (posted.get(f"text-{row['ref']}") or "")[:200]
        row["error"] = (errors or {}).get(row["ref"], "")
    return rows[:LAB_RESULT_ROWS]


def _save_results(request: HttpRequest, info: Any) -> tuple[Any, dict[str, str]]:
    """Write every row that changed, with the revision of the page first; the errors by marker reference.

    A row left empty without a result is skipped; an empty row of a result removes it. The caller
    runs this in a transaction and rolls it back when a row is refused, so nothing is half saved.
    """
    stored = {item.marker_ref: item for item in info.results}
    revision = _revision(request)
    errors: dict[str, str] = {}
    current = info
    for ref in list(dict.fromkeys(request.POST.getlist("refs")))[:LAB_RESULT_ROWS]:
        value = (request.POST.get(f"value-{ref}") or "").strip()
        text = (request.POST.get(f"text-{ref}") or "").strip()
        before = stored.get(ref)
        if (before is None and not value and not text) or (before is not None and _same_result(before, value, text)):
            continue
        try:
            current = _service().set_lab_result(
                actor=request.user,
                result_set_id=info.header.sysid,
                marker_ref=ref,
                value=value or None,
                value_text=text,
                expected_revision=revision,
            )
        except InvalidInput as error:
            errors[ref] = _errors(error)
            continue
        revision = current.header.revision
    return current, errors


def _kept_rows(request: HttpRequest, info: Any) -> tuple[Any, ...]:
    """The markers of the rows the page sent, in their order: a row found and not typed yet stays (#201)."""
    refs = list(dict.fromkeys(request.POST.getlist("refs")))[:LAB_RESULT_ROWS]
    usable = {item.ref: item for item in _usable_markers(request, info)}
    return tuple(usable[ref] for ref in refs if ref in usable)


def _usable_markers(request: HttpRequest, info: Any, query: str = "") -> tuple[Any, ...]:
    """The active markers of the set's archive (the catalog's current version and the own ones), found by ``query``."""
    archive_id = _service().chart(actor=request.user, chart_id=info.header.chart_id).archive_id
    try:
        return _service().lab_markers(actor=request.user, archive_id=archive_id, query=query)
    except InvalidInput:
        return ()


def _lab_results_context(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> dict[str, Any]:
    try:
        info = _service().lab_result_set(actor=request.user, result_set_id=result_set_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    header = info.header
    return _context(
        organization_id,
        info=info,
        header=header,
        patient=_patient(request, header.patient_id),
        age_text=_age_months_text(info.age_months),
        idempotency_key=uuid.uuid4().hex,
    )


@never_cache
@clinic_page()
def lab_results_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """A new set of lab results of the chart (#188): the collection, then the editor of the values.

    ``?order=<sysid>`` starts from an issued lab order of the chart. The pregnancy is asked only
    when no active app informs it and the patient is not of the male sex.
    """
    from django.utils import timezone

    from .extension import has_pregnancy_provider

    try:
        chart = _service().chart(actor=request.user, chart_id=chart_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    patient = _patient(request, chart.patient_id)
    if not chart.writable or patient is None:
        raise Http404
    orders = [item for item in _service().lab_orders(actor=request.user, chart_id=chart_id) if item.status == "issued"]
    provider = has_pregnancy_provider(request.user)
    ask = patient.sex != "male" and not provider
    initial = {"collected_on": timezone.localdate(), "order": request.GET.get("order") or ""}
    form = record_forms.NewLabResultsForm(
        request.POST or None,
        initial=initial,
        orders=orders,
        attachments=_service().attachments(actor=request.user, chart_id=chart_id),
        ask_pregnancy=ask,
    )
    form.fields["collected_on"].widget.attrs["max"] = timezone.localdate().isoformat()
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    info = _service().draft_lab_results(
                        actor=request.user,
                        chart_id=chart_id,
                        collected_on=values["collected_on"],
                        lab_name=values["lab_name"],
                        order_id=_uuid(values["order"]) if values["order"] else None,
                        attachment_id=_uuid(values["attachment"]) if values["attachment"] else None,
                        pregnancy=values.get("pregnancy") or None,
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error, record_forms.LAB_RESULTS_ALIASES)
            else:
                return redirect("med_records:lab_results_edit", organization_id, info.header.sysid)
    context = _context(
        organization_id,
        chart=chart,
        patient=patient,
        form=form,
        provider=provider and patient.sex != "male",
        idempotency_key=request.POST.get("idempotency_key") or uuid.uuid4().hex,
    )
    return render(request, "med_records/lab_results_new.html", context, status=status)


@never_cache
@clinic_page()
def lab_results_edit(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> HttpResponse:
    """The author's draft of results: one row per marker, the search of loose markers, then the confirmation.

    Every button saves the typed values first, all or nothing: a refused value comes back on its
    row, with the message of the service (which never repeats it), and nothing is written. The
    search term goes by POST, never to the URL. Works without JavaScript.
    """
    context = _lab_results_context(request, organization_id, result_set_id)
    info = context["info"]
    if not info.writable:
        return redirect("med_records:lab_results", organization_id, result_set_id)
    form = record_forms.LabResultsForm(request.POST or None)
    status, found, posted, errors = 200, (), None, {}
    if request.method == "POST":
        action = request.POST.get("action") or "save"
        query = ""
        if form.is_valid():
            query = form.cleaned_data["query"].strip()
        try:
            with transaction.atomic():
                info, errors = _save_results(request, info)
                if errors:
                    transaction.set_rollback(True)
        except (NotFound, Forbidden):
            raise Http404 from None
        except Conflict as error:
            form.add_error(None, lab_results_conflict_text(error))
        if errors:
            form.add_error(None, gettext("Confira os valores marcados: nenhum resultado foi gravado."))
        if form.errors:
            # The page again with what was typed, the rows of markers found before included.
            status, posted = 400, request.POST
            context = _lab_results_context(request, organization_id, result_set_id)
            found = _kept_rows(request, info)
        elif action == "confirm":
            return redirect("med_records:lab_results_confirm", organization_id, result_set_id)
        elif action == "search" and query:
            context = _lab_results_context(request, organization_id, result_set_id)
            # #201: the rows found before and still empty stay; the new ones come after them.
            kept = _kept_rows(request, info)
            new = _usable_markers(request, info, query)[:SEARCH_RESULTS]
            found = (*kept, *(item for item in new if item.ref not in {row.ref for row in kept}))
            context.update(searched=True, found_none=not new)
            form = record_forms.LabResultsForm()  # The term was used: the field comes back empty.
        else:
            messages.success(request, gettext("Resultados salvos."))
            return redirect("med_records:lab_results_edit", organization_id, result_set_id)
    context.update(
        form=form,
        rows=_result_rows(context["info"], found=found, posted=posted, errors=errors),
        strip_allergies=_strip_allergies(request, context["header"].chart_id),
    )
    return render(request, "med_records/lab_results_edit.html", context, status=status)


def _reading_rows(request: HttpRequest, info: Any) -> list[dict[str, Any]]:
    """The results out of their range first, each with the value of the collection before (#464)."""
    rows = _result_rows(info)
    if info.header.status != "confirmed":
        return rows
    before = dict(_service().lab_previous_results(actor=request.user, result_set_id=info.header.sysid))
    for row in rows:
        point = before.get(row["ref"])
        if point is not None:
            value = f"{_decimal_shown(point.value)} {point.unit}".strip() if point.value else point.value_text
            row["previous"] = {"value": value, "on": point.collected_on, "out": point.flag in OUT_OF_RANGE}
    rows.sort(key=lambda row: "result" not in row or row["result"].flag not in OUT_OF_RANGE)
    return rows


def _return_url(request: HttpRequest, organization_id: UUID, header: Any) -> str:
    """ "Marcar retorno" (#464): the booking of the patient, for who books in some schedule; else empty."""
    from django.urls import reverse

    from applications.med_scheduling.service_api import SchedulingService

    try:
        schedules = SchedulingService().schedules(actor=request.user)
    except (NotFound, Forbidden):
        return ""
    if not any(item.writable for item in schedules):
        return ""
    query = _urlencode({"patient": str(header.patient_id)})
    return f"{reverse('med_scheduling:book', args=(organization_id,))}?{query}"


@never_cache
@clinic_page()
def lab_results_view(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> HttpResponse:
    context = _lab_results_context(request, organization_id, result_set_id)
    info = context["info"]
    header = info.header
    context["strip_allergies"] = _strip_allergies(request, header.chart_id)
    chart = _service().chart(actor=request.user, chart_id=header.chart_id)
    rows = _reading_rows(request, info)
    context.update(
        rows=rows,
        show_previous=any(row.get("previous") for row in rows),
        return_url=_return_url(request, organization_id, header) if header.status == "confirmed" else "",
        # #464: "Marcar como visto" is of who ordered the exams, once.
        can_mark_seen=info.ordered_by_actor and header.status == "confirmed" and info.seen_at is None,
        can_correct=chart.writable and header.status == "confirmed" and not header.superseded_by_code,
        chart=chart,
    )
    return render(request, "med_records/lab_results.html", context)


def _describe_lab_results_confirm(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> Confirmation:
    from django.urls import reverse

    context = _lab_results_context(request, organization_id, result_set_id)
    header = context["header"]
    if not context["info"].writable:
        raise Http404
    count = header.result_count
    # #201: the results that will be sealed, each with its value, range and situation.
    review = {
        "cancel_label": gettext("Voltar ao rascunho"),
        "consequences": [
            gettext("Os resultados e as faixas de referência usadas ficam selados e não mudam mais."),
            gettext("Uma correção é um conjunto novo, que substitui este."),
            *(
                [gettext("Quem pediu o exame recebe um aviso, sem o nome do paciente nem o exame.")]
                if header.order_id is not None and not context["info"].ordered_by_actor
                else []
            ),
        ],
        "organization_id": organization_id,
        "info": context["info"],
        "header": header,
        "patient": context["patient"],
        "rows": _result_rows(context["info"]),
        "strip_allergies": _strip_allergies(request, header.chart_id),
    }
    return Confirmation(
        title=gettext("Confirmar os resultados"),
        eyebrow=header.code,
        subject=ngettext("%(count)s resultado", "%(count)s resultados", count) % {"count": count},
        message=gettext("Confira os valores acima: eles são confirmados como estão."),
        submit_label=gettext("Confirmar os resultados"),
        cancel_url=reverse("med_records:lab_results_edit", args=(organization_id, result_set_id)),
        hidden={"revision": header.revision},
        template="med_records/lab_results_confirm.html",
        context=review,
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_lab_results_confirm)
@require_POST
def lab_results_confirm(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().confirm_lab_results(
                actor=request.user, result_set_id=result_set_id, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        return confirmation_page(
            request,
            _describe_lab_results_confirm(request, organization_id, result_set_id),
            error=lab_results_conflict_text(error),
            status=409,
        )
    messages.success(request, gettext("Resultados confirmados."))
    return redirect("med_records:lab_results", organization_id, result_set_id)


def _describe_lab_results_supersede(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> Confirmation:
    from django.urls import reverse

    context = _lab_results_context(request, organization_id, result_set_id)
    header = context["header"]
    if header.status != "confirmed" or header.superseded_by_code:
        raise Http404
    return Confirmation(
        title=gettext("Corrigir os resultados"),
        eyebrow=header.code,
        subject=ngettext("%(count)s resultado", "%(count)s resultados", header.result_count)
        % {"count": header.result_count},
        message=gettext(
            "Um rascunho novo nasce com a mesma coleta e os mesmos resultados, para você corrigir. Quando ele for "
            "confirmado, este conjunto passa a constar como corrigido e sai da evolução; o original continua guardado."
        ),
        submit_label=gettext("Criar o rascunho da correção"),
        cancel_url=reverse("med_records:lab_results", args=(organization_id, result_set_id)),
        hidden={"idempotency_key": uuid.uuid4().hex},
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_lab_results_supersede)
@require_POST
def lab_results_supersede(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            info = _service().supersede_lab_results(
                actor=request.user, result_set_id=result_set_id, idempotency_key=_key(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, lab_results_conflict_text(error))
        return redirect("med_records:lab_results", organization_id, result_set_id)
    return redirect("med_records:lab_results_edit", organization_id, info.header.sysid)


# ------------------------------------------------------------------------------------ templates and trail


def _templates_of(request: HttpRequest, *, personal: bool) -> list[Any]:
    """The active templates the actor sees: the own personal ones ("Meus modelos") or the clinic's (#240)."""
    return [item for item in _service().templates(actor=request.user) if item.personal == personal]


@clinic_page()
def templates_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """ "Meus modelos" (#240): the professional's personal templates; the clinic's are in Configurações."""
    archives = _service().archives(actor=request.user)
    if not archives:
        raise Http404
    return render(
        request,
        "med_records/templates.html",
        _context(
            organization_id,
            records_section="templates",
            templates=_templates_of(request, personal=True),
            writable=any(item.writable for item in archives),
        ),
    )


def _template_new(request: HttpRequest, organization_id: UUID, *, personal: bool) -> HttpResponse:
    """A new template of a document, in its own page (#240): personal from "Meus modelos", else the clinic's.

    Only who writes an archive opens it (the template goes to the default archive the actor writes).
    """
    archives = _service().archives(actor=request.user)
    if not any(item.writable for item in archives):
        raise Http404
    back = "med_records:templates" if personal else "med_records:settings_templates"
    form = record_forms.TemplateForm(_posted(request), kinds=common_document_kinds(request.user))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().create_template(
                        actor=request.user,
                        name=values["name"],
                        kind="document",
                        specialty=values["specialty"],
                        document_kind=values["document_kind"],
                        body=values["body"],
                        personal=personal,
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Modelo salvo."))
                return redirect(back, organization_id)
    values = {"form": form, "idempotency_key": request.POST.get("idempotency_key") or uuid.uuid4().hex}
    if personal:
        context = _context(organization_id, records_section="templates", **values)
        return render(request, "med_records/template_new.html", context, status=status)
    context = _settings_context(request, organization_id, "templates", **values)
    return render(request, "med_records/settings_template_new.html", context, status=status)


@clinic_page()
def template_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return _template_new(request, organization_id, personal=True)


@never_cache
@clinic_page()
def settings_templates(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Configurações › Prontuário › Modelos da clínica (#240): the templates every professional of the archive uses."""
    archives = _service().archives(actor=request.user)
    if not archives:
        raise Http404
    writable = {item.sysid for item in archives if item.writable}
    return render(
        request,
        "med_records/settings_templates.html",
        _settings_context(
            request,
            organization_id,
            "templates",
            rows=[
                {"item": item, "writable": item.archive_id in writable}
                for item in _templates_of(request, personal=False)
            ],
            writable=bool(writable),
        ),
    )


@never_cache
@clinic_page()
def settings_template_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return _template_new(request, organization_id, personal=False)


@never_cache
@clinic_page()
def settings_template(request: HttpRequest, organization_id: UUID, template_id: UUID) -> HttpResponse:
    """A template of the clinic, changed in its own page (#240): name, specialty and a document's text, with CAS."""
    writable = {item.sysid for item in _service().archives(actor=request.user) if item.writable}
    item = next((row for row in _templates_of(request, personal=False) if row.sysid == template_id), None)
    if item is None or item.archive_id not in writable:
        raise Http404
    document = item.kind == "document"
    form = record_forms.TemplateEditForm(
        _posted(request),
        document=document,
        initial={"name": item.name, "specialty": item.specialty, "body": item.body},
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().update_template(
                        actor=request.user,
                        template_id=item.sysid,
                        expected_revision=_revision(request),
                        name=values["name"],
                        specialty=values["specialty"],
                        body=values["body"] if document else None,
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                record_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Modelo salvo."))
                return redirect("med_records:settings_templates", organization_id)
    return render(
        request,
        "med_records/settings_template.html",
        _settings_context(
            request,
            organization_id,
            "templates",
            item=item,
            form=form,
            revision=request.POST.get("revision") or item.revision,
        ),
        status=status,
    )


# The confirmation of a page of Configurações › Prontuário keeps the settings menu (#240).
SETTINGS_CONFIRM = "med_records/settings_confirm.html"


def _template_confirmation(request: HttpRequest, organization_id: UUID, template_id: UUID, *, personal: bool) -> Any:
    from django.urls import reverse

    item = next((row for row in _templates_of(request, personal=personal) if row.sysid == template_id), None)
    if item is None:
        raise Http404
    shown = (
        {}
        if personal
        else {"template": SETTINGS_CONFIRM, "context": _settings_context(request, organization_id, "templates")}
    )
    return Confirmation(
        title=gettext("Desativar o modelo"),
        subject=item.name,
        message=gettext(
            "O modelo deixa de aparecer ao iniciar atendimentos e documentos. O que já foi escrito não muda."
        ),
        submit_label=gettext("Desativar o modelo"),
        cancel_url=reverse(
            "med_records:templates" if personal else "med_records:settings_templates", args=(organization_id,)
        ),
        hidden={"revision": item.revision},
        **shown,
    )


def _describe_template_deactivate(request: HttpRequest, organization_id: UUID, template_id: UUID) -> Confirmation:
    return _template_confirmation(request, organization_id, template_id, personal=True)


def _describe_settings_template_deactivate(
    request: HttpRequest, organization_id: UUID, template_id: UUID
) -> Confirmation:
    return _template_confirmation(request, organization_id, template_id, personal=False)


def _deactivate_template(request: HttpRequest, template_id: UUID) -> None:
    try:
        with transaction.atomic():
            _service().update_template(
                actor=request.user, template_id=template_id, active=False, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, gettext("Modelo desativado."))


@clinic_page()
@confirmation_step(_describe_template_deactivate)
@require_POST
def template_deactivate(request: HttpRequest, organization_id: UUID, template_id: UUID) -> HttpResponse:
    """Deactivate one of "Meus modelos" (#119, #240)."""
    _describe_template_deactivate(request, organization_id, template_id)
    _deactivate_template(request, template_id)
    return redirect("med_records:templates", organization_id)


@never_cache
@clinic_page()
@confirmation_step(_describe_settings_template_deactivate)
@require_POST
def settings_template_deactivate(request: HttpRequest, organization_id: UUID, template_id: UUID) -> HttpResponse:
    """Deactivate a template of the clinic (#119, #240)."""
    _describe_settings_template_deactivate(request, organization_id, template_id)
    _deactivate_template(request, template_id)
    return redirect("med_records:settings_templates", organization_id)


def _origin(entry: Any) -> str:
    """Where a read came from, for the trail page: the credential, and the client of a native app."""
    labels = {
        "web": gettext("Sessão web"),
        "native_client": gettext("Cliente nativo"),
        "api_token": gettext("Token de API"),
        "portal": gettext("Portal do paciente"),
    }
    label = labels.get(entry.origin, gettext("Outra"))
    return f"{label} ({entry.client_id})" if entry.client_id else label


@never_cache
@clinic_page()
def access_log_view(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The chart's read trail (#133), of the last 60 days unless the page asks for more (#464).

    The filters carry only the ``sysid`` of a member of the clinic and a number of days.
    """
    from datetime import timedelta

    from django.utils import timezone

    from skeleton.service_api.identity import IdentityService

    try:
        chart = _service().chart(actor=request.user, chart_id=chart_id)
        readers = _service().access_log_people(actor=request.user, chart_id=chart_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    # The names of the readers, one lookup (#133): the core's |person shows a member by name and
    # anyone else (who left, or never was a member) as "Pessoa indisponível".
    try:
        found = IdentityService().people(actor=request.user, user_ids=readers) if readers else ()
    except (Forbidden, InvalidInput):
        found = ()
    people = {str(person.sysid): person.display_name for person in found}
    form = record_forms.AccessLogFilterForm(
        request.GET if {"pessoa", "periodo"} & set(request.GET) else None,
        people=[(key, name) for key, name in sorted(people.items(), key=lambda row: row[1].casefold())],
    )
    person, days = "", record_forms.AccessLogFilterForm.DEFAULT_DAYS
    if form.is_bound and form.is_valid():
        person, days = form.cleaned_data["pessoa"], form.cleaned_data["periodo"] or days
    try:
        page = _service().access_log(
            actor=request.user,
            chart_id=chart_id,
            cursor=request.GET.get("cursor") or None,
            page_size=50,
            person_id=_uuid(person) if person else None,
            since=None if days == "all" else timezone.now() - timedelta(days=int(days)),
        )
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    next_url = ""
    if page.next_cursor:
        query = request.GET.copy()
        query["cursor"] = page.next_cursor
        next_url = f"?{query.urlencode()}"  # The cursor is opaque text: always encoded (#123).
    return render(
        request,
        "med_records/access_log.html",
        _context(
            organization_id,
            chart=chart,
            entries=[{"entry": entry, "origin": _origin(entry)} for entry in page.items],
            people=people,
            page=page,
            next_url=next_url,
            form=form,
            filtered=form.is_bound,
        ),
    )
