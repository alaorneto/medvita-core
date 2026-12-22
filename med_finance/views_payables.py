"""Pages of the accounts payable (#230-#234): every read and write goes through FinanceService.

The wallet is a container of its own: who does not read it gets 404 on every page here, as on a
charge of a desk it does not read. Searches of suppliers go by POST (a name or a document never
lands in the URL); filters of the bills list travel in the query string with dates, status and
category only.
"""

from __future__ import annotations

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
from . import month_files
from .models import Bill
from .service_api import FinanceService
from .views import (
    CONFIRM_TEMPLATE,
    _context,
    _errors,
    _key,
    _people,
    _profile_initial,
    _report_period,
    _revision,
    _search_term,
    _setup_flow,
    confirmation_page,
    csv_response,
    report_page,
)
from .views import conflict_text as charge_conflict_text

OUTSTANDING = "outstanding"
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
    """The bills to pay, by due date (#466): what is owed opens the page; filters go in the query string.

    The search by supplier or number goes by POST, as in the charges (#215), and looks in every bill. Without
    a wallet, an access manager goes to the setup step; anyone else gets 404.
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
    form = finance_forms.BillsFilterForm(request.GET or None, statuses=statuses, categories=categories, auto_id="%s")
    valid = form.is_valid() if form.is_bound else True
    if not form.is_bound:
        form.cleaned_data = {}
    typed = any(request.GET.get(name) is not None for name in ("status", "due_from", "due_to", "category"))
    status = form.value("status") or ("" if typed or query else OUTSTANDING)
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
            query=query,
            cursor=None if query else request.GET.get("cursor") or None,
            page_size=50,
        )
    except InvalidInput:
        raise Http404 from None
    filters = _bills_query(status=status, due_from=due_from, due_to=due_to, category=category)
    next_url = ""
    if page.next_cursor and not query:
        next_url = "?" + "&".join(part for part in (filters, urlencode({"cursor": page.next_cursor})) if part)
    today = timezone.localdate()
    chips = _bills_chips("" if query else filters, today)
    return render(
        request,
        "med_finance/bills.html",
        _context(
            organization_id,
            bills=page.items,
            today=today,
            stats=_bills_stats(request, today),
            chips=chips,
            filter_form=form,
            # A filter no chip says: the form opens on it.
            filtered=not valid or (typed and not any(chip["current"] for chip in chips)),
            chosen=next((str(chip["key"]) for chip in chips if chip["current"]), ""),
            next_url=next_url,
            query=query,
            more_found=bool(query and page.next_cursor),
            writable=any(item.writable for item in wallets),
        ),
        status=200 if valid else 400,
    )


def _bills_stats(request: HttpRequest, today: Any) -> list[dict[str, Any]]:
    """Overdue, due today, due in the next 7 days and paid this month, each a filter of the list (#466)."""
    from .templatetags.med_finance_format import brl

    report = _service().payables(actor=request.user, as_of=today)
    bands = {item.name: item for item in report.schedule}
    month = _service().bill_payments_report(actor=request.user, start=today.replace(day=1), end=today)
    organization_id = request.resolver_match.kwargs["organization_id"]
    base = reverse("med_finance:bills", args=(organization_id,))
    paid = sum(item.count for item in month.by_method)

    def owed(key: str, label: str) -> dict[str, Any]:
        band = bands[key]
        return {
            "key": key,
            "label": label,
            "value": brl(band.amount),
            "hint": ngettext("%(count)d conta", "%(count)d contas", band.count) % {"count": band.count},
            "href": f"{base}?{_bills_query(status=OUTSTANDING, due_from=band.due_from, due_to=band.due_to)}",
        }

    return [
        owed("overdue", gettext("Vencidas")),
        owed("today", gettext("Vencem hoje")),
        owed("next_7", gettext("Próximos 7 dias")),
        {
            "key": "paid",
            "label": gettext("Pagas no mês"),
            "value": brl(month.net),
            "hint": ngettext("%(count)d pagamento", "%(count)d pagamentos", paid) % {"count": paid},
            "href": reverse("med_finance:bill_payments_report", args=(organization_id,)),
        },
    ]


def _bills_chips(filters: str, today: Any) -> list[dict[str, Any]]:
    """The quick filters of the list (#466), one of them always the one shown when no other filter is on."""
    options = (
        ("outstanding", gettext("A pagar"), _bills_query(status=OUTSTANDING)),
        ("due", gettext("Vencidas e hoje"), _bills_query(status=OUTSTANDING, due_to=today)),
        (
            "week",
            gettext("Próximos 7 dias"),
            _bills_query(status=OUTSTANDING, due_from=today + timedelta(days=1), due_to=today + timedelta(days=7)),
        ),
        ("paid", gettext("Pagas"), _bills_query(status=Bill.Status.PAID)),
    )
    return [{"key": key, "label": label, "url": f"?{q}", "current": filters == q} for key, label, q in options]


# ------------------------------------------------------------------------ several bills at once (#466)


def _marked_bills(request: HttpRequest, values: Any) -> tuple[Any, ...]:
    """The bills marked in the list, by due date; 404 for one that is not a bill the actor reads."""
    try:
        marked = tuple(dict.fromkeys(UUID(value) for value in values))
    except ValueError:
        raise Http404 from None
    if not marked:
        return ()
    try:
        rows = _service().bills(actor=request.user, bill_ids=marked, page_size=50).items
    except InvalidInput as error:
        messages.error(request, _errors(error))
        return ()
    if len(rows) != len(marked):
        raise Http404
    return rows


@clinic_page()
def bills_pay(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Register the payment of the bills marked in the list: the method and the day are asked once (#466).

    The address has only the bills' ``sysid``. All the payments are registered together, or none is.
    """
    from .service_api import BillPaymentInput
    from .templatetags.med_finance_format import brl

    if not any(item.writable for item in _wallets(request)):
        raise Http404
    posted = request.method == "POST"
    marked = _marked_bills(request, (request.POST if posted else request.GET).getlist("bill"))
    owed = [bill for bill in marked if bill.status in ("open", "partially_paid")]
    if not owed or (posted and len(owed) != len(marked)):
        messages.info(request, gettext("Marque na lista as contas que ainda têm o que pagar."))
        return redirect("med_finance:bills", organization_id)
    form = finance_forms.BillsPaymentForm(request.POST if posted else None)
    row_forms = [
        finance_forms.BillPaymentRowForm(
            request.POST if posted else None,
            prefix=str(bill.sysid),
            initial={"amount": bill.balance, "revision": bill.revision},
        )
        for bill in owed
    ]
    status = 200
    if posted:
        status = 400
        if all([form.is_valid(), *(item.is_valid() for item in row_forms)]):
            paid: list[Any] = []
            payments = tuple(
                BillPaymentInput(
                    bill_id=bill.sysid,
                    amount=item.cleaned_data["amount"],
                    interest_amount=item.cleaned_data["interest_amount"],
                    expected_revision=item.cleaned_data["revision"],
                )
                for bill, item in zip(owed, row_forms, strict=True)
            )
            if _bills_run(
                form,
                lambda: paid.extend(
                    _service().pay_bills(
                        actor=request.user,
                        payments=payments,
                        method=form.cleaned_data["method"],
                        paid_on=form.cleaned_data["paid_on"],
                        idempotency_key=_key(request),
                    )
                ),
            ):
                total = sum(item.outflow for item in paid)
                messages.success(
                    request,
                    ngettext(
                        "%(count)d pagamento registrado, no total de %(amount)s.",
                        "%(count)d pagamentos registrados, no total de %(amount)s.",
                        len(paid),
                    )
                    % {"count": len(paid), "amount": brl(total)},
                )
                return redirect("med_finance:bills", organization_id)
    suppliers = {
        item.sysid: item
        for item in _service().suppliers_by_id(
            actor=request.user, supplier_ids=tuple({bill.supplier_id for bill in owed})
        )
    }
    return render(
        request,
        "med_finance/bills_pay.html",
        _context(
            organization_id,
            rows=[
                {"bill": bill, "form": item, "supplier": suppliers.get(bill.supplier_id)}
                for bill, item in zip(owed, row_forms, strict=True)
            ],
            total=sum(bill.balance for bill in owed),
            form=form,
            today=timezone.localdate(),
            idempotency_key=_key(request) if posted else uuid.uuid4().hex,
        ),
        status=status,
    )


def _bills_run(form: Any, action: Any) -> bool:
    """Run the payment of several bills: every refusal already says which bill, so it goes above the form."""
    try:
        with transaction.atomic():
            action()
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        finance_forms.apply_service_errors(form, error)
        return False
    except Conflict as error:
        form.add_error(None, _bill_conflict(error))
        return False
    return True


def _bill_conflict(error: Conflict) -> str:
    """The refusal of one of several bills, in this page's words, with the number the service put before it."""
    code, _colon, _rest = str(error.detail).partition(": ")
    text = PAYABLE_CONFLICTS.get(error.code)
    return f"{code}: {text}" if text is not None and code else str(error.detail)


@require_POST
@clinic_page()
def bills_generate(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """ "Gerar agora": the bills of the active recurrences due in 30 days (#232), without waiting for the daily job."""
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
                request,
                ngettext(
                    "%(count)d conta a pagar criada das que se repetem.",
                    "%(count)d contas a pagar criadas das que se repetem.",
                    len(created),
                )
                % {"count": len(created)},
            )
        else:
            messages.info(request, gettext("Nenhuma conta que se repete a gerar nos próximos 30 dias."))
    return redirect("med_finance:bills", organization_id)


PLAN_REGION = "region"


def _bill_plan(request: HttpRequest, form: Any) -> dict[str, Any]:
    """The bills the form would post, with dates and amounts, before anything is posted (#466).

    Needs only the amount and the dates; with one of them wrong or missing there is nothing to show yet.
    """
    mode = form.shown_mode
    if not form.is_bound or mode == form.ONCE:
        return {"mode": mode}
    form.is_valid()
    values = form.cleaned_data
    try:
        if mode == form.INSTALLMENTS:
            plan = _service().plan_installments(
                actor=request.user,
                amount=values["amount"],
                due_date=values["due_date"],
                installments=values["installments"],
            )
        else:
            plan = _service().plan_recurrence(
                actor=request.user,
                amount=values["amount"],
                day_of_month=values["day_of_month"],
                start_date=values["due_date"],
                interval_months=values["interval_months"],
                end_date=values.get("end_date"),
            )
    except (KeyError, InvalidInput):
        return {"mode": mode}
    return {"mode": mode, "bills": plan, "total": sum(item.amount for item in plan)}


@clinic_page()
def bill_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """A new bill to pay (#231, #466): once, in installments (#232) or every month, answered first.

    ``preview`` shows the bills that would be posted and posts nothing: the page asks for that region alone
    as the values change, and the button "Ver as contas" does it without JavaScript.
    """
    from .templatetags.med_finance_format import brl

    wallets = _wallets(request)
    if not any(item.writable for item in wallets):
        raise Http404
    suppliers = _supplier_choices(request)
    preview = request.POST.get("preview", "")
    asked = request.GET.get("mode", "")
    form = finance_forms.BillForm(
        request.POST or None,
        suppliers=suppliers,
        categories=_categories(request),
        initial={
            "supplier": request.GET.get("supplier", ""),
            "mode": asked if asked in dict(finance_forms.BillForm.MODES) else finance_forms.BillForm.ONCE,
        },
    )
    if preview == PLAN_REGION:
        return render(
            request,
            "med_finance/_bill_plan.html",
            {"organization_id": organization_id, "plan": _bill_plan(request, form)},
        )
    status = 200
    if request.method == "POST" and not preview:
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            created: list[Any] = []
            if values["mode"] == form.MONTHLY:
                if _form_run(form, lambda: created.append(_create_recurrence(request, values))):
                    recurrence = created[0]
                    messages.success(
                        request,
                        gettext(
                            "Conta de todo mês lançada. Cada conta aparece em Contas a pagar 30 dias antes do vencimento."
                        ),
                    )
                    return redirect("med_finance:recurrence", organization_id, recurrence.sysid)
            elif _form_run(form, lambda: created.extend(_create_bills(request, values))):
                if len(created) > 1:
                    messages.success(
                        request,
                        gettext("%(count)s parcelas lançadas, de %(first)s a %(last)s.")
                        % {
                            "count": len(created),
                            "first": f"{created[0].due_date:%d/%m/%Y}",
                            "last": f"{created[-1].due_date:%d/%m/%Y}",
                        },
                    )
                else:
                    messages.success(
                        request,
                        gettext("Conta a pagar de %(amount)s lançada.") % {"amount": brl(created[0].amount)},
                    )
                return redirect("med_finance:bill", organization_id, created[0].sysid)
    return render(
        request,
        "med_finance/bill_new.html",
        _context(
            organization_id,
            form=form,
            has_suppliers=bool(suppliers),
            plan=_bill_plan(request, form),
            labels={"amount": form.AMOUNT_LABELS, "due_date": form.DATE_LABELS},
            idempotency_key=_key(request) if request.method == "POST" else uuid.uuid4().hex,
        ),
        status=status,
    )


def _create_bills(request: HttpRequest, values: dict[str, Any]) -> Any:
    return _service().create_bill(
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


def _create_recurrence(request: HttpRequest, values: dict[str, Any]) -> Any:
    return _service().create_recurrence(
        actor=request.user,
        supplier_id=UUID(values["supplier"]),
        description=values["description"],
        category=values["category"],
        amount=values["amount"],
        day_of_month=values["day_of_month"],
        start_date=values["due_date"],
        interval_months=values["interval_months"],
        end_date=values["end_date"],
        idempotency_key=_key(request),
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
    """A bill (#466): how to pay it first, then its payments, its files and what ends it."""
    try:
        detail = _service().bill(actor=request.user, bill_id=bill_id)
        attachments = _service().bill_attachments(actor=request.user, bill_id=bill_id)
        supplier = _service().supplier(actor=request.user, supplier_id=detail.bill.supplier_id)
        recurrence = None
        if detail.bill.recurrence_id is not None:
            recurrence = _service().recurrence(actor=request.user, recurrence_id=detail.bill.recurrence_id)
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
            supplier=supplier,
            recurrence=recurrence,
            today=timezone.localdate(),
            owed=bill.status in ("open", "partially_paid"),
            series=series,
            series_total=sum(item.amount for item in series),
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
    consequences = [
        gettext("A conta sai de Contas a pagar e o título é cancelado no livro."),
        gettext("Ela fica guardada como cancelada, com o motivo. Isso não se desfaz."),
    ]
    if bill.installment_count > 1:
        consequences.append(gettext("As outras parcelas continuam como estão."))
    return Confirmation(
        title=gettext("Cancelar conta a pagar"),
        eyebrow=bill.code,
        subject=bill.description,
        message="",
        consequences=tuple(consequences),
        submit_label=gettext("Cancelar conta a pagar"),
        cancel_url=reverse("med_finance:bill", args=(organization_id, bill_id)),
        hidden={"revision": bill.revision},
        reason_label=gettext("Motivo do cancelamento"),
        reason_required=True,
        template=CONFIRM_TEMPLATE,
        context={"organization_id": organization_id, "section": "payables"},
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
    """The suppliers, each with its Pix key (#466); the search by name or document goes by POST."""
    wallets = _wallets(request)
    query = _search_term(request)
    return render(
        request,
        "med_finance/suppliers.html",
        _context(
            organization_id,
            suppliers=_service().suppliers(actor=request.user, query=query),
            query=query,
            writable=any(item.writable for item in wallets),
        ),
    )


@clinic_page()
def supplier_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """A new supplier, on a page of its own (#466); saved, it opens with "Nova conta a pagar" a click away."""
    if not any(item.writable for item in _wallets(request)):
        raise Http404
    form = finance_forms.SupplierForm(request.POST or None)
    status = 200
    if request.method == "POST":
        status = 400
        created: list[Any] = []
        if form.is_valid() and _form_run(
            form,
            lambda: created.append(
                _service().add_supplier(actor=request.user, idempotency_key=_key(request), **form.cleaned_data)
            ),
        ):
            messages.success(request, gettext("Fornecedor cadastrado."))
            return redirect("med_finance:supplier", organization_id, created[0].sysid)
    return render(
        request,
        "med_finance/supplier_new.html",
        _context(organization_id, form=form, idempotency_key=_key(request) if status == 400 else uuid.uuid4().hex),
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
        _context(
            organization_id,
            supplier=supplier,
            form=form,
            writable=writable,
            bills=bills,
            today=timezone.localdate(),
        ),
        status=status,
    )


# ------------------------------------------------------------------------------------ recurrences


@clinic_page()
def recurrences_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The bills that repeat, each with its next date (#466); a new one is made in "Nova conta a pagar"."""
    wallets = _wallets(request)
    if request.method == "POST":
        # The form lived here before 0.32.0.
        return redirect(f"{reverse('med_finance:bill_new', args=(organization_id,))}?mode=monthly")
    return render(
        request,
        "med_finance/recurrences.html",
        _context(
            organization_id,
            recurrences=_service().recurrences(actor=request.user),
            writable=any(item.writable for item in wallets),
        ),
    )


def _recurrence_or_404(request: HttpRequest, recurrence_id: UUID) -> Any:
    try:
        return _service().recurrence(actor=request.user, recurrence_id=recurrence_id)
    except (NotFound, Forbidden):
        raise Http404 from None


def _new_amount(request: HttpRequest, recurrence: Any, form: Any) -> bool:
    """Change the amount of the bills still to be created, with CAS, and say from when and by how much."""
    from .templatetags.med_finance_format import brl

    if not form.is_valid():
        return False
    amount = form.cleaned_data["amount"]
    changed: list[Any] = []
    if not _form_run(
        form,
        lambda: changed.append(
            _service().update_recurrence(
                actor=request.user,
                recurrence_id=recurrence.sysid,
                changes=(("amount", amount),),
                expected_revision=_revision(request),
            )
        ),
    ):
        return False
    since = changed[0].next_new_due
    text = gettext("As próximas contas passam de %(old)s para %(new)s.") % {
        "old": brl(recurrence.amount),
        "new": brl(amount),
    }
    if since is not None:
        text += " " + gettext("A primeira com o novo valor vence em %(day)s.") % {"day": f"{since:%d/%m/%Y}"}
    messages.success(request, text)
    return True


@clinic_page()
def recurrence_view(request: HttpRequest, organization_id: UUID, recurrence_id: UUID) -> HttpResponse:
    """A bill that repeats (#466): its next date, the amount of the next ones, its bills; pause and resume it."""
    writable = any(item.writable for item in _wallets(request))
    recurrence = _recurrence_or_404(request, recurrence_id)
    form = finance_forms.RecurrenceAmountForm(initial={"amount": recurrence.amount})
    status = 200
    if request.method == "POST":
        if not writable:
            raise Http404
        if "amount" in request.POST:
            form = finance_forms.RecurrenceAmountForm(request.POST)
            if _new_amount(request, recurrence, form):
                return redirect("med_finance:recurrence", organization_id, recurrence_id)
            status = 400
        else:
            wanted = request.POST.get("status", "")
            if wanted == "ended":  # Definitive: the confirmation says what it does first.
                return redirect("med_finance:recurrence_end", organization_id, recurrence_id)
            if wanted not in ("active", "paused"):
                raise Http404
            _run(
                request,
                lambda: _service().update_recurrence(
                    actor=request.user,
                    recurrence_id=recurrence_id,
                    changes=(("status", wanted),),
                    expected_revision=_revision(request),
                ),
                gettext("Conta retomada: as próximas voltam a ser criadas.")
                if wanted == "active"
                else gettext("Conta pausada: nenhuma nova é criada até você retomar."),
            )
            return redirect("med_finance:recurrence", organization_id, recurrence_id)
    bills = _service().bills(actor=request.user, recurrence_id=recurrence_id, page_size=60).items
    return render(
        request,
        "med_finance/recurrence.html",
        _context(
            organization_id,
            recurrence=recurrence,
            bills=bills,
            writable=writable,
            form=form,
            today=timezone.localdate(),
        ),
        status=status,
    )


def _describe_recurrence_end(request: HttpRequest, organization_id: UUID, recurrence_id: UUID) -> Any:
    """Ending is definitive (#466): what stops, what stays, and that pausing is enough for a while."""
    from .templatetags.med_finance_format import brl, recurrence_rule

    writable = any(item.writable for item in _wallets(request))
    recurrence = _recurrence_or_404(request, recurrence_id)
    if not writable or recurrence.status == "ended":
        raise Http404
    page = reverse("med_finance:recurrence", args=(organization_id, recurrence_id))
    consequences = [gettext("Nenhuma conta nova é criada.")]
    if recurrence.generated:
        consequences.append(
            ngettext(
                "A conta já criada continua como está.",
                "As %(count)d contas já criadas continuam como estão.",
                recurrence.generated,
            )
            % {"count": recurrence.generated}
        )
    consequences.append(gettext("Encerrada, ela não volta: para retomar, lance outra."))
    return Confirmation(
        title=gettext("Encerrar a conta que se repete"),
        eyebrow=recurrence.description,
        subject=gettext("%(supplier)s · %(amount)s · %(rule)s")
        % {
            "supplier": recurrence.supplier_name,
            "amount": brl(recurrence.amount),
            "rule": recurrence_rule(recurrence).lower(),
        },
        message="",
        consequences=tuple(consequences),
        submit_label=gettext("Encerrar recorrência"),
        cancel_url=page,
        hidden={"revision": recurrence.revision},
        template=CONFIRM_TEMPLATE,
        context={
            "organization_id": organization_id,
            "section": "payables",
            "instead": {
                "url": page,
                "label": gettext("Pausar por enquanto"),
                "icon": "player-pause",
                "fields": (("status", "paused"), ("revision", recurrence.revision)),
            }
            if recurrence.status == "active"
            else None,
        },
    )


@clinic_page()
@confirmation_step(_describe_recurrence_end)
@require_POST
def recurrence_end(request: HttpRequest, organization_id: UUID, recurrence_id: UUID) -> HttpResponse:
    if not any(item.writable for item in _wallets(request)):
        raise Http404
    _run(
        request,
        lambda: _service().update_recurrence(
            actor=request.user,
            recurrence_id=recurrence_id,
            changes=(("status", "ended"),),
            expected_revision=_revision(request),
        ),
        gettext("Conta encerrada: nenhuma nova será criada."),
    )
    return redirect("med_finance:recurrence", organization_id, recurrence_id)


# ------------------------------------------------------------------------------------ reports


@clinic_page()
def payables_report_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """What is left to pay by due date (#234, #466), the day itself apart; each band links to its bills."""
    _wallets(request)
    report = _service().payables(actor=request.user)
    bands = [
        {"band": item, "query": _bills_query(status=OUTSTANDING, due_from=item.due_from, due_to=item.due_to)}
        for item in report.schedule
    ]
    return render(request, "med_finance/payables_report.html", _context(organization_id, report=report, bands=bands))


def _payments_report(request: HttpRequest, start: Any, end: Any) -> Any:
    try:
        return _service().bill_payments_report(actor=request.user, start=start, end=end)
    except (NotFound, Forbidden):
        raise Http404 from None


@clinic_page()
def bill_payments_report_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """What the clinic paid in a period (#234, #466): every total and breakdown is the net the list shows."""
    from .templatetags.med_finance_format import brl

    _wallets(request)
    form, start, end = _report_period(request)

    def body() -> dict[str, Any]:
        report = _payments_report(request, start, end)
        count = sum(item.count for item in report.by_method)
        stats = [
            {
                "key": "net",
                "label": gettext("Saída"),
                "value": brl(report.net),
                "hint": ngettext("%(count)d pagamento", "%(count)d pagamentos", count) % {"count": count},
            },
            {
                "key": "interest",
                "label": gettext("Juros e multa"),
                "value": brl(report.interest),
                "hint": gettext("pagos a mais, já na saída"),
            },
            {
                "key": "discount",
                "label": gettext("Descontos"),
                "value": brl(report.discount),
                "hint": gettext("pagos a menos, já na saída"),
            },
        ]
        if report.reversed:
            stats.append(
                {
                    "key": "reversed",
                    "label": gettext("Estornado"),
                    "value": brl(report.reversed),
                    "hint": gettext("já fora da saída"),
                }
            )
        return {"report": report, "stats": stats, "breakdowns": month_files.bill_payments_breakdowns(report)}

    return report_page(
        request,
        organization_id,
        template="med_finance/bill_payments_report.html",
        body_template="med_finance/_bill_payments_body.html",
        title=gettext("Pagamentos"),
        form=form,
        period=(start, end),
        body=body,
    )


@clinic_page()
def bill_payments_report_csv(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The bill payments report as CSV: the same lines and totals as the page; the file name has the period only."""
    _wallets(request)
    _form, start, end = _report_period(request)
    if start is None:
        return bill_payments_report_view(request, organization_id=organization_id)
    return csv_response(month_files.bill_payments_csv(_payments_report(request, start, end)), "pagamentos", start, end)
