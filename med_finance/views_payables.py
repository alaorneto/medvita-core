"""Pages of the accounts payable (#230-#234): every read and write goes through FinanceService.

The wallet is a container of its own: who does not read it gets 404 on every page here, as on a
charge of a desk it does not read. Searches of suppliers go by POST (a name or a document never
lands in the URL); filters of the bills list travel in the query string with dates, status and
category only.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.translation import gettext, gettext_lazy, ngettext
from django.views.decorators.http import require_GET, require_POST

from applications.med_patients.service_api import clinic_page
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.confirm import Confirmation, confirmation_step

from . import forms as finance_forms
from .models import Bill
from .service_api import FinanceService
from .views import (
    CONFIRM_TEMPLATE,
    _cell,
    _context,
    _errors,
    _key,
    _month,
    _people,
    _profile_initial,
    _reais,
    _report_period,
    _revision,
    _search_term,
    _setup_flow,
    confirmation_page,
)
from .views import conflict_text as charge_conflict_text

OUTSTANDING = "outstanding"
BILL_CODE = r"[Pp]?\d{1,8}"
ATTACHMENT_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png")


# The refusals of the bills, in their words; the rest (revision, ledger) as on the charges.
PAYABLE_CONFLICTS = {
    "already_set_up": gettext_lazy("As contas a pagar já foram configuradas nesta organização."),
    "cancelled": gettext_lazy("A conta a pagar está cancelada."),
    "ended": gettext_lazy("A recorrência está encerrada."),
    "has_payments": gettext_lazy("Estorne os pagamentos antes de cancelar a conta a pagar."),
    "insufficient_cash": gettext_lazy("O pagamento é maior que o dinheiro esperado no caixa."),
    "no_open_session": gettext_lazy("Abra o caixa antes de pagar em dinheiro."),
    "not_open": gettext_lazy("Só uma conta a pagar em aberto recebe pagamento."),
    "reversed": gettext_lazy("O pagamento já foi estornado."),
    "quota_exceeded": gettext_lazy("O espaço de arquivos da organização acabou."),
}


def conflict_text(error: Conflict) -> str:
    text = PAYABLE_CONFLICTS.get(error.code)
    return str(text) if text is not None else charge_conflict_text(error)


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


def _service() -> FinanceService:
    return FinanceService()


def _wallets(request: HttpRequest) -> Any:
    """The wallets the person reads; 404 for who reads none (the reception, in the default setup)."""
    wallets = _service().wallets(actor=request.user)
    if not wallets:
        raise Http404
    return wallets


def _categories(request: HttpRequest) -> list[tuple[str, str]]:
    return [(item.code, item.label) for item in _service().expense_categories(actor=request.user)]


def _supplier_choices(request: HttpRequest) -> list[tuple[str, str]]:
    return [(str(item.sysid), item.name) for item in _service().suppliers(actor=request.user, active=True)]


def _bills_query(*, status: str = "", due_from: Any = None, due_to: Any = None, category: str = "") -> str:
    values = {"status": status, "due_from": due_from.isoformat() if due_from else "", "category": category}
    values["due_to"] = due_to.isoformat() if due_to else ""
    return urlencode({key: value for key, value in values.items() if value})


# ------------------------------------------------------------------------------------ setup


@clinic_page()
def payables_setup(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Contas a pagar" of the clinic setup assistant (#230, #242): the wallet, the book and who uses it."""
    from skeleton.service_api.organizations import OrganizationService

    flow = _setup_flow(request, "med_finance.payables")
    if flow.blocked and flow.pending is not None:
        messages.info(request, gettext("Conclua primeiro o passo “%(step)s”.") % {"step": flow.pending.label})
        return redirect(flow.pending.url_name, organization_id)
    wallets = _service().wallets(actor=request.user)
    if wallets:
        return render(
            request,
            "med_finance/payables_setup.html",
            _context(organization_id, setup_flow=flow, wallet=wallets[0]),
        )
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = finance_forms.PayablesSetupForm(
        request.POST or None, groups=groups, initial=_profile_initial(request, finance_forms.PayablesSetupForm)
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().setup_payables(
                        actor=request.user,
                        wallet_name=values["wallet_name"],
                        writer_group_ids=tuple(UUID(value) for value in values["writer_groups"]),
                        reader_group_ids=tuple(UUID(value) for value in values["reader_groups"]),
                        idempotency_key=f"page-payables-setup-{organization_id}",
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                finance_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Contas a pagar configuradas."))
                return redirect("med_patients:clinic_setup", organization_id)
    return render(
        request,
        "med_finance/payables_setup.html",
        _context(organization_id, setup_flow=flow, wallet=None, form=form),
        status=status,
    )


# ------------------------------------------------------------------------------------ bills


@clinic_page()
def bills_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The bills to pay, by due date, filtered by status, due dates and category (query string).

    The search by the bill's number goes by POST, as in the charges (#215). Without a wallet, an access
    manager goes to the setup step; anyone else gets 404.
    """
    from skeleton.service_api.access import AccessService

    if not _service().wallets(actor=request.user) and "access.manage" in AccessService().capabilities(
        actor=request.user
    ):
        return redirect("med_finance:payables_setup", organization_id)
    wallets = _wallets(request)
    categories = _categories(request)
    statuses = ((OUTSTANDING, gettext("A pagar (em aberto ou parcial)")), *Bill.Status.choices)
    query = _search_term(request)
    searched: dict[str, Any] = {}
    if query:
        if not re.fullmatch(BILL_CODE, query):
            messages.error(request, gettext("Busque pelo número da conta, como P00000012."))
            return redirect("med_finance:bills", organization_id)
        searched["code"] = "P" + re.sub(r"\D", "", query).zfill(8)
    form = finance_forms.BillsFilterForm(request.GET or None, statuses=statuses, categories=categories, auto_id="%s")
    valid = form.is_valid() if form.is_bound else True
    if not form.is_bound:
        form.cleaned_data = {}
    status = form.value("status") or ""
    due_from, due_to = form.value("due_from"), form.value("due_to")
    category = form.value("category") or ""
    try:
        page = _service().bills(
            actor=request.user,
            status=None if status in ("", OUTSTANDING) else status,
            outstanding=status == OUTSTANDING,
            start=due_from,
            end=due_to,
            category=category,
            cursor=None if query else request.GET.get("cursor") or None,
            page_size=50,
            **searched,
        )
    except InvalidInput:
        raise Http404 from None
    filters = _bills_query(status=status, due_from=due_from, due_to=due_to, category=category)
    next_url = ""
    if page.next_cursor and not query:
        next_url = "?" + "&".join(part for part in (filters, urlencode({"cursor": page.next_cursor})) if part)
    today = timezone.localdate()
    return render(
        request,
        "med_finance/bills.html",
        _context(
            organization_id,
            rows=[_bill_row(bill, today) for bill in page.items],
            stats=_bills_stats(request, today),
            chips=_bills_chips(filters, today),
            page=page,
            filter_form=form,
            filtered=bool(filters) or bool(query) or not valid,
            next_url=next_url,
            query=query,
            writable=any(item.writable for item in wallets),
            pending=_service().pending_recurring_bills(actor=request.user),
            overdue_query=_bills_query(status=OUTSTANDING, due_to=today - timedelta(days=1)),
            week_query=_bills_query(status=OUTSTANDING, due_from=today, due_to=today + timedelta(days=7)),
        ),
        status=200 if valid else 400,
    )


def _bill_row(bill: Any, today: Any) -> dict[str, Any]:
    """A bill of the list with how far its due date is (Core 06b, #323): "Hoje", "Em 3 dias", "Há 2 dias"."""
    days = (bill.due_date - today).days
    if bill.status not in ("open", "partially_paid"):
        when = ""
    elif days == 0:
        when = gettext("Hoje")
    elif days > 0:
        when = ngettext("Em %(count)d dia", "Em %(count)d dias", days) % {"count": days}
    else:
        when = ngettext("Há %(count)d dia", "Há %(count)d dias", -days) % {"count": -days}
    outstanding = bill.status in ("open", "partially_paid")
    return {"bill": bill, "when": when, "due_today": days == 0 and outstanding, "overdue": days < 0 and outstanding}


def _bills_stats(request: HttpRequest, today: Any) -> list[dict[str, Any]]:
    """The three counts over the list (Core 06b, #323): overdue, due in 7 days and paid this month, each a filter."""
    from django.urls import reverse

    from .templatetags.med_finance_format import brl

    report = _service().payables(actor=request.user, as_of=today)
    overdue = [item for item in report.buckets if item.name in ("1-30", "31-60", "61-90", "90+")]
    week = next(item for item in report.buckets if item.name == "next_7")
    month = _service().bill_payments_report(actor=request.user, start=today.replace(day=1), end=today)
    base = reverse("med_finance:bills", args=(request.resolver_match.kwargs["organization_id"],))
    overdue_count = sum(item.count for item in overdue)
    paid_count = len(month.lines)
    return [
        {
            "label": gettext("Vencidas"),
            "value": brl(sum(item.amount for item in overdue)),
            "hint": ngettext("%(count)d conta", "%(count)d contas", overdue_count) % {"count": overdue_count},
            "href": f"{base}?{_bills_query(status=OUTSTANDING, due_to=today - timedelta(days=1))}",
            "key": "overdue",
        },
        {
            "label": gettext("Vencem em 7 dias"),
            "value": brl(week.amount),
            "hint": ngettext("%(count)d conta", "%(count)d contas", week.count) % {"count": week.count},
            "href": f"{base}?{_bills_query(status=OUTSTANDING, due_from=today, due_to=today + timedelta(days=7))}",
            "key": "week",
        },
        {
            "label": gettext("Pagas no mês"),
            "value": brl(month.net),
            "hint": ngettext("%(count)d pagamento", "%(count)d pagamentos", paid_count) % {"count": paid_count},
            "href": "",
            "key": "paid",
        },
    ]


def _bills_chips(filters: str, today: Any) -> list[dict[str, Any]]:
    """The quick filters of the list (Core 06b, #323), each a link that turns itself on or off."""
    options = (
        (gettext("A vencer"), _bills_query(status=OUTSTANDING, due_from=today)),
        (gettext("Vencidas"), _bills_query(status=OUTSTANDING, due_to=today - timedelta(days=1))),
        (gettext("Esta semana"), _bills_query(status=OUTSTANDING, due_from=today, due_to=today + timedelta(days=7))),
        (gettext("Pagas"), _bills_query(status=Bill.Status.PAID)),
    )
    return [
        {"label": label, "url": "?" if filters == query else f"?{query}", "current": filters == query}
        for label, query in options
    ]


@require_POST
@clinic_page()
def bills_generate(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """ "Gerar as próximas": the bills of the active recurrences due in 30 days (#232); generating again creates none."""
    created: tuple[Any, ...] = ()
    try:
        with transaction.atomic():
            created = _service().generate_recurring_bills(actor=request.user)
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        messages.error(request, _errors(error))
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        if created:
            messages.success(
                request, gettext("%(count)s contas a pagar geradas das recorrentes.") % {"count": len(created)}
            )
        else:
            messages.info(request, gettext("Nenhuma conta recorrente a gerar nos próximos 30 dias."))
    return redirect("med_finance:bills", organization_id)


@clinic_page()
def bill_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """A new bill to pay, or N installments of it (#231, #232)."""
    wallets = _wallets(request)
    if not any(item.writable for item in wallets):
        raise Http404
    suppliers = _supplier_choices(request)
    form = finance_forms.BillForm(
        request.POST or None,
        suppliers=suppliers,
        categories=_categories(request),
        initial={"supplier": request.GET.get("supplier", ""), "installments": 1},
    )
    status = 200
    if request.method == "POST":
        status = 400
        created: list[Any] = []
        if form.is_valid():
            values = form.cleaned_data
            if _form_run(
                form,
                lambda: created.extend(
                    _service().create_bill(
                        actor=request.user,
                        supplier_id=UUID(values["supplier"]),
                        description=values["description"],
                        category=values["category"],
                        amount=values["amount"],
                        due_date=values["due_date"],
                        issue_date=values["issue_date"],
                        installments=values["installments"],
                        document_number=values["document_number"],
                        barcode=values["barcode"],
                        note=values["note"],
                        idempotency_key=_key(request),
                    )
                ),
            ):
                if len(created) > 1:
                    messages.success(request, gettext("%(count)s parcelas lançadas.") % {"count": len(created)})
                    return redirect("med_finance:bill", organization_id, created[0].sysid)
                messages.success(request, gettext("Conta a pagar lançada."))
                return redirect("med_finance:bill", organization_id, created[0].sysid)
    return render(
        request,
        "med_finance/bill_new.html",
        _context(organization_id, form=form, has_suppliers=bool(suppliers), idempotency_key=uuid.uuid4().hex),
        status=status,
    )


def _attachment_name(code: str, upload: Any) -> str:
    """The stored name of a file: the bill's code and the extension sent, never the name sent (#233)."""
    from pathlib import PurePath

    extension = PurePath(upload.name or "").suffix.lower()
    return f"conta-{code}" + (extension if extension in ATTACHMENT_EXTENSIONS else "")


@clinic_page()
def bill_view(
    request: HttpRequest,
    organization_id: UUID,
    bill_id: UUID,
    *,
    payment_form: Any = None,
    upload_error: str = "",
    status: int = 200,
) -> HttpResponse:
    """A bill: its payments, pay, reverse, cancel and its files (the boleto, the invoice)."""
    try:
        detail = _service().bill(actor=request.user, bill_id=bill_id)
        attachments = _service().bill_attachments(actor=request.user, bill_id=bill_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    bill = detail.bill
    people = _people(request, [item.paid_by_id for item in detail.payments] + [bill.cancelled_by_id])
    series = ()
    if bill.series is not None:
        series = _service().bills(actor=request.user, series=bill.series, page_size=100).items
    return render(
        request,
        "med_finance/bill.html",
        _context(
            organization_id,
            detail=detail,
            bill=bill,
            series=series,
            people=people,
            attachments=attachments,
            upload_error=upload_error,
            payment_form=payment_form or finance_forms.BillPaymentForm(initial={"amount": _plain(bill.balance)}),
            idempotency_key=uuid.uuid4().hex,
        ),
        status=status,
    )


def _plain(amount: int) -> str:
    """Centavos as typed in a field: "1.234,56"."""
    reais, cents = divmod(amount, 100)
    return f"{reais:,}".replace(",", ".") + f",{cents:02d}"


def _describe_bill_cancel(request: HttpRequest, organization_id: UUID, bill_id: UUID, action: str) -> Any:
    if action != "cancel":
        return None
    try:
        detail = _service().bill(actor=request.user, bill_id=bill_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    bill = detail.bill
    if not detail.writable or bill.status == "cancelled" or bill.paid_total:
        raise Http404
    return Confirmation(
        title=gettext("Cancelar a conta a pagar"),
        eyebrow=bill.code,
        subject=bill.description,
        message=gettext("A conta deixa de ser cobrada e fica guardada como cancelada. Isso não se desfaz."),
        submit_label=gettext("Cancelar a conta a pagar"),
        cancel_url=reverse("med_finance:bill", args=(organization_id, bill_id)),
        hidden={"revision": bill.revision},
        reason_label=gettext("Motivo do cancelamento"),
        reason_required=True,
        template=CONFIRM_TEMPLATE,
    )


@clinic_page()
@confirmation_step(_describe_bill_cancel)
@require_POST
def bill_action(request: HttpRequest, organization_id: UUID, bill_id: UUID, action: str) -> HttpResponse:
    revision = _revision(request)
    if action == "pay":
        form = finance_forms.BillPaymentForm(request.POST)
        if form.is_valid() and _form_run(
            form,
            lambda: _service().pay_bill(
                actor=request.user,
                bill_id=bill_id,
                method=form.cleaned_data["method"],
                amount=form.cleaned_data["amount"],
                interest_amount=form.cleaned_data["interest_amount"],
                discount_amount=form.cleaned_data["discount_amount"],
                paid_on=form.cleaned_data["paid_on"],
                expected_revision=revision,
                idempotency_key=_key(request),
            ),
        ):
            messages.success(request, gettext("Pagamento registrado."))
            return redirect("med_finance:bill", organization_id, bill_id)
        return bill_view(request, organization_id=organization_id, bill_id=bill_id, payment_form=form, status=400)
    if action == "cancel":
        form = finance_forms.ReasonForm(request.POST, limit=200)
        if not form.is_valid():
            confirmation = _describe_bill_cancel(request, organization_id, bill_id, action)
            return confirmation_page(request, confirmation, error=form.error(), status=400)
        _run(
            request,
            lambda: _service().cancel_bill(
                actor=request.user, bill_id=bill_id, reason=form.cleaned_data["reason"], expected_revision=revision
            ),
            gettext("Conta a pagar cancelada."),
        )
        return redirect("med_finance:bill", organization_id, bill_id)
    if action == "attach":
        upload = request.FILES.get("file")
        if upload is None:
            return bill_view(
                request,
                organization_id=organization_id,
                bill_id=bill_id,
                upload_error=gettext("Escolha um arquivo."),
                status=400,
            )
        try:
            bill = _service().bill(actor=request.user, bill_id=bill_id).bill
            with transaction.atomic():
                _service().attach_to_bill(
                    actor=request.user,
                    bill_id=bill_id,
                    filename=_attachment_name(bill.code, upload),
                    stream=upload,
                    content_type=upload.content_type,
                )
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            return bill_view(
                request, organization_id=organization_id, bill_id=bill_id, upload_error=_errors(error), status=400
            )
        except Conflict as error:
            return bill_view(
                request,
                organization_id=organization_id,
                bill_id=bill_id,
                upload_error=conflict_text(error),
                status=400,
            )
        messages.success(request, gettext("Arquivo anexado."))
        return redirect("med_finance:bill", organization_id, bill_id)
    raise Http404


@require_GET
@clinic_page()
def bill_attachment(request: HttpRequest, organization_id: UUID, bill_id: UUID, attachment_id: UUID) -> HttpResponse:
    """To the core's authorized download of a file of the bill (it re-authorizes on every request)."""
    try:
        url = _service().bill_attachment_url(actor=request.user, bill_id=bill_id, attachment_id=attachment_id)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None
    return redirect(url)


def _bill_payment(request: HttpRequest, bill_id: UUID, payment_id: UUID) -> tuple[Any, Any]:
    try:
        detail = _service().bill(actor=request.user, bill_id=bill_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    payment = next((item for item in detail.payments if item.sysid == payment_id), None)
    if payment is None or payment.status != "registered" or not detail.writable:
        raise Http404
    return detail.bill, payment


def _describe_bill_reverse(request: HttpRequest, organization_id: UUID, bill_id: UUID, payment_id: UUID) -> Any:
    """What reversing a payment the clinic made does (#465): only the lines of this payment, then the money."""
    from .templatetags.med_finance_format import brl, finance_label

    bill, payment = _bill_payment(request, bill_id, payment_id)
    amount = brl(payment.amount)
    consequences = [
        gettext("%(amount)s voltam ao que falta pagar na conta %(code)s.") % {"amount": amount, "code": bill.code},
        gettext("O pagamento é estornado no livro e continua no histórico."),
    ]
    closed_on = _closed_session_day(request, payment.session_id)
    if closed_on is not None:
        consequences.append(
            gettext("O caixa de %(day)s já fechou e continua como está.") % {"day": f"{closed_on:%d/%m}"}
        )
    return Confirmation(
        title=gettext("Estornar pagamento"),
        eyebrow=bill.code,
        subject=gettext("%(bill)s · %(method)s de %(amount)s pago em %(day)s.")
        % {
            "bill": bill.description,
            "method": finance_label(payment.method, "bill_method"),
            "amount": amount,
            "day": f"{payment.paid_on:%d/%m/%Y}",
        },
        message="",
        consequences=tuple(consequences),
        submit_label=gettext("Estornar pagamento"),
        cancel_url=reverse("med_finance:bill", args=(organization_id, bill_id)),
        hidden={"revision": payment.revision},
        reason_label=gettext("Motivo do estorno"),
        reason_required=True,
        template=CONFIRM_TEMPLATE,
        context={
            "organization_id": organization_id,
            "section": "payables",
            "money_text": gettext(
                "O sistema só registra o estorno. Se o dinheiro já saiu, peça a devolução ao fornecedor."
            ),
            "submit_icon": "reversal",
        },
    )


def _closed_session_day(request: HttpRequest, session_id: UUID | None) -> Any:
    """The day of the cash session a bill was paid from, when it already closed and the actor reads it."""
    from django.utils import timezone

    if session_id is None:
        return None
    try:
        session = _service().session_report(actor=request.user, session_id=session_id).session
    except (NotFound, Forbidden):
        return None
    return timezone.localtime(session.opened_at).date() if session.closed_at is not None else None


@clinic_page()
@confirmation_step(_describe_bill_reverse)
@require_POST
def bill_payment_reverse(request: HttpRequest, organization_id: UUID, bill_id: UUID, payment_id: UUID) -> HttpResponse:
    form = finance_forms.ReasonForm(request.POST, limit=200)
    if not form.is_valid():
        confirmation = _describe_bill_reverse(request, organization_id, bill_id, payment_id)
        return confirmation_page(request, confirmation, error=form.error(), status=400)
    _bill_payment(request, bill_id, payment_id)
    _run(
        request,
        lambda: _service().reverse_bill_payment(
            actor=request.user,
            payment_id=payment_id,
            reason=form.cleaned_data["reason"],
            expected_revision=_revision(request),
        ),
        gettext("Pagamento estornado."),
    )
    return redirect("med_finance:bill", organization_id, bill_id)


# ------------------------------------------------------------------------------------ suppliers


@clinic_page()
def suppliers_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The suppliers; a new one; the search by name or document goes by POST."""
    wallets = _wallets(request)
    writable = any(item.writable for item in wallets)
    query = ""
    form = finance_forms.SupplierForm()
    status = 200
    if request.method == "POST" and request.POST.get("form") == "search":
        query = (request.POST.get("q") or "").strip()[:100]
    elif request.method == "POST":
        if not writable:
            raise Http404
        form = finance_forms.SupplierForm(request.POST)
        created: list[Any] = []
        if form.is_valid():
            values = form.cleaned_data
            if _form_run(
                form,
                lambda: created.append(
                    _service().add_supplier(actor=request.user, idempotency_key=_key(request), **values)
                ),
            ):
                messages.success(request, gettext("Fornecedor incluído."))
                return redirect("med_finance:supplier", organization_id, created[0].sysid)
        status = 400
    rows = _service().suppliers(actor=request.user, query=query)
    return render(
        request,
        "med_finance/suppliers.html",
        _context(
            organization_id,
            suppliers=rows,
            query=query,
            form=form,
            writable=writable,
            idempotency_key=uuid.uuid4().hex,
        ),
        status=status,
    )


@clinic_page()
def supplier_view(request: HttpRequest, organization_id: UUID, supplier_id: UUID) -> HttpResponse:
    """A supplier: change its data, deactivate or reactivate it, and its bills to pay."""
    wallets = _wallets(request)
    writable = any(item.writable for item in wallets)
    try:
        supplier = _service().supplier(actor=request.user, supplier_id=supplier_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    form = finance_forms.SupplierForm(
        initial={
            "name": supplier.name,
            "document": supplier.document,
            "pix_key": supplier.pix_key,
            "phone": supplier.phone,
            "email": supplier.email,
            "note": supplier.note,
        }
    )
    status = 200
    if request.method == "POST":
        if not writable:
            raise Http404
        revision = _revision(request)
        toggle = request.POST.get("active")
        if toggle in ("0", "1"):
            _run(
                request,
                lambda: _service().update_supplier(
                    actor=request.user,
                    supplier_id=supplier_id,
                    changes=(("is_active", toggle == "1"),),
                    expected_revision=revision,
                ),
                gettext("Fornecedor reativado.") if toggle == "1" else gettext("Fornecedor desativado."),
            )
            return redirect("med_finance:supplier", organization_id, supplier_id)
        form = finance_forms.SupplierForm(request.POST)
        if form.is_valid() and _form_run(
            form,
            lambda: _service().update_supplier(
                actor=request.user,
                supplier_id=supplier_id,
                changes=tuple(form.cleaned_data.items()),
                expected_revision=revision,
            ),
        ):
            messages.success(request, gettext("Fornecedor alterado."))
            return redirect("med_finance:supplier", organization_id, supplier_id)
        status = 400
    bills = _service().bills(actor=request.user, supplier_id=supplier_id, page_size=50).items
    if request.method == "GET" and status == 200:
        from skeleton.service_api.search import record_recent_access

        record_recent_access(actor=request.user, concept="med_finance.supplier", ref=supplier.sysid)
    return render(
        request,
        "med_finance/supplier.html",
        _context(organization_id, supplier=supplier, form=form, writable=writable, bills=bills),
        status=status,
    )


# ------------------------------------------------------------------------------------ recurrences


@clinic_page()
def recurrences_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The bills that repeat, and a new one (its bills due in 30 days are generated at once)."""
    wallets = _wallets(request)
    writable = any(item.writable for item in wallets)
    form = finance_forms.RecurrenceForm(
        request.POST or None,
        suppliers=_supplier_choices(request),
        categories=_categories(request),
        initial={"interval_months": 1, "start_date": timezone.localdate()},
    )
    status = 200
    if request.method == "POST":
        if not writable:
            raise Http404
        status = 400
        created: list[Any] = []
        if form.is_valid():
            values = dict(form.cleaned_data)
            values["supplier_id"] = UUID(values.pop("supplier"))
            values["interval_months"] = values["interval_months"] or 1
            if _form_run(
                form,
                lambda: created.append(
                    _service().create_recurrence(actor=request.user, idempotency_key=_key(request), **values)
                ),
            ):
                messages.success(request, gettext("Conta recorrente incluída."))
                return redirect("med_finance:recurrence", organization_id, created[0].sysid)
    return render(
        request,
        "med_finance/recurrences.html",
        _context(
            organization_id,
            recurrences=_service().recurrences(actor=request.user),
            form=form,
            writable=writable,
            idempotency_key=uuid.uuid4().hex,
        ),
        status=status,
    )


@clinic_page()
def recurrence_view(request: HttpRequest, organization_id: UUID, recurrence_id: UUID) -> HttpResponse:
    """A recurring bill: its bills, and pause, resume or end it."""
    wallets = _wallets(request)
    writable = any(item.writable for item in wallets)
    try:
        recurrence = _service().recurrence(actor=request.user, recurrence_id=recurrence_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if request.method == "POST":
        wanted = request.POST.get("status", "")
        if not writable or wanted not in ("active", "paused", "ended"):
            raise Http404
        done = {
            "active": gettext("Recorrência retomada."),
            "paused": gettext("Recorrência pausada."),
            "ended": gettext("Recorrência encerrada."),
        }[wanted]
        _run(
            request,
            lambda: _service().update_recurrence(
                actor=request.user,
                recurrence_id=recurrence_id,
                changes=(("status", wanted),),
                expected_revision=_revision(request),
            ),
            done,
        )
        return redirect("med_finance:recurrence", organization_id, recurrence_id)
    bills = _service().bills(actor=request.user, recurrence_id=recurrence_id, page_size=60).items
    return render(
        request,
        "med_finance/recurrence.html",
        _context(organization_id, recurrence=recurrence, bills=bills, writable=writable),
    )


# ------------------------------------------------------------------------------------ reports


@clinic_page()
def payables_report_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The bills to pay by due date (#234); each bucket links to its bills."""
    _wallets(request)
    report = _service().payables(actor=request.user)
    buckets = [
        {"bucket": item, "query": _bills_query(status=OUTSTANDING, due_from=item.due_from, due_to=item.due_to)}
        for item in report.buckets
    ]
    return render(
        request, "med_finance/payables_report.html", _context(organization_id, report=report, buckets=buckets)
    )


def _payments_report(request: HttpRequest, start: Any, end: Any) -> Any:
    try:
        return _service().bill_payments_report(actor=request.user, start=start, end=end)
    except (NotFound, Forbidden):
        raise Http404 from None


@clinic_page()
def bill_payments_report_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The bill payments of a period (#234): paid, interest, discount, reversed and net, with breakdowns."""
    _wallets(request)
    form, start, end = _report_period(request)
    report = _payments_report(request, start, end) if start is not None else None
    today = timezone.localdate()
    shortcuts = [
        {
            "label": label,
            "query": urlencode({"start": first.isoformat(), "end": last.isoformat()}),
            "current": report is not None and (report.start, report.end) == (first, last),
        }
        for label, (first, last) in (
            (gettext("Este mês"), _month(today)),
            (gettext("Mês passado"), _month(today, back=1)),
        )
    ]
    query = urlencode({"start": start.isoformat(), "end": end.isoformat()}) if report is not None else ""
    return render(
        request,
        "med_finance/bill_payments_report.html",
        _context(
            organization_id,
            form=form,
            report=report,
            shortcuts=shortcuts,
            query=query,
            breakdowns=_breakdowns(report) if report is not None else (),
        ),
        status=200 if report is not None else 400,
    )


def _breakdowns(report: Any) -> tuple[tuple[str, Any], ...]:
    """The breakdowns of the bill payments report, with their titles: the page and the CSV use the same."""
    return (
        (gettext("Por categoria"), report.by_category),
        (gettext("Por forma de pagamento"), report.by_method),
        (gettext("Por fornecedor"), report.by_supplier),
    )


PAYMENTS_CSV_COLUMNS = (
    gettext_lazy("Pago em"),
    gettext_lazy("Conta a pagar"),
    gettext_lazy("Fornecedor"),
    gettext_lazy("Categoria"),
    gettext_lazy("Forma de pagamento"),
    gettext_lazy("Situação"),
    gettext_lazy("Valor"),
    gettext_lazy("Juros e multa"),
    gettext_lazy("Desconto"),
    gettext_lazy("Saída"),
)


@clinic_page()
def bill_payments_report_csv(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The bill payments report as CSV: the same lines and totals as the page; the file name has the period only."""
    import csv
    import io

    from .templatetags.med_finance_format import expense_category, finance_label

    _wallets(request)
    form, start, end = _report_period(request)
    if start is None:
        return bill_payments_report_view(request, organization_id=organization_id)
    report = _payments_report(request, start, end)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([str(column) for column in PAYMENTS_CSV_COLUMNS])
    for line in report.lines:
        writer.writerow(
            [
                line.paid_on.strftime("%d/%m/%Y"),
                _cell(line.bill_code),
                _cell(line.supplier_name),
                _cell(expense_category(line.category)),
                finance_label(line.method, "bill_method"),
                finance_label(line.status, "bill_payment_status"),
                _reais(line.amount),
                _reais(line.interest_amount),
                _reais(line.discount_amount),
                _reais(line.outflow),
            ]
        )
    writer.writerow([])
    for label, amount in (
        (gettext("Pago (principal)"), report.paid),
        (gettext("Juros e multa"), report.interest),
        (gettext("Descontos"), report.discount),
        (gettext("Saída (bruta)"), report.outflow),
        (gettext("Estornado"), report.reversed),
        (gettext("Saída líquida"), report.net),
    ):
        writer.writerow([label, _reais(amount)])
    for title, rows in _breakdowns(report):
        writer.writerow([])
        writer.writerow([title, gettext("Pagamentos"), gettext("Saída líquida")])
        for item in rows:
            writer.writerow([_cell(item.label), item.count, _reais(item.amount)])
    if report.more:
        writer.writerow([])
        writer.writerow([gettext("Linhas limitadas às primeiras; os totais contam todos os pagamentos.")])
    response = HttpResponse("﻿" + buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="pagamentos-{start.isoformat()}-a-{end.isoformat()}.csv"'
    return response
