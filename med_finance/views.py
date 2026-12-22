"""Pages of the finance app: every read and write goes through FinanceService (and the other apps' services).

Amounts are typed in reais and shown with the ``brl`` filter; the service keeps integer centavos.
A desk, charge or receipt the actor cannot read answers 404.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.formats import date_format
from django.utils.translation import gettext, gettext_lazy, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from applications.med_patients.service_api import PatientService, clinic_page
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.confirm import Confirmation, confirmation_step

from . import forms as finance_forms
from .service_api import ChargeItemInput, FinanceService
from .slots import CHARGE_PANELS, RECEIPT_PANELS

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
            "hidden": sorted(confirmation.hidden.items()),
            "reason_label": confirmation.reason_label,
            "reason_required": confirmation.reason_required,
            "error": error,
            **confirmation.context,
        },
        status=status,
    )


# The confirmation of this app (#214): the core's card with "Voltar" (or the label of ``back_label``) instead of
# "Cancelar", so "Cancelar a conta" never sits beside a "Cancelar" that does the opposite.
CONFIRM_TEMPLATE = "med_finance/confirm.html"


def _service() -> FinanceService:
    return FinanceService()


def _people(request: HttpRequest, ids: Any) -> dict[str, str]:
    """The display names of members, by id as text; one lookup, a former member shows as unavailable."""
    from skeleton.service_api.identity import IdentityService

    wanted = tuple(dict.fromkeys(item for item in ids if item))
    if not wanted:
        return {}
    try:
        found = IdentityService().people(actor=request.user, user_ids=wanted)
    except (Forbidden, InvalidInput):
        return {}
    return {str(person.sysid): person.display_name for person in found}


def conflict_text(error: Conflict) -> str:
    texts = {
        "stale_revision": gettext("O registro mudou desde que a página abriu. Atualize a página e tente de novo."),
        "session_already_open": gettext("Este caixa já tem uma sessão aberta."),
        "session_closed": gettext("A sessão do caixa está fechada."),
        "insufficient_cash": gettext("A sangria é maior que o dinheiro esperado no caixa."),
        "no_open_session": gettext("Abra o caixa antes de receber."),
        "not_open": gettext("Só uma conta em aberto recebe pagamento."),
        "has_payments": gettext("Estorne os pagamentos antes de cancelar a conta."),
        "has_write_offs": gettext("Estorne as baixas antes de cancelar a conta."),
        "write_offs_not_enabled": gettext(
            "O caixa ainda não tem a conta de baixas no livro. Peça a quem administra a clínica para ativá-la em "
            "Configurações › Financeiro › Caixas."
        ),
        "receipt_not_voided": gettext("Anule o recibo antes de estornar o pagamento."),
        "ledger_rejected": gettext("O livro contábil recusou o lançamento (período travado ou conta não vinculada)."),
        "already_set_up": gettext("O financeiro já foi configurado nesta organização."),
    }
    if error.code in DETAILED_CONFLICTS:
        return str(error.detail)
    return texts.get(error.code, gettext("A operação conflita com o estado atual."))


# Conflicts whose message the service writes with what the page cannot know (the code repeated, #212).
DETAILED_CONFLICTS = ("duplicate_code", "appointment_charged")


def _errors(error: InvalidInput) -> str:
    return " ".join(text for texts in error.errors.values() for text in texts)


def _revision(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("revision", ""))
    except ValueError:
        return 0


def _key(request: HttpRequest) -> str:
    return (request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex


def _uuid(value: Any) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        raise Http404 from None


def _context(organization_id: UUID, **values: Any) -> dict[str, Any]:
    return {"organization_id": organization_id, **values}


def _panels(request: HttpRequest, organization_id: UUID, slot_name: str, **target: UUID) -> list[dict[str, Any]]:
    """The panels of a charge or a receipt (#177), in this page's frame, by ``order`` then name.

    The contributions to the slot (``med_finance.charge_panels``, ``med_finance.receipt_panels``; the deprecated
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
    except Exception as exc:  # noqa: BLE001 - one app's panel never breaks the page
        logger.warning(
            "med_finance.panel_failed", extra={"contribution": item.contribution.name, "error": type(exc).__name__}
        )
        return None


def _patients(request: HttpRequest, ids: list[UUID]) -> dict[UUID, Any]:
    if not ids:
        return {}
    try:
        found = PatientService().summaries(actor=request.user, patient_ids=tuple(dict.fromkeys(ids))[:200])
    except (NotFound, Forbidden):
        return {}
    return {item.sysid: item for item in found}


# How far back the desk looks for appointments seen and not billed, and the patient's new charge (#213).
UNBILLED_DAYS_DESK = 60
UNBILLED_DAYS_PATIENT = 365


def _unbilled(request: HttpRequest, *, days: int, patient_id: UUID | None = None, limit: int = 20) -> list[Any]:
    """The appointments seen and not billed, with the patient, read by the services (#213); none on a refusal."""
    from datetime import timedelta

    from django.utils import timezone

    # Seen is the state, not the clock: no end, an appointment concluded early still shows.
    try:
        rows = _service().unbilled_appointments(
            actor=request.user, patient_id=patient_id, start=timezone.now() - timedelta(days=days), limit=limit
        )
    except (NotFound, Forbidden, InvalidInput):
        return []
    names = _patients(request, [item.patient_id for item in rows])
    return [{"appointment": item, "patient": names.get(item.patient_id)} for item in rows]


def _run(request: HttpRequest, action: Any, success: str) -> bool:
    """Run a service command in a transaction; show the outcome as a message. 404 for unreadable."""
    try:
        with transaction.atomic():
            action()
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        messages.error(request, _errors(error))
        return False
    except Conflict as error:
        messages.error(request, conflict_text(error))
        return False
    messages.success(request, success)
    return True


def _form_run(form: Any, action: Any) -> bool:
    """Run a service command in a transaction; a refusal goes on the form, which keeps what was typed."""
    try:
        with transaction.atomic():
            action()
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        finance_forms.apply_service_errors(form, error)
        return False
    except Conflict as error:
        form.add_error(None, conflict_text(error))
        return False
    return True


# ------------------------------------------------------------------------------------ desk


@clinic_page()
def desk_view(request: HttpRequest, organization_id: UUID, *, open_form: Any = None, status: int = 200) -> HttpResponse:
    """The cash desk of the day: the session, its totals and movements, and the charges open until today.

    The list is the desk's charges with a balance to receive due today or earlier (#132), not the last ones created.
    Closed, the desk has one form, "Abrir o caixa"; open, the summary leads to "Suprimento ou sangria" and
    "Fechar o caixa", each on its own page (#239).
    """
    from django.urls import reverse
    from django.utils import timezone

    desks = _service().desks(actor=request.user)
    if not desks:
        # Who reads no desk but the accounts payable (the Financeiro of a clinic without a desk, #230)
        # lands on the bills: the menu "Financeiro" leads here.
        if _service().wallets(actor=request.user):
            return redirect("med_finance:bills", organization_id)
        return render(request, "med_finance/empty.html", _context(organization_id, manager=_manages_access(request)))
    desk = desks[0]
    session = _service().current_session(actor=request.user, desk_id=desk.sysid)
    report = _service().session_report(actor=request.user, session_id=session.sysid) if session else None
    today = timezone.localdate()
    page = _service().charges(actor=request.user, desk_id=desk.sysid, outstanding=True, end=today, page_size=30)
    charges = page.items
    names = _patients(request, [item.patient_id for item in charges])
    from .templatetags.med_finance_format import brl

    summary = _service().daily_summary(actor=request.user, date=today, desk_id=desk.sysid)
    payments = sum(item.count for item in summary.by_method)
    # Core 06 (#323): the day at a glance, each count with what it is.
    stats = [
        {
            "key": "received",
            "label": gettext("Recebido hoje"),
            "value": brl(summary.received),
            "icon": "credit-card",
            "hint": ngettext("%(count)d pagamento", "%(count)d pagamentos", payments) % {"count": payments},
        },
        {
            "key": "open",
            "label": gettext("Em aberto hoje"),
            "value": brl(summary.open_due_total),
            "icon": "clock",
            "hint": ngettext("%(count)d conta", "%(count)d contas", summary.open_due) % {"count": summary.open_due},
        },
        {
            "key": "session",
            "label": gettext("Sessão do caixa"),
            "value": gettext("Aberta") if session else gettext("Fechada"),
            "icon": "lock",
            "hint": (
                gettext("Desde %(time)s") % {"time": f"{timezone.localtime(session.opened_at):%H:%M}"}
                if session
                else gettext("Abra para receber em dinheiro")
            ),
        },
    ]
    weekday = date_format(today, "l").lower()
    breadcrumbs = [
        {"label": gettext("Financeiro"), "url": reverse("med_finance:desk", args=(organization_id,))},
        {"label": f"{weekday}, {date_format(today, 'SHORT_DATE_FORMAT')}"},
    ]
    total_by_method = sum(item.amount for item in report.by_method) if report else 0
    methods = [
        {"item": item, "share": round(item.amount * 100 / total_by_method) if total_by_method else 0}
        for item in (report.by_method if report else ())
    ]
    return render(
        request,
        "med_finance/desk.html",
        _context(
            organization_id,
            desk=desk,
            session=session,
            report=report,
            stats=stats,
            breadcrumbs=breadcrumbs,
            methods=methods,
            charges=[{"charge": item, "patient": names.get(item.patient_id)} for item in charges],
            more_charges=bool(page.next_cursor),
            outstanding_query=_charges_query(status=OUTSTANDING, due_to=today),
            unbilled=_unbilled(request, days=UNBILLED_DAYS_DESK),
            unbilled_days=UNBILLED_DAYS_DESK,
            idempotency_key=uuid.uuid4().hex,
            configure_url=_configure_url(request, organization_id),
            # A refused opening comes back bound and replaces the empty form (#154).
            open_form=open_form or finance_forms.OpenSessionForm(),
        ),
        status=status,
    )


def _manages_access(request: HttpRequest) -> bool:
    """Whether the actor manages the organization's access: the desks' page (``managed_desks``) is theirs."""
    from skeleton.service_api.access import AccessService

    return "access.manage" in AccessService().capabilities(actor=request.user)


def _configure_url(request: HttpRequest, organization_id: UUID) -> str:
    """The explicit way from the routine to Configurações › Financeiro (#239), for who configures it.

    Who manages the access opens the desks; who changes a price list, its items. Anyone else sees no link.
    """
    from django.urls import reverse

    if _manages_access(request):
        return reverse("med_finance:settings_desks", args=(organization_id,))
    if any(item.writable for item in _service().price_lists(actor=request.user)):
        return reverse("med_finance:settings_prices", args=(organization_id,))
    return ""


@require_POST
@clinic_page()
def session_open(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Open the cash desk; from a charge (#148), the desk of that charge, and back to it.

    The charge comes as its ``sysid`` only, read through the service with the actor's access: the
    page goes back to an address it builds, never to one it was given. Anything else goes back to
    the desk page.
    """
    form = finance_forms.OpenSessionForm(request.POST)
    charge = None
    try:
        charge = _service().charge(actor=request.user, charge_id=UUID(request.POST.get("charge", ""))).charge
    except (ValueError, NotFound, Forbidden):
        charge = None
    if form.is_valid() and _form_run(
        form,
        lambda: _service().open_session(
            actor=request.user,
            desk_id=charge.desk_id if charge is not None else None,
            opening_amount=form.cleaned_data["opening_amount"] or 0,
            idempotency_key=_key(request),
        ),
    ):
        messages.success(request, gettext("Caixa aberto."))
        if charge is not None:
            return redirect("med_finance:charge", organization_id, charge.sysid)
        return redirect("med_finance:desk", organization_id)
    # Refused: the page it came from, with what was typed and the error on the field (#158).
    if charge is not None:
        return charge_view(request, organization_id, charge.sysid, open_form=form, status=400)
    return desk_view(request, organization_id=organization_id, open_form=form, status=400)


def _writable_session(request: HttpRequest, session_id: UUID) -> tuple[Any, Any]:
    """The desk and the report of a session of a desk the actor changes (#196, #239); 404 otherwise.

    Who only reads the desk does not move nor close it: the desk page does not offer it, the address refuses it.
    """
    try:
        report = _service().session_report(actor=request.user, session_id=session_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    desk = next((item for item in _service().desks(actor=request.user) if item.sysid == report.session.desk_id), None)
    if desk is None or not desk.writable:
        raise Http404
    return desk, report


def _session_page(
    request: HttpRequest, organization_id: UUID, template: str, desk: Any, report: Any, form: Any, status: int
) -> HttpResponse:
    """The page of one form of an open session (#239): moving cash or closing; a refusal comes back with 400."""
    return render(
        request,
        template,
        _context(
            organization_id,
            desk=desk,
            session=report.session,
            report=report,
            form=form,
            idempotency_key=(request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex,
        ),
        status=status,
    )


@clinic_page()
def session_movement(request: HttpRequest, organization_id: UUID, session_id: UUID) -> HttpResponse:
    """ "Suprimento ou sangria" on its own page (#239), opened from the desk; saved, back to the desk."""
    template = "med_finance/session_movement.html"
    desk, report = _writable_session(request, session_id)
    if report.session.status != "open":
        return _session_closed(request, organization_id, session_id)
    if request.method != "POST":
        return _session_page(request, organization_id, template, desk, report, finance_forms.MovementForm(), 200)
    form = finance_forms.MovementForm(request.POST)
    if form.is_valid() and _form_run(
        form,
        lambda: _service().add_movement(
            actor=request.user,
            session_id=session_id,
            kind=form.cleaned_data["kind"],
            amount=form.cleaned_data["amount"],
            reason=form.cleaned_data["reason"],
            idempotency_key=_key(request),
        ),
    ):
        messages.success(request, gettext("Movimento registrado."))
        return redirect("med_finance:desk", organization_id)
    return _session_page(request, organization_id, template, desk, report, form, 400)


def _close_methods(report: Any) -> tuple[str, ...]:
    """The methods the closing checks besides cash (#214): Pix and the cards, and any other the session received."""
    others = tuple(
        item.method
        for item in (report.by_method if report else ())
        if item.method != "cash" and item.method not in finance_forms.CHECKED_METHODS
    )
    return (*finance_forms.CHECKED_METHODS, *others)


@clinic_page()
def session_close(request: HttpRequest, organization_id: UUID, session_id: UUID) -> HttpResponse:
    """Close the session on its own page (#239), in two steps (#119): the check by method, then the close.

    The first step (#214) shows, for cash and each other method, expected, informed and difference,
    warns of the desk's charges still open and repeats the note; the second closes.
    """
    from django.urls import reverse

    from .templatetags.med_finance_format import brl

    template = "med_finance/session_close.html"
    desk, report = _writable_session(request, session_id)
    if report.session.status != "open":
        return _session_closed(request, organization_id, session_id)
    if request.method != "POST":
        form = finance_forms.CloseSessionForm(methods=_close_methods(report))
        return _session_page(request, organization_id, template, desk, report, form, 200)
    form = finance_forms.CloseSessionForm(request.POST, methods=_close_methods(report))
    if not form.is_valid():
        return _session_page(request, organization_id, template, desk, report, form, 400)
    counted = form.cleaned_data["counted_amount"]
    if request.POST.get("confirmed") != "1":
        try:
            check = _service().closing_check(
                actor=request.user,
                session_id=session_id,
                counted_amount=counted,
                counted_by_method=form.counted_by_method(),
            )
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            finance_forms.apply_service_errors(form, error)
            return _session_page(request, organization_id, template, desk, report, form, 400)
        cash = check.conference[0]
        if cash.difference == 0:
            outcome = gettext("O caixa fecha sem diferença.")
        elif cash.difference > 0:
            outcome = gettext("Sobram %(amount)s.") % {"amount": brl(cash.difference)}
        else:
            outcome = gettext("Faltam %(amount)s.") % {"amount": brl(-cash.difference)}
        message = gettext(
            "Esperado em dinheiro: %(expected)s. Contado: %(counted)s. %(outcome)s "
            "Fechado, o caixa não recebe mais pagamentos nem movimentos."
        ) % {"expected": brl(cash.expected), "counted": brl(counted), "outcome": outcome}
        hidden = {
            "confirmed": "1",
            "revision": request.POST.get("revision", ""),
            "counted_amount": request.POST.get("counted_amount", ""),
            "note": form.cleaned_data["note"],
        }
        for method in form.methods:
            hidden[f"counted_{method}"] = request.POST.get(f"counted_{method}", "")
        confirmation = Confirmation(
            title=gettext("Fechar o caixa"),
            message=message,
            submit_label=gettext("Fechar o caixa"),
            cancel_url=reverse("med_finance:desk", args=(organization_id,)),
            hidden=hidden,
            template=CONFIRM_TEMPLATE,
            context={
                "conference": check.conference,
                "open_charges": check.open_charges,
                "open_charges_url": f"{reverse('med_finance:charges', args=(organization_id,))}?"
                + _charges_query(status=OUTSTANDING, due_to=_today()),
                "note": form.cleaned_data["note"],
                "back_label": gettext("Voltar ao caixa"),
            },
        )
        return confirmation_page(request, confirmation)
    try:
        with transaction.atomic():
            _service().close_session(
                actor=request.user,
                session_id=session_id,
                counted_amount=counted,
                counted_by_method=form.counted_by_method(),
                note=form.cleaned_data["note"],
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        finance_forms.apply_service_errors(form, error)
    except Conflict as error:
        if error.code == "session_closed":
            return _session_closed(request, organization_id, session_id)
        form.add_error(None, conflict_text(error))
    else:
        messages.success(request, gettext("Caixa fechado."))
        return redirect("med_finance:session", organization_id, session_id)
    return _session_page(request, organization_id, template, desk, report, form, 400)


def _today() -> Any:
    from django.utils import timezone

    return timezone.localdate()


def _session_closed(request: HttpRequest, organization_id: UUID, session_id: UUID) -> HttpResponse:
    """A session closed meanwhile (another tab, another person): its page says who closed it and when."""
    messages.error(request, gettext("Este caixa já foi fechado. Nada foi alterado."))
    return redirect("med_finance:session", organization_id, session_id)


@clinic_page()
def session_view(request: HttpRequest, organization_id: UUID, session_id: UUID) -> HttpResponse:
    try:
        report = _service().session_report(actor=request.user, session_id=session_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    from .templatetags.med_finance_format import brl

    session = report.session
    closing = {"counted_amount": brl(session.counted_amount), "note": session.note}
    # Who opened and who closed (#196): they may differ; one lookup, a former member shows as unavailable.
    people = _people(request, (session.opened_by_id, session.closed_by_id))
    return render(
        request,
        "med_finance/session.html",
        _context(
            organization_id,
            report=report,
            opening_reading=finance_forms.OpenSessionForm(),
            opening_values={"opening_amount": brl(session.opening_amount)},
            closing_reading=finance_forms.CloseSessionForm(),
            closing_values=closing,
            people=people,
        ),
    )


# ------------------------------------------------------------------------------------ charges


# The status filter of the charges page: a status of the model, or "outstanding" (open or partially paid).
OUTSTANDING = "outstanding"


def _charges_query(*, status: str = "", due_from: Any = None, due_to: Any = None) -> str:
    """The query string of the charges page for a filter (the desk and the receivables link to it, #132)."""
    from django.utils.http import urlencode

    values = {
        "status": status,
        "due_from": due_from.isoformat() if due_from else "",
        "due_to": due_to.isoformat() if due_to else "",
    }
    return urlencode({name: value for name, value in values.items() if value})


def _query_date(request: HttpRequest, name: str) -> Any:
    from datetime import date as day_type

    value = request.GET.get(name) or ""
    if not value:
        return None
    try:
        return day_type.fromisoformat(value)
    except ValueError:
        raise Http404 from None


CHARGE_CODE = r"[Cc]0*\d{1,8}"
RECEIPT_NUMBER = r"(\d{4})/0*(\d{1,6})"


def _search_patients(request: HttpRequest, query: str) -> tuple[UUID, ...]:
    """The patients a search term finds (name, CPF, code or phone), by the patients' service; none on a refusal.

    A CPF typed with its dots and dash ("390.533.447-05") goes as its 11 digits.
    """
    import re

    if re.fullmatch(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", query):
        query = re.sub(r"\D", "", query)
    try:
        return tuple(
            item.sysid for item in PatientService().search(actor=request.user, query=query, page_size=100).items
        )
    except (NotFound, Forbidden, InvalidInput):
        return ()


def _search_term(request: HttpRequest) -> str:
    """The search term of a list, posted (#215): a name or a CPF never lands in the URL, as in the patients."""
    if request.method != "POST":
        return ""
    return request.POST.get("q", "").strip()[:100]


@clinic_page()
def charges_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The charges, filtered by status ("A receber" too) and due dates; the filter travels in the query string.

    The search by patient (name, CPF, code or phone) or by the charge's number goes by POST (#215).
    """
    import re

    from django.utils.http import urlencode

    from .models import Charge

    query = _search_term(request)
    searched: dict[str, Any] = {}
    if query:
        if re.fullmatch(CHARGE_CODE, query):
            searched["code"] = "C" + re.sub(r"\D", "", query).zfill(8)
        else:
            searched["patient_ids"] = _search_patients(request, query)
    statuses = ((OUTSTANDING, gettext("A receber (em aberto ou parcial)")), *Charge.Status.choices)
    form = finance_forms.ChargesFilterForm(request.GET or None, statuses=statuses, auto_id="%s")
    valid = form.is_valid() if form.is_bound else True
    if not form.is_bound:
        form.cleaned_data = {}
    status = form.value("status") or ""
    due_from = form.value("due_from")
    due_to = form.value("due_to")
    try:
        page = _service().charges(
            actor=request.user,
            status=None if status in ("", OUTSTANDING) else status,
            outstanding=status == OUTSTANDING,
            start=due_from,
            end=due_to,
            cursor=None if query else request.GET.get("cursor") or None,
            page_size=50,
            **searched,
        )
    except InvalidInput:
        raise Http404 from None
    names = _patients(request, [item.patient_id for item in page.items])
    filters = _charges_query(status=status, due_from=due_from, due_to=due_to)
    next_url = ""
    if page.next_cursor and not query:
        next_url = "?" + "&".join(part for part in (filters, urlencode({"cursor": page.next_cursor})) if part)
    return render(
        request,
        "med_finance/charges.html",
        _context(
            organization_id,
            page=page,
            status=status,
            due_from=due_from,
            due_to=due_to,
            query=query,
            more_found=bool(query and page.next_cursor),
            filtered=bool(filters) or bool(query) or not valid,
            filter_form=form,
            next_url=next_url,
            rows=[{"charge": item, "patient": names.get(item.patient_id)} for item in page.items],
        ),
        status=200 if valid else 400,
    )


@clinic_page()
def charge_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    desks = _service().desks(actor=request.user)
    if not desks:
        raise Http404
    patient = None
    patient_id = request.GET.get("patient") or request.POST.get("patient") or ""
    if patient_id:
        try:
            patient = PatientService().summary(actor=request.user, patient_id=_uuid(patient_id))
        except NotFound:
            raise Http404 from None
    prices = _service().price_items(actor=request.user) if desks[0].price_list_id else ()
    # "Item da tabela" or "Descrição livre" (#132): the choice travels in the query string and in the form.
    mode = request.POST.get("mode") or request.GET.get("mode") or ""
    if mode not in ("table", "free"):
        mode = "table" if prices else "free"
    if not prices:
        mode = "free"
    item_form = finance_forms.TableItemForm if mode == "table" else finance_forms.FreeItemForm
    posted = request.method == "POST" and patient is not None
    try:
        count = int(request.POST.get("rows", "1")) if posted else 1
    except ValueError:
        count = 1
    count = min(max(count, 1), finance_forms.MAX_ITEMS)
    adding = posted and "add_row" in request.POST and count < finance_forms.MAX_ITEMS
    # The patient's appointments seen and not billed (#213): "Gerar a conta" or the origin of this charge.
    unbilled = _unbilled(request, days=UNBILLED_DAYS_PATIENT, patient_id=patient.sysid) if patient else []
    form = finance_forms.ChargeForm(
        request.POST if posted and not adding else None,
        initial=_typed(request, "", ("payer_name", "payer_document", "appointment")),
        appointments=[row["appointment"] for row in unbilled],
    )
    if adding:
        # "Acrescentar item": the same page with one more line and what was typed, nothing validated yet.
        count += 1
        rows = [_item_row(request, item_form, index, prices, bound=False) for index in range(count)]
    else:
        rows = [_item_row(request, item_form, index, prices, bound=posted) for index in range(count)]
    status = 200
    item_errors: list[str] = []
    if posted and not adding:
        status = 400
        filled = [row for row in rows if row.has_changed()]
        rows_valid = all(row.is_valid() for row in rows)
        if form.is_valid() and rows_valid and filled:
            values = form.cleaned_data
            items = tuple(
                ChargeItemInput(
                    code=row.cleaned_data.get("code", ""),
                    description=row.cleaned_data.get("description", ""),
                    quantity=row.cleaned_data["quantity"],
                    unit_amount=row.cleaned_data.get("unit_amount"),
                    discount_amount=row.cleaned_data["discount_amount"] or 0,
                )
                for row in filled
            )
            try:
                with transaction.atomic():
                    detail = _service().create_charge(
                        actor=request.user,
                        patient_id=patient.sysid,
                        items=items,
                        payer_name=values["payer_name"],
                        payer_document=values["payer_document"],
                        appointment_id=UUID(values["appointment"]) if values.get("appointment") else None,
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                finance_forms.apply_service_errors(form, error, rows=filled)
            except Conflict as error:
                # A second live charge of the appointment names the one it has, on the field (#213).
                form.add_error("appointment" if error.code == "appointment_charged" else None, conflict_text(error))
            else:
                messages.success(request, gettext("Conta a receber criada."))
                return redirect("med_finance:charge", organization_id, detail.charge.sysid)
        if not filled:
            item_errors.append(gettext("Informe ao menos um item."))
        # Each error says its item and field, as the service told it on the row (#158).
        for index, row in enumerate(rows, start=1):
            for field in row:
                for error in field.errors:
                    item_errors.append(
                        gettext("Item %(number)s · %(field)s: %(error)s")
                        % {"number": index, "field": field.label, "error": error}
                    )
    modes = ()
    if patient is not None and prices:
        from django.utils.http import urlencode

        modes = tuple(
            {
                "url": "?" + urlencode({"patient": patient.sysid, "mode": value}),
                "label": label,
                "current": mode == value,
            }
            for value, label in (("table", gettext("Item da tabela")), ("free", gettext("Descrição livre")))
        )
    return render(
        request,
        "med_finance/charge_new.html",
        _context(
            organization_id,
            patient=patient,
            # #378: without a patient, the field of the patients app searches on the server as the person types.
            pick=None
            if patient
            else finance_forms.PatientPickForm(organization_id=organization_id, actor=request.user),
            form=form,
            mode=mode,
            modes=modes,
            rows=rows,
            row_count=len(rows),
            can_add=len(rows) < finance_forms.MAX_ITEMS,
            item_errors=item_errors,
            unbilled=unbilled,
            unbilled_days=UNBILLED_DAYS_PATIENT,
            can_charge=desks[0].writable,
            idempotency_key=(request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex,
        ),
        status=status,
    )


def _typed(request: HttpRequest, prefix: str, names: Any) -> dict[str, str]:
    """What was typed in a form, as initial values: "Acrescentar item" shows it back without validating."""
    if request.method != "POST":
        return {}
    names = names or ("payer_name", "payer_document", "appointment")
    return {name: request.POST[f"{prefix}{name}"] for name in names if f"{prefix}{name}" in request.POST}


def _item_row(request: HttpRequest, form_class: Any, index: int, prices: Any, *, bound: bool) -> Any:
    """One line of a new charge; a blank line is left out (``empty_permitted``), so no line is ``required``."""
    prefix = f"item-{index}"
    options = {"prefix": prefix, "prices": prices, "use_required_attribute": False}
    if bound:
        return form_class(request.POST, empty_permitted=True, **options)
    return form_class(initial=_typed(request, f"{prefix}-", tuple(form_class.base_fields)), **options)


@clinic_page()
def charge_view(
    request: HttpRequest,
    organization_id: UUID,
    charge_id: UUID,
    *,
    payment_form: Any = None,
    open_form: Any = None,
    status: int = 200,
) -> HttpResponse:
    try:
        detail = _service().charge(actor=request.user, charge_id=charge_id)
        payments = _service().payments(actor=request.user, charge_id=charge_id)
        receipts = _service().receipts(actor=request.user, charge_id=charge_id).items
        write_offs = _service().write_offs(actor=request.user, charge_id=charge_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    charge = detail.charge
    if request.method == "GET" and status == 200:
        from skeleton.service_api.search import record_recent_access

        record_recent_access(actor=request.user, concept="med_finance.charge", ref=charge.sysid)
    receipt_of = {item.payment_id: item for item in receipts}
    # #148: an open charge is received only with its desk open; closed, the page offers to open it.
    receiving = detail.writable and charge.status in ("open", "partially_paid")
    session = _service().current_session(actor=request.user, desk_id=charge.desk_id) if receiving else None
    desk = None
    if receiving and session is None:
        desk = next((item for item in _service().desks(actor=request.user) if item.sysid == charge.desk_id), None)
    panels = _panels(request, organization_id, CHARGE_PANELS, charge_id=charge.sysid)
    return render(
        request,
        "med_finance/charge.html",
        _context(
            organization_id,
            detail=detail,
            charge=charge,
            origin=_service().charge_appointment(actor=request.user, charge_id=charge.sysid),
            patient=_patients(request, [charge.patient_id]).get(charge.patient_id),
            payer_reading=finance_forms.ChargeForm(
                initial={"payer_name": charge.payer_name, "payer_document": charge.payer_document}
            ),
            payments=[{"payment": item, "receipt": receipt_of.get(item.sysid)} for item in payments],
            write_offs=write_offs,
            payment_form=payment_form
            or finance_forms.PaymentForm(initial={"amount": f"{charge.balance // 100},{charge.balance % 100:02d}"}),
            reason_form=finance_forms.ReasonForm(),
            idempotency_key=uuid.uuid4().hex,
            panels=panels,
            desk_closed=receiving and session is None,
            can_open_desk=desk is not None and desk.writable,
            open_form=open_form or finance_forms.OpenSessionForm(),
            # Who cancelled the charge (#214) or wrote its balance off (#468), beside when and why.
            people=_people(
                request,
                (
                    charge.cancelled_by_id,
                    *(item.written_off_by_id for item in write_offs),
                    *(item.reversed_by_id for item in write_offs),
                ),
            ),
        ),
        status=status,
    )


def _describe_charge_action(request: HttpRequest, organization_id: UUID, charge_id: UUID, action: str) -> Any:
    from django.urls import reverse

    if action != "cancel":
        return None
    try:
        charge = _service().charge(actor=request.user, charge_id=charge_id).charge
    except (NotFound, Forbidden):
        raise Http404 from None
    if charge.status in ("cancelled", "paid", "written_off") or charge.balance != charge.total:
        raise Http404
    patient = _patients(request, [charge.patient_id]).get(charge.patient_id)
    return Confirmation(
        title=gettext("Cancelar a conta"),
        eyebrow=charge.code,
        subject=patient.display_name if patient else "",
        message=gettext("A conta deixa de cobrar o paciente e fica guardada como cancelada. Isso não se desfaz."),
        submit_label=gettext("Cancelar a conta"),
        cancel_url=reverse("med_finance:charge", args=(organization_id, charge_id)),
        hidden={"revision": charge.revision},
        reason_label=gettext("Motivo do cancelamento"),
        reason_required=True,
        # #214: "Cancelar a conta" and "Voltar", never two "Cancelar" of opposite meanings.
        template=CONFIRM_TEMPLATE,
    )


@clinic_page()
@confirmation_step(_describe_charge_action)
@require_POST
def charge_action(request: HttpRequest, organization_id: UUID, charge_id: UUID, action: str) -> HttpResponse:
    revision = _revision(request)
    if action == "pay":
        form = finance_forms.PaymentForm(request.POST)
        received: list[Any] = []
        if form.is_valid() and _form_run(
            form,
            lambda: received.append(
                _service().register_payment(
                    actor=request.user,
                    charge_id=charge_id,
                    method=form.cleaned_data["method"],
                    amount=form.cleaned_data["amount"],
                    installments=form.cleaned_data["installments"],
                    authorization_code=form.cleaned_data["authorization_code"],
                    tendered_amount=form.cleaned_data["tendered_amount"],
                    expected_revision=revision,
                    idempotency_key=_key(request),
                )
            ),
        ):
            from .templatetags.med_finance_format import brl

            done = gettext("Pagamento recebido e recibo emitido.")
            if received[0].tendered_amount is not None:
                # #214: the payment is the amount; what was handed over and the change are said once.
                done = gettext(
                    "Pagamento de %(amount)s recebido e recibo emitido. Entregue %(tendered)s: troco de %(change)s."
                ) % {
                    "amount": brl(received[0].amount),
                    "tendered": brl(received[0].tendered_amount),
                    "change": brl(received[0].change),
                }
            messages.success(request, done)
            # #132: straight to the receipt, whose first action is printing it.
            receipt = _receipt_of(request, charge_id, received[0].sysid)
            if receipt is not None:
                _mark_issued(request, receipt.sysid)
                return redirect("med_finance:receipt", organization_id, receipt.sysid)
            return redirect("med_finance:charge", organization_id, charge_id)
        return charge_view(request, organization_id=organization_id, charge_id=charge_id, payment_form=form, status=400)
    elif action == "confirm":
        _run(
            request,
            lambda: _service().confirm_charge(actor=request.user, charge_id=charge_id, expected_revision=revision),
            gettext("Conta a receber confirmada."),
        )
    elif action == "cancel":
        form = finance_forms.ReasonForm(request.POST, limit=200)
        if not form.is_valid():
            # The confirmation again, with what to fix (#158); the core does not give the typed text back yet
            # (alaorneto/skeleton#966).
            confirmation = _describe_charge_action(request, organization_id, charge_id, action)
            return confirmation_page(request, confirmation, error=form.error(), status=400)
        _run(
            request,
            lambda: _service().cancel_charge(
                actor=request.user,
                charge_id=charge_id,
                reason=form.cleaned_data["reason"],
                expected_revision=revision,
            ),
            gettext("Conta a receber cancelada."),
        )
    else:
        raise Http404
    return redirect("med_finance:charge", organization_id, charge_id)


def _receipt_of(request: HttpRequest, charge_id: UUID, payment_id: UUID) -> Any:
    """The receipt issued for a payment of the charge, or ``None``."""
    try:
        receipts = _service().receipts(actor=request.user, charge_id=charge_id).items
    except (NotFound, Forbidden):
        return None
    return next((item for item in receipts if item.payment_id == payment_id), None)


def _payment_of(request: HttpRequest, charge_id: UUID, payment_id: UUID) -> Any:
    try:
        payments = _service().payments(actor=request.user, charge_id=charge_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    payment = next((item for item in payments if item.sysid == payment_id), None)
    if payment is None or payment.status != "registered":
        raise Http404
    return payment


def _describe_reverse(request: HttpRequest, organization_id: UUID, payment_id: UUID) -> Confirmation:
    """The reversal in one step (#214): the receipt of the payment is voided with the same reason."""
    from django.urls import reverse

    from .templatetags.med_finance_format import brl, finance_label

    charge_id = _uuid(request.GET.get("charge") or request.POST.get("charge", ""))
    payment = _payment_of(request, charge_id, payment_id)
    try:
        charge = _service().charge(actor=request.user, charge_id=charge_id).charge
    except (NotFound, Forbidden):
        raise Http404 from None
    receipt = _receipt_of(request, charge_id, payment_id)
    patient = _patients(request, [charge.patient_id]).get(charge.patient_id)
    subject = f"{finance_label(payment.method, 'method')} · {brl(payment.amount)}"
    if patient is not None:
        subject = f"{patient.display_name} · {subject}"
    if receipt is not None and not receipt.voided:
        message = gettext(
            "O recibo %(number)s é anulado e o pagamento estornado, com o mesmo motivo, de uma vez. O valor volta "
            "a ficar em aberto na conta e sai do caixa em que foi recebido; o recibo e o pagamento continuam "
            "guardados, marcados."
        ) % {"number": receipt.number}
    else:
        message = gettext("O valor volta a ficar em aberto na conta e sai do caixa em que foi recebido.")
    return Confirmation(
        title=gettext("Estornar o pagamento"),
        eyebrow=gettext("Conta a receber %(code)s") % {"code": charge.code},
        subject=subject,
        message=message,
        submit_label=gettext("Estornar o pagamento"),
        cancel_url=reverse("med_finance:charge", args=(organization_id, charge_id)),
        hidden={"revision": payment.revision, "charge": charge_id},
        reason_label=gettext("Motivo do estorno"),
        reason_required=True,
        template=CONFIRM_TEMPLATE,
    )


@clinic_page()
@confirmation_step(_describe_reverse)
@require_POST
def payment_reverse(request: HttpRequest, organization_id: UUID, payment_id: UUID) -> HttpResponse:
    """Reverse a payment from its line on the charge (#214): its receipt is voided in the same step."""
    form = finance_forms.ReasonForm(request.POST, limit=200)
    charge_id = _uuid(request.POST.get("charge", ""))
    if not form.is_valid():
        confirmation = _describe_reverse(request, organization_id, payment_id)
        return confirmation_page(request, confirmation, error=form.error(), status=400)
    _run(
        request,
        lambda: _service().reverse_payment(
            actor=request.user,
            payment_id=payment_id,
            reason=form.cleaned_data["reason"],
            expected_revision=_revision(request),
            void_receipt=True,
        ),
        gettext("Pagamento estornado."),
    )
    return redirect("med_finance:charge", organization_id, charge_id)


@clinic_page()
def charge_write_off(request: HttpRequest, organization_id: UUID, charge_id: UUID) -> HttpResponse:
    """ "Baixar o saldo" on its own page (#468): how much will not be received and why; saved, back to the charge."""
    from .templatetags.med_finance_format import brl

    try:
        detail = _service().charge(actor=request.user, charge_id=charge_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    charge = detail.charge
    if not detail.writable:
        raise Http404
    if charge.status not in ("open", "partially_paid"):
        messages.info(request, gettext("Esta conta não tem saldo a baixar."))
        return redirect("med_finance:charge", organization_id, charge_id)
    form = finance_forms.WriteOffForm(
        request.POST if request.method == "POST" else None,
        initial={"amount": f"{charge.balance // 100},{charge.balance % 100:02d}"},
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid() and _form_run(
            form,
            lambda: _service().write_off_charge(
                actor=request.user,
                charge_id=charge_id,
                amount=form.cleaned_data["amount"],
                reason=form.cleaned_data["reason"],
                expected_revision=_revision(request),
                idempotency_key=_key(request),
            ),
        ):
            messages.success(
                request, gettext("Baixa de %(amount)s registrada.") % {"amount": brl(form.cleaned_data["amount"])}
            )
            return redirect("med_finance:charge", organization_id, charge_id)
    return render(
        request,
        "med_finance/charge_write_off.html",
        _context(
            organization_id,
            charge=charge,
            patient=_patients(request, [charge.patient_id]).get(charge.patient_id),
            form=form,
            # A refused page keeps the revision it was opened with: changed since, it is refused again.
            revision=_revision(request) if request.method == "POST" else charge.revision,
            idempotency_key=(request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex,
        ),
        status=status,
    )


def _describe_write_off_reverse(request: HttpRequest, organization_id: UUID, write_off_id: UUID) -> Confirmation:
    from django.urls import reverse

    from .templatetags.med_finance_format import brl

    charge_id = _uuid(request.GET.get("charge") or request.POST.get("charge", ""))
    try:
        charge = _service().charge(actor=request.user, charge_id=charge_id).charge
        write_offs = _service().write_offs(actor=request.user, charge_id=charge_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    row = next((item for item in write_offs if item.sysid == write_off_id), None)
    if row is None or row.status != "registered":
        raise Http404
    patient = _patients(request, [charge.patient_id]).get(charge.patient_id)
    return Confirmation(
        title=gettext("Estornar a baixa"),
        eyebrow=gettext("Conta a receber %(code)s") % {"code": charge.code},
        subject=f"{patient.display_name} · {brl(row.amount)}" if patient else brl(row.amount),
        message=gettext("O valor volta a ficar em aberto na conta. A baixa continua guardada, marcada como estornada."),
        submit_label=gettext("Estornar a baixa"),
        cancel_url=reverse("med_finance:charge", args=(organization_id, charge_id)),
        hidden={"revision": row.revision, "charge": charge_id},
        reason_label=gettext("Motivo do estorno"),
        reason_required=True,
        template=CONFIRM_TEMPLATE,
    )


@clinic_page()
@confirmation_step(_describe_write_off_reverse)
@require_POST
def write_off_reverse(request: HttpRequest, organization_id: UUID, write_off_id: UUID) -> HttpResponse:
    """Reverse a write-off from its line on the charge (#468)."""
    form = finance_forms.ReasonForm(request.POST, limit=200)
    charge_id = _uuid(request.POST.get("charge", ""))
    if not form.is_valid():
        confirmation = _describe_write_off_reverse(request, organization_id, write_off_id)
        return confirmation_page(request, confirmation, error=form.error(), status=400)
    _run(
        request,
        lambda: _service().reverse_write_off(
            actor=request.user,
            write_off_id=write_off_id,
            reason=form.cleaned_data["reason"],
            expected_revision=_revision(request),
        ),
        gettext("Baixa estornada."),
    )
    return redirect("med_finance:charge", organization_id, charge_id)


# Where "Cancelar" of the confirmation of "Receber" goes back to: a name, never an address the page was given.
COLLECT_BACK = ("appointment", "desk", "new")


def _collect_back(request: HttpRequest, organization_id: UUID, billing: Any) -> str:
    from django.urls import reverse
    from django.utils.http import urlencode

    back = request.POST.get("back", "")
    if back == "desk":
        return reverse("med_finance:desk", args=(organization_id,))
    if back == "new":
        return (
            f"{reverse('med_finance:charge_new', args=(organization_id,))}?{urlencode({'patient': billing.patient_id})}"
        )
    return reverse("med_scheduling:appointment", args=(organization_id, billing.appointment.appointment_id))


@require_POST
@clinic_page()
def collect(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """ "Receber" of an appointment (a POST since #131), in two steps (#213): what it bills, then the charge.

    The first POST shows the item and the price the charge will have and creates nothing; the
    confirmation creates the charge linked to the appointment and says "Conta a receber criada.". An
    appointment with a live charge goes straight to it. A GET answers 405 and creates nothing.
    """
    from .templatetags.med_finance_format import brl

    try:
        billing = _service().appointment_billing(actor=request.user, appointment_id=appointment_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if billing.charge_id is not None:
        messages.info(request, gettext("Esta consulta já tem a conta %(code)s.") % {"code": billing.charge_code})
        return redirect("med_finance:charge", organization_id, billing.charge_id)
    back = _collect_back(request, organization_id, billing)
    if request.POST.get("confirmed") != "1":
        if billing.amount is None:
            message = gettext(
                "O código de cobrança %(code)s não tem preço ativo na tabela: inclua ou reative o item em "
                "Configurações › Financeiro › Tabela de preços."
            ) % {"code": billing.billing_code}
            messages.error(request, message)
            return redirect(back)
        appointment = billing.appointment
        patient = _patients(request, [billing.patient_id]).get(billing.patient_id)
        confirmation = Confirmation(
            title=gettext("Criar a conta da consulta"),
            eyebrow=appointment.code,
            subject=patient.display_name if patient else "",
            message=gettext(
                "A conta sai com 1x %(item)s, %(amount)s, ligada à consulta %(appointment)s. "
                "Depois de criada, você recebe nela."
            )
            % {"item": billing.description, "amount": brl(billing.amount), "appointment": appointment.code},
            submit_label=gettext("Criar a conta"),
            cancel_url=back,
            hidden={"confirmed": "1", "back": request.POST.get("back", "")},
        )
        return confirmation_page(request, confirmation)
    try:
        with transaction.atomic():
            detail = _service().charge_for_appointment(
                actor=request.user, appointment_id=appointment_id, idempotency_key=f"collect-{appointment_id}"
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        messages.error(request, _errors(error))
        return redirect(back)
    except Conflict as error:
        messages.error(request, conflict_text(error))
        return redirect(back)
    messages.success(request, gettext("Conta a receber criada."))
    return redirect("med_finance:charge", organization_id, detail.charge.sysid)


# ------------------------------------------------------------------------------------ receipts


def _receipt(request: HttpRequest, receipt_id: UUID) -> Any:
    try:
        return _service().receipt(actor=request.user, receipt_id=receipt_id)
    except (NotFound, Forbidden):
        raise Http404 from None


@clinic_page()
def receipt_view(request: HttpRequest, organization_id: UUID, receipt_id: UUID) -> HttpResponse:
    receipt = _receipt(request, receipt_id)
    panels = _panels(request, organization_id, RECEIPT_PANELS, receipt_id=receipt.sysid)
    return render(
        request,
        "med_finance/receipt.html",
        _context(
            organization_id,
            receipt=receipt,
            reason_form=finance_forms.ReasonForm(),
            idempotency_key=uuid.uuid4().hex,
            panels=panels,
        ),
    )


def _practice(request: HttpRequest) -> Any:
    """The clinic's identification for the printed receipt (address and phone), when the actor reads it."""
    from applications.med_scheduling.service_api import SchedulingService

    try:
        return SchedulingService().practice(actor=request.user)
    except (NotFound, Forbidden):
        return None


# The receipts issued in this browser session and not printed yet: their first print is the original (#215).
ISSUED_KEY = "med_finance.issued_receipts"


def _mark_issued(request: HttpRequest, receipt_id: UUID) -> None:
    issued = [item for item in request.session.get(ISSUED_KEY, []) if item != str(receipt_id)][-19:]
    request.session[ISSUED_KEY] = [*issued, str(receipt_id)]


def _first_print(request: HttpRequest, receipt_id: UUID) -> bool:
    """Whether this print is the original: the first one, by who issued it, in the session it was issued."""
    issued = request.session.get(ISSUED_KEY, [])
    if str(receipt_id) not in issued:
        return False
    request.session[ISSUED_KEY] = [item for item in issued if item != str(receipt_id)]
    return True


@clinic_page()
def receipt_print(request: HttpRequest, organization_id: UUID, receipt_id: UUID) -> HttpResponse:
    """The receipt to print: the first print after issuing it is the original; any other is the "2ª via" (#215)."""
    from django.utils import timezone

    receipt = _receipt(request, receipt_id)
    original = _first_print(request, receipt.sysid)
    return render(
        request,
        "med_finance/receipt_print.html",
        _context(
            organization_id,
            receipt=receipt,
            # A receipt issued before the details (0.5.0) has no photograph of the address: today's one.
            practice=None if receipt.issuer_address else _practice(request),
            second_copy=not original,
            printed_at=timezone.now(),
        ),
    )


@clinic_page()
def receipts_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The receipts, newest first; the search by number, patient or period goes by POST (#215)."""
    import re

    if not _service().desks(actor=request.user):
        raise Http404
    form = finance_forms.ReceiptSearchForm(request.POST if request.method == "POST" else None)
    query, searched = "", {}
    valid = True
    if form.is_bound:
        valid = form.is_valid()
        if valid:
            query = form.cleaned_data["q"]
            searched = {"start": form.cleaned_data["issued_from"], "end": form.cleaned_data["issued_to"]}
            found = re.fullmatch(RECEIPT_NUMBER, query) if query else None
            if found:
                searched["number"] = f"{found.group(1)}/{found.group(2).zfill(6)}"
            elif query:
                searched["patient_ids"] = _search_patients(request, query)
    try:
        page = _service().receipts(actor=request.user, page_size=50, **searched)
    except InvalidInput:
        raise Http404 from None
    names = _patients(request, [item.patient_id for item in page.items if item.patient_id])
    return render(
        request,
        "med_finance/receipts.html",
        _context(
            organization_id,
            form=form,
            searched=form.is_bound,
            more_found=bool(page.next_cursor),
            rows=[{"receipt": item, "patient": names.get(item.patient_id)} for item in page.items],
        ),
        status=200 if valid else 400,
    )


def _describe_void(request: HttpRequest, organization_id: UUID, receipt_id: UUID) -> Confirmation:
    from django.urls import reverse

    receipt = _receipt(request, receipt_id)
    if receipt.voided:
        raise Http404
    return Confirmation(
        title=gettext("Anular o recibo"),
        eyebrow=gettext("Recibo %(number)s") % {"number": receipt.number},
        message=gettext(
            "O recibo continua guardado, marcado como anulado, e o número não volta. "
            "Depois de anulado, o pagamento pode ser estornado."
        ),
        submit_label=gettext("Anular o recibo"),
        cancel_url=reverse("med_finance:receipt", args=(organization_id, receipt_id)),
        hidden={"idempotency_key": uuid.uuid4().hex},
        reason_label=gettext("Motivo da anulação"),
        reason_required=True,
    )


@clinic_page()
@confirmation_step(_describe_void)
@require_POST
def receipt_void(request: HttpRequest, organization_id: UUID, receipt_id: UUID) -> HttpResponse:
    form = finance_forms.ReasonForm(request.POST, limit=300)
    if not form.is_valid():
        confirmation = _describe_void(request, organization_id, receipt_id)
        return confirmation_page(request, confirmation, error=form.error(), status=400)
    _run(
        request,
        lambda: _service().void_receipt(
            actor=request.user,
            receipt_id=receipt_id,
            reason=form.cleaned_data["reason"],
            idempotency_key=_key(request),
        ),
        gettext("Recibo anulado."),
    )
    return redirect("med_finance:receipt", organization_id, receipt_id)


# ------------------------------------------------------------------------------------ Configurações › Financeiro


def _settings_page(
    request: HttpRequest, organization_id: UUID, template: str, section: str, *, status: int = 200, **values: Any
) -> HttpResponse:
    """A page of Configurações › Financeiro (#239): the settings menu on the side and the tabs of the app.

    The tab "Caixas" shows only to who manages the access, the one who opens it; ``section`` marks the tab.
    """
    return render(
        request,
        template,
        _context(organization_id, settings_section=section, manages_desks=_manages_access(request), **values),
        status=status,
    )


@require_GET
@clinic_page()
def settings_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Configurações › Financeiro (#239): the app's one screen in Configurações › Apps.

    The core guards this route with ``apps.manage`` (the screen of the manifest), so it only leads to
    the first tab the person opens; each tab keeps its own authorization and the app's activation.
    """
    if _manages_access(request):
        return redirect("med_finance:settings_desks", organization_id)
    return redirect("med_finance:settings_prices", organization_id)


def _writable_prices(request: HttpRequest) -> bool:
    """Whether the actor changes the default price list; 404 when no list is readable at all."""
    try:
        lists = _service().price_lists(actor=request.user)
    except (NotFound, Forbidden):
        raise Http404 from None
    return bool(lists and lists[0].writable)


@require_GET
@clinic_page()
def settings_prices(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Tabela de preços: the items with today's price and the scheduled one; "Novo item" for who changes it."""
    writable = _writable_prices(request)
    try:
        items = _service().price_items(actor=request.user, active_only=False)
    except (NotFound, Forbidden):
        raise Http404 from None
    return _settings_page(
        request, organization_id, "med_finance/settings_prices.html", "prices", items=items, writable=writable
    )


@clinic_page()
def settings_price_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """ "Novo item" of the price list on its own page (#239); saved, back to the list. Who only reads: 404."""
    if not _writable_prices(request):
        raise Http404
    form = finance_forms.PriceForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().add_price_item(
                        actor=request.user,
                        code=form.cleaned_data["code"],
                        description=form.cleaned_data["description"],
                        amount=form.cleaned_data["amount"],
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                finance_forms.apply_service_errors(form, error)
            except Conflict as error:
                # The repeated code is told on its field, with the code (#212).
                form.add_error("code" if error.code == "duplicate_code" else None, conflict_text(error))
            else:
                messages.success(request, gettext("Item incluído."))
                return redirect("med_finance:settings_prices", organization_id)
    return _settings_page(
        request,
        organization_id,
        "med_finance/settings_price_new.html",
        "prices",
        status=status,
        form=form,
        idempotency_key=(request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex,
    )


def _price_item(request: HttpRequest, item_id: UUID, *, write: bool = False) -> Any:
    """The item and whether the actor changes its price list; 404 when unreadable, or not writable with ``write``."""
    try:
        item = _service().price_item(actor=request.user, item_id=item_id)
        lists = _service().price_lists(actor=request.user)
    except (NotFound, Forbidden):
        raise Http404 from None
    writable = any(row.writable for row in lists if row.sysid == item.price_list_id)
    if write and not writable:
        raise Http404
    return item, writable


@require_GET
@clinic_page()
def settings_price(request: HttpRequest, organization_id: UUID, item_id: UUID) -> HttpResponse:
    """One item of the price list (#212): its prices over time and, for who changes the list, "Alterar preço"."""
    from django.utils import timezone

    item, writable = _price_item(request, item_id)
    try:
        history = _service().price_history(actor=request.user, item_id=item_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return _settings_page(
        request,
        organization_id,
        "med_finance/settings_price.html",
        "prices",
        item=item,
        history=history,
        writable=writable,
        today=timezone.localdate(),
    )


@clinic_page()
def settings_price_change(request: HttpRequest, organization_id: UUID, item_id: UUID) -> HttpResponse:
    """ "Alterar preço" on its own page (#212, #239): the new price from a day on; saved, back to the item's history.

    Who only reads the price list receives 404, on the page and on the post.
    """
    from django.utils import timezone

    from .templatetags.med_finance_format import brl

    item, _writable = _price_item(request, item_id, write=True)
    form = finance_forms.PriceChangeForm(
        request.POST if request.method == "POST" else None, initial={"valid_from": timezone.localdate()}
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid() and _form_run(
            form,
            lambda: _service().change_price(
                actor=request.user,
                item_id=item_id,
                amount=form.cleaned_data["amount"],
                valid_from=form.cleaned_data["valid_from"],
                idempotency_key=_key(request),
            ),
        ):
            day = form.cleaned_data["valid_from"]
            values = {"amount": brl(form.cleaned_data["amount"]), "day": day.strftime("%d/%m/%Y")}
            if day > timezone.localdate():
                messages.success(request, gettext("Preço de %(amount)s agendado a partir de %(day)s.") % values)
            else:
                messages.success(request, gettext("Preço alterado para %(amount)s a partir de %(day)s.") % values)
            return redirect("med_finance:settings_price", organization_id, item_id)
    return _settings_page(
        request,
        organization_id,
        "med_finance/settings_price_change.html",
        "prices",
        status=status,
        item=item,
        form=form,
        idempotency_key=(request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex,
    )


# The confirmations of Configurações › Financeiro (#239): the finance card, with the settings menu and the tabs.
SETTINGS_CONFIRM_TEMPLATE = "med_finance/settings_confirm.html"


def _price_confirmation(request: HttpRequest, organization_id: UUID, item_id: UUID, *, active: bool) -> Any:
    """The item to deactivate (``active``) or reactivate, and the parts of its confirmation; 404 otherwise."""
    from django.urls import reverse

    from .templatetags.med_finance_format import brl

    item, _writable = _price_item(request, item_id, write=True)
    if item.is_active != active:
        raise Http404
    return {
        "subject": f"{item.code} · {item.description} · {brl(item.amount)}",
        "cancel_url": reverse("med_finance:settings_prices", args=(organization_id,)),
        "hidden": {"revision": item.revision},
        "template": SETTINGS_CONFIRM_TEMPLATE,
        "context": {
            "organization_id": organization_id,
            "settings_section": "prices",
            "manages_desks": _manages_access(request),
        },
    }


def _describe_price_deactivate(request: HttpRequest, organization_id: UUID, item_id: UUID) -> Confirmation:
    return Confirmation(
        title=gettext("Desativar o item"),
        message=gettext(
            "O item deixa de entrar em contas novas. As contas que já o têm não mudam. "
            "O código continua do item: para voltar a cobrá-lo, reative-o."
        ),
        submit_label=gettext("Desativar o item"),
        **_price_confirmation(request, organization_id, item_id, active=True),
    )


@clinic_page()
@confirmation_step(_describe_price_deactivate)
@require_POST
def settings_price_deactivate(request: HttpRequest, organization_id: UUID, item_id: UUID) -> HttpResponse:
    _describe_price_deactivate(request, organization_id, item_id)
    _run(
        request,
        lambda: _service().update_price_item(
            actor=request.user, item_id=item_id, changes=(("is_active", False),), expected_revision=_revision(request)
        ),
        gettext("Item desativado."),
    )
    return redirect("med_finance:settings_prices", organization_id)


def _describe_price_reactivate(request: HttpRequest, organization_id: UUID, item_id: UUID) -> Confirmation:
    return Confirmation(
        title=gettext("Reativar o item"),
        message=gettext(
            "O item volta a entrar em contas novas, com o preço que vale hoje. Para mudar o valor, use "
            "“Alterar preço” depois."
        ),
        submit_label=gettext("Reativar o item"),
        **_price_confirmation(request, organization_id, item_id, active=False),
    )


@clinic_page()
@confirmation_step(_describe_price_reactivate)
@require_POST
def settings_price_reactivate(request: HttpRequest, organization_id: UUID, item_id: UUID) -> HttpResponse:
    """Bring a deactivated item back to new charges (#212): its code was never freed."""
    _describe_price_reactivate(request, organization_id, item_id)
    _run(
        request,
        lambda: _service().update_price_item(
            actor=request.user, item_id=item_id, changes=(("is_active", True),), expected_revision=_revision(request)
        ),
        gettext("Item reativado."),
    )
    return redirect("med_finance:settings_prices", organization_id)


# ------------------------------------------------------------------------------------ patient, setup


@clinic_page()
def patient_section(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The "Financeiro" tab of the patient page."""
    from django.urls import NoReverseMatch, reverse
    from django.utils.http import urlencode

    if not _service().desks(actor=request.user):
        raise Http404
    try:
        patient = PatientService().header(actor=request.user, patient_id=patient_id)
        tabs = PatientService().page_tabs(actor=request.user, patient_id=patient_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    navigation = []
    for tab in tabs:
        try:
            url = reverse(tab.url_name, args=(organization_id, patient_id))
        except NoReverseMatch:
            continue
        navigation.append(
            {"label": tab.label, "icon": tab.icon, "url": url, "current": tab.code == "med_finance.account"}
        )
    # The patient header is the one of med_patients (#136); this tab adds its main action.
    new_charge = f"{reverse('med_finance:charge_new', args=(organization_id,))}?{urlencode({'patient': patient.sysid})}"
    return render(
        request,
        "med_finance/patient_section.html",
        _context(
            organization_id,
            patient=patient,
            patient_header=patient,
            header_actions=[
                {"label": gettext("Nova conta a receber"), "url": new_charge, "primary": True, "action_icon": "plus"}
            ],
            tabs=navigation,
            charges=_service().charges(actor=request.user, patient_id=patient_id, page_size=100).items,
            balance=_service().patient_balance(actor=request.user, patient_id=patient_id),
        ),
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


def _setup_flow(request: HttpRequest, code: str) -> Any:
    """The clinic setup assistant at the step ``code`` (#242); 404 for who does not manage the access."""
    try:
        return PatientService().setup_flow(actor=request.user, current=code)
    except Forbidden:
        raise Http404 from None


@clinic_page()
def setup_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Caixa" of the clinic setup assistant (#242): the cash desk, the price list and who uses them."""
    from skeleton.service_api.organizations import OrganizationService

    flow = _setup_flow(request, "med_finance.desk")
    if flow.blocked and flow.pending is not None:
        messages.info(request, gettext("Conclua primeiro o passo “%(step)s”.") % {"step": flow.pending.label})
        return redirect(flow.pending.url_name, organization_id)
    desks = _service().managed_desks(actor=request.user)
    if desks:
        return render(request, "med_finance/setup.html", _context(organization_id, setup_flow=flow, desk=desks[0]))
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = finance_forms.SetupForm(
        request.POST or None, groups=groups, initial=_profile_initial(request, finance_forms.SetupForm)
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
                        desk_name=values["desk_name"],
                        price_list_name=values["price_list_name"],
                        writer_group_ids=tuple(UUID(value) for value in values["writer_groups"]),
                        reader_group_ids=tuple(UUID(value) for value in values["reader_groups"]),
                        price_manager_group_ids=tuple(UUID(value) for value in values["price_manager_groups"]),
                        idempotency_key=f"page-setup-{organization_id}",
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                finance_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Caixa criado."))
                return redirect("med_patients:clinic_setup", organization_id)
    return render(
        request,
        "med_finance/setup.html",
        _context(organization_id, setup_flow=flow, desk=None, form=form),
        status=status,
    )


@clinic_page()
def setup_prices_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Preços" of the clinic setup assistant (#242): one amount per billing code still without a price.

    The codes are those of the active private appointment types of the agenda, read by its service;
    once each one has an active item in the default price list, the step is done and the page says so.
    """
    from .integration import unpriced_codes

    flow = _setup_flow(request, "med_finance.prices")
    if flow.blocked and flow.pending is not None:
        messages.info(request, gettext("Conclua primeiro o passo “%(step)s”.") % {"step": flow.pending.label})
        return redirect(flow.pending.url_name, organization_id)
    codes = unpriced_codes(actor=request.user)
    if not codes:
        return render(request, "med_finance/setup_prices.html", _context(organization_id, setup_flow=flow))
    form = finance_forms.SetupPricesForm(request.POST or None, codes=codes)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    for name, (code, label) in form.priced():
                        _service().add_price_item(
                            actor=request.user,
                            code=code,
                            description=label,
                            amount=form.cleaned_data[name],
                            idempotency_key=f"setup-price-{organization_id}-{code}"[:150],
                        )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                finance_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Preços incluídos na tabela."))
                return redirect("med_patients:clinic_setup", organization_id)
    return render(
        request,
        "med_finance/setup_prices.html",
        _context(organization_id, setup_flow=flow, form=form),
        status=status,
    )


def _grantees(request: HttpRequest, table_key: str, record_id: UUID) -> tuple[list[str], list[str]]:
    """Who changes and who only reads a record, by name: groups, people and roles (#219)."""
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


def _managed_desks(request: HttpRequest) -> Any:
    """The desks of the organization for who manages the access (#219); 404 for anyone else."""
    try:
        return _service().managed_desks(actor=request.user)
    except Forbidden:
        raise Http404 from None


@never_cache
@require_GET
@clinic_page()
def settings_desks(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Caixas (#219, #239): the desks and price lists that exist, who receives, who only reads, and "Renomear".

    Only who manages the access (``managed_desks``); without a desk yet, the first form of the setup.
    """
    desks = _managed_desks(request)
    if not desks:
        return redirect("med_finance:setup", organization_id)
    lists = {item.sysid: item for item in _service().price_lists(actor=request.user)}
    desk_rows = []
    for desk in desks:
        writers, readers = _grantees(request, "med_finance.cashdesk", desk.sysid)
        price_list = lists.get(desk.price_list_id)
        desk_rows.append(
            {"desk": desk, "writers": writers, "readers": readers, "price_list": price_list.name if price_list else ""}
        )
    list_rows = [
        {"price_list": item, "writers": _grantees(request, "med_finance.pricelist", item.sysid)[0]}
        for item in lists.values()
    ]
    return _settings_page(
        request, organization_id, "med_finance/settings_desks.html", "desks", desks=desk_rows, price_lists=list_rows
    )


@require_POST
@clinic_page()
def settings_desk_write_offs(request: HttpRequest, organization_id: UUID, desk_id: UUID) -> HttpResponse:
    """Give a desk set up before 0.31.0 the book account of the write-offs (#468); back to Caixas."""
    if desk_id not in {desk.sysid for desk in _managed_desks(request)}:
        raise Http404
    _run(
        request,
        lambda: _service().enable_write_offs(actor=request.user, desk_id=desk_id),
        gettext("O caixa já pode baixar o saldo de contas."),
    )
    return redirect("med_finance:settings_desks", organization_id)


@never_cache
@clinic_page()
def settings_desk(request: HttpRequest, organization_id: UUID, desk_id: UUID) -> HttpResponse:
    """ "Renomear" a desk on its own page (#239), with its revision as CAS; saved, back to the desks."""
    desk = next((item for item in _managed_desks(request) if item.sysid == desk_id), None)
    if desk is None or not desk.writable:
        raise Http404
    form = finance_forms.DeskNameForm(request.POST if request.method == "POST" else None, initial={"name": desk.name})
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid() and _form_run(
            form,
            lambda: _service().rename_desk(
                actor=request.user,
                desk_id=desk_id,
                name=form.cleaned_data["name"],
                expected_revision=_posted_revision(request),
            ),
        ):
            messages.success(request, gettext("Caixa renomeado."))
            return redirect("med_finance:settings_desks", organization_id)
    return _settings_page(
        request,
        organization_id,
        "med_finance/settings_desk.html",
        "desks",
        status=status,
        desk=desk,
        form=form,
        # The revision the page was opened with: a refused post keeps it, so a stale one stays stale.
        expected_revision=request.POST.get("expected_revision") or desk.revision,
    )


def _posted_revision(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("expected_revision") or "")
    except ValueError:
        return 0


# ------------------------------------------------------------------------------------ reports


@clinic_page()
def daily_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """One day of the desks, with the day before and the day after (#132); printed without the navigation."""
    from datetime import timedelta

    from django.utils import timezone

    day = _query_date(request, "date") or timezone.localdate()
    if not _service().desks(actor=request.user):
        raise Http404
    summary = _service().daily_summary(actor=request.user, date=day)
    return render(
        request,
        "med_finance/daily.html",
        _context(
            organization_id,
            summary=summary,
            previous_day=day - timedelta(days=1),
            next_day=day + timedelta(days=1),
            today=timezone.localdate(),
        ),
    )


def _month(day: Any, back: int = 0) -> tuple[Any, Any]:
    """The first and the last day of the month of ``day``, ``back`` months before."""
    from datetime import timedelta

    first = day.replace(day=1)
    for _step in range(back):
        first = (first - timedelta(days=1)).replace(day=1)
    following = (first + timedelta(days=32)).replace(day=1)
    return first, following - timedelta(days=1)


def _report_period(request: HttpRequest) -> tuple[Any, Any, Any]:
    """The form of the period and its dates (this month when none is asked); dates only in the query string."""
    from django.utils import timezone

    this_month = _month(timezone.localdate())
    if not request.GET:
        form = finance_forms.ReportPeriodForm(initial={"start": this_month[0], "end": this_month[1]}, auto_id="%s")
        return form, *this_month
    form = finance_forms.ReportPeriodForm(request.GET, auto_id="%s")
    if not form.is_valid():
        return form, None, None
    return form, form.cleaned_data["start"], form.cleaned_data["end"]


def _receipts_report(request: HttpRequest, start: Any, end: Any) -> Any:
    """The receipts report by the service; 404 for who reads no cash desk (#216)."""
    if not _service().desks(actor=request.user):
        raise Http404
    try:
        return _service().receipts_report(actor=request.user, start=start, end=end)
    except (NotFound, Forbidden):
        raise Http404 from None


@clinic_page()
def receipts_report_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The receipts of a period (#216): gross, reversed and net, by method, professional and kind, and the lines.

    The period travels in the query string (dates only); this month without one. Who reads a cash
    desk opens it, as the daily summary: the reception and the finance team in the default setup.
    """
    from django.utils import timezone
    from django.utils.http import urlencode

    if not _service().desks(actor=request.user):
        raise Http404
    form, start, end = _report_period(request)
    report = _receipts_report(request, start, end) if start is not None else None
    today = timezone.localdate()
    shortcuts = []
    for label, (first, last) in (
        (gettext("Este mês"), _month(today)),
        (gettext("Mês passado"), _month(today, back=1)),
    ):
        shortcuts.append(
            {
                "label": label,
                "query": urlencode({"start": first.isoformat(), "end": last.isoformat()}),
                "current": report is not None and (report.start, report.end) == (first, last),
            }
        )
    query = urlencode({"start": start.isoformat(), "end": end.isoformat()}) if report is not None else ""
    return render(
        request,
        "med_finance/receipts_report.html",
        _context(organization_id, form=form, report=report, shortcuts=shortcuts, query=query),
        status=200 if report is not None else 400,
    )


# The columns of the CSV of the receipts report (#216): the charge's code, never the patient.
CSV_COLUMNS = (
    gettext_lazy("Data"),
    gettext_lazy("Hora"),
    gettext_lazy("Conta"),
    gettext_lazy("Forma de pagamento"),
    gettext_lazy("Situação"),
    gettext_lazy("Profissional"),
    gettext_lazy("Tipo de atendimento"),
    gettext_lazy("Valor"),
)
# A cell starting with one of these is read as a formula by a spreadsheet: it goes with a quote before.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> str:
    text = str(value)
    return "'" + text if text.startswith(FORMULA_START) else text


def _reais(amount: int) -> str:
    """Centavos as the number a Brazilian spreadsheet reads: "1234,56", with no sign of the currency."""
    sign = "-" if amount < 0 else ""
    return f"{sign}{abs(amount) // 100},{abs(amount) % 100:02d}"


@clinic_page()
def receipts_report_csv(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The receipts report as CSV (#216): the same lines and totals as the page, no patient data.

    Separated by semicolons, amounts with a decimal comma, UTF-8 with the mark a spreadsheet looks for.
    The name of the file has the period only. A wrong period answers 400, as the page.
    """
    import csv
    import io

    from django.utils import timezone

    from .templatetags.med_finance_format import finance_label

    if not _service().desks(actor=request.user):
        raise Http404
    form, start, end = _report_period(request)
    if start is None:
        return receipts_report_view(request, organization_id=organization_id)
    report = _receipts_report(request, start, end)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([str(column) for column in CSV_COLUMNS])
    for line in report.lines:
        local = timezone.localtime(line.received_at)
        writer.writerow(
            [
                local.strftime("%d/%m/%Y"),
                local.strftime("%H:%M"),
                _cell(line.charge_code),
                finance_label(line.method, "method"),
                finance_label(line.status, "payment_status"),
                _cell(line.professional),
                _cell(line.kind),
                _reais(line.amount),
            ]
        )
    writer.writerow([])
    for label, amount in (
        (gettext("Recebido (bruto)"), report.gross),
        (gettext("Estornado"), report.reversed),
        (gettext("Líquido"), report.net),
    ):
        writer.writerow([label, _reais(amount)])
    for title, rows in (
        (
            gettext("Por forma de pagamento"),
            [(finance_label(item.method, "method"), item) for item in report.by_method],
        ),
        (gettext("Por profissional"), [(_cell(item.label), item) for item in report.by_professional]),
        (gettext("Por tipo de atendimento"), [(_cell(item.label), item) for item in report.by_kind]),
    ):
        writer.writerow([])
        writer.writerow([title, gettext("Pagamentos"), gettext("Líquido")])
        for label, item in rows:
            writer.writerow([label, item.count, _reais(item.amount)])
    writer.writerow([])
    writer.writerow([gettext("Contas emitidas"), report.charges_issued, _reais(report.charged)])
    writer.writerow([gettext("Contas canceladas"), report.cancelled, _reais(report.cancelled_total)])
    if report.truncated:
        writer.writerow([])
        writer.writerow([gettext("Linhas limitadas às primeiras; os totais contam todos os pagamentos.")])
    response = HttpResponse("\ufeff" + buffer.getvalue(), content_type="text/csv; charset=utf-8")
    # Only the period in the name of the file: no patient, no professional (AGENTS.md).
    response["Content-Disposition"] = f'attachment; filename="recebimentos-{start.isoformat()}-a-{end.isoformat()}.csv"'
    return response


@clinic_page()
def receivables_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The receivables by days overdue; each bucket links to its charges on the charges page (#132)."""
    if not _service().desks(actor=request.user):
        raise Http404
    report = _service().receivables(actor=request.user)
    buckets = [
        {
            "bucket": item,
            "query": _charges_query(status=OUTSTANDING, due_from=item.due_from, due_to=item.due_to),
        }
        for item in report.buckets
    ]
    return render(request, "med_finance/receivables.html", _context(organization_id, report=report, buckets=buckets))
