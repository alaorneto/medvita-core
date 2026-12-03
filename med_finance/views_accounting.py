"""Read-only accounting pages of the finance app (#246): entries and ledger statements.

Every read goes through ``FinanceService`` (backed by ``LedgerService`` on the default cash desk's
book). Who does not read the clinic's default book receives 404 on every route. Period errors
(invalid date, inverted range or more than 366 days) return 400 with the error on its field.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.translation import gettext
from django.views.decorators.http import require_GET

from applications.med_patients.service_api import clinic_page
from skeleton.service_api import Forbidden, InvalidInput, NotFound

from . import forms as finance_forms
from .service_api import FinanceService


def _service() -> FinanceService:
    return FinanceService()


def _month(day: date, back: int = 0) -> tuple[date, date]:
    """First and last day of the month of ``day``, ``back`` months earlier."""
    first = day.replace(day=1)
    for _step in range(back):
        first = (first - timedelta(days=1)).replace(day=1)
    following = (first + timedelta(days=32)).replace(day=1)
    return first, following - timedelta(days=1)


def _require_book(request: HttpRequest) -> Any:
    """The clinic's default ledger book for the actor; 404 for anyone who does not read it."""
    try:
        return _service().ledger_book(actor=request.user)
    except (NotFound, Forbidden):
        raise Http404 from None


def _period_form(request: HttpRequest) -> tuple[finance_forms.ReportPeriodForm, date | None, date | None]:
    """Period form and validated dates (current clinic month when no period parameter was sent)."""
    this_month = _month(timezone.localdate())
    if "start" not in request.GET and "end" not in request.GET:
        form = finance_forms.ReportPeriodForm(initial={"start": this_month[0], "end": this_month[1]}, auto_id="%s")
        return form, *this_month
    form = finance_forms.ReportPeriodForm(request.GET, auto_id="%s")
    if not form.is_valid():
        return form, None, None
    return form, form.cleaned_data["start"], form.cleaned_data["end"]


def _shortcuts(start: date | None, end: date | None, *, extra: dict[str, str] | None = None) -> list[dict[str, Any]]:
    today = timezone.localdate()
    base = extra or {}
    items = []
    for label, (first, last) in (
        (gettext("Este mês"), _month(today)),
        (gettext("Mês passado"), _month(today, back=1)),
    ):
        params = {**base, "start": first.isoformat(), "end": last.isoformat()}
        items.append(
            {
                "label": label,
                "query": urlencode(params),
                "current": start is not None and (start, end) == (first, last),
            }
        )
    return items


def _period_query(start: date | None, end: date | None) -> str:
    if start is None or end is None:
        return ""
    return urlencode({"start": start.isoformat(), "end": end.isoformat()})


def _entry_origin(organization_id: UUID, entry: Any, *, reads_payables: bool) -> dict[str, str]:
    """Human label (and optional in-app link) for the origin of a ledger entry."""
    rule_labels = {
        "med_finance.cash_supply": gettext("Suprimento de caixa"),
        "med_finance.cash_withdrawal": gettext("Sangria de caixa"),
    }
    if entry.rule in rule_labels:
        return {"label": rule_labels[entry.rule], "url": ""}
    if entry.source_table == "med_finance.charge":
        url = (
            reverse("med_finance:charge", args=(organization_id, entry.source_id))
            if entry.source_id is not None
            else ""
        )
        return {"label": gettext("Conta a receber"), "url": url}
    if entry.source_table == "med_finance.bill":
        url = (
            reverse("med_finance:bill", args=(organization_id, entry.source_id))
            if reads_payables and entry.source_id is not None
            else ""
        )
        return {"label": gettext("Conta a pagar"), "url": url}
    if entry.source_table == "med_finance.cashmovement":
        return {"label": gettext("Movimento de caixa"), "url": ""}
    kind_labels = {
        "manual": gettext("Lançamento manual"),
        "rule": gettext("Lançamento automático"),
        "accrual": gettext("Reconhecimento"),
        "settlement": gettext("Baixa de título"),
        "reversal": gettext("Estorno"),
        "opening": gettext("Abertura"),
    }
    return {"label": kind_labels.get(entry.kind, entry.kind), "url": ""}


def _reads_payables(request: HttpRequest) -> bool:
    try:
        return bool(_service().wallets(actor=request.user))
    except (NotFound, Forbidden):
        return False


def _context(organization_id: UUID, book: Any, tab: str, *, period_query: str = "", **extra: Any) -> dict[str, Any]:
    return {
        "organization_id": organization_id,
        "book": book,
        "accounting_tab": tab,
        "period_query": period_query,
        **extra,
    }


@require_GET
@clinic_page()
def entries_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Sealed entries of the clinic's book in a period (default: current clinic month, up to 366 days)."""
    book = _require_book(request)
    form, start, end = _period_form(request)
    cursor = request.GET.get("cursor") or None
    page = None
    status = 200
    if start is not None and end is not None:
        try:
            page = _service().ledger_entries(actor=request.user, start=start, end=end, cursor=cursor, page_size=50)
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            finance_forms.apply_service_errors(form, error)
            status = 400
    else:
        status = 400
    can_payables = _reads_payables(request) if page is not None else False
    rows = [
        {"entry": item, "origin": _entry_origin(organization_id, item, reads_payables=can_payables)}
        for item in (page.items if page is not None else ())
    ]
    next_query = ""
    if page is not None and page.next_cursor and start is not None and end is not None:
        next_query = urlencode({"start": start.isoformat(), "end": end.isoformat(), "cursor": page.next_cursor})
    return render(
        request,
        "med_finance/accounting_entries.html",
        _context(
            organization_id,
            book,
            "entries",
            period_query=_period_query(start, end),
            form=form,
            start=start,
            end=end,
            shortcuts=_shortcuts(start, end),
            rows=rows,
            has_results=page is not None,
            next_query=next_query,
        ),
        status=status,
    )


@require_GET
@clinic_page()
def entry_view(request: HttpRequest, organization_id: UUID, entry_id: UUID) -> HttpResponse:
    """Detail of one sealed entry: metadata, reversal link and debit/credit lines."""
    book = _require_book(request)
    try:
        entry = _service().ledger_entry(actor=request.user, entry_id=entry_id)
        accounts = {item.sysid: item for item in _service().ledger_accounts(actor=request.user)}
    except (NotFound, Forbidden):
        raise Http404 from None
    first, last = _month(entry.date)
    month_query = _period_query(first, last)
    lines = []
    for line in entry.lines:
        account = accounts.get(line.account_id)
        statement_url = (
            f"{reverse('med_finance:accounting_statement', args=(organization_id,))}"
            f"?{urlencode({'account': str(line.account_id), 'start': first.isoformat(), 'end': last.isoformat()})}"
        )
        lines.append({"line": line, "account": account, "statement_url": statement_url})
    return render(
        request,
        "med_finance/accounting_entry.html",
        _context(
            organization_id,
            book,
            "entries",
            period_query=month_query,
            entry=entry,
            origin=_entry_origin(organization_id, entry, reads_payables=_reads_payables(request)),
            lines=lines,
        ),
    )


@require_GET
@clinic_page()
def trial_balance_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Trial balance of the clinic's book in a period: every account, debits = credits."""
    book = _require_book(request)
    form, start, end = _period_form(request)
    report = None
    status = 200
    if start is not None and end is not None:
        try:
            report = _service().ledger_trial_balance(actor=request.user, start=start, end=end)
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            finance_forms.apply_service_errors(form, error)
            status = 400
    else:
        status = 400
    rows = []
    if report is not None:
        statement_base = reverse("med_finance:accounting_statement", args=(organization_id,))
        for row in report.rows:
            query = urlencode(
                {"account": str(row.account_id), "start": report.start.isoformat(), "end": report.end.isoformat()}
            )
            rows.append({"row": row, "statement_url": f"{statement_base}?{query}"})
    return render(
        request,
        "med_finance/accounting_trial_balance.html",
        _context(
            organization_id,
            book,
            "trial_balance",
            period_query=_period_query(start, end),
            form=form,
            report=report,
            rows=rows,
            shortcuts=_shortcuts(start, end),
        ),
        status=status,
    )


@require_GET
@clinic_page()
def income_statement_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Income statement (revenues minus expenses) of the clinic's book in a period."""
    book = _require_book(request)
    form, start, end = _period_form(request)
    report = None
    status = 200
    if start is not None and end is not None:
        try:
            report = _service().ledger_income_statement(actor=request.user, start=start, end=end)
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            finance_forms.apply_service_errors(form, error)
            status = 400
    else:
        status = 400
    rows = []
    if report is not None:
        statement_base = reverse("med_finance:accounting_statement", args=(organization_id,))
        for row in report.rows:
            query = urlencode(
                {"account": str(row.account_id), "start": report.start.isoformat(), "end": report.end.isoformat()}
            )
            rows.append({"row": row, "statement_url": f"{statement_base}?{query}"})
    return render(
        request,
        "med_finance/accounting_income_statement.html",
        _context(
            organization_id,
            book,
            "income_statement",
            period_query=_period_query(start, end),
            form=form,
            report=report,
            rows=rows,
            shortcuts=_shortcuts(start, end),
        ),
        status=status,
    )


@require_GET
@clinic_page()
def cash_flow_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Realized and forecast cash flow of the clinic's book in a period."""
    book = _require_book(request)
    form, start, end = _period_form(request)
    report = None
    status = 200
    if start is not None and end is not None:
        try:
            report = _service().ledger_cash_flow(actor=request.user, start=start, end=end)
        except (NotFound, Forbidden):
            raise Http404 from None
        except InvalidInput as error:
            finance_forms.apply_service_errors(form, error)
            status = 400
    else:
        status = 400
    return render(
        request,
        "med_finance/accounting_cash_flow.html",
        _context(
            organization_id,
            book,
            "cash_flow",
            period_query=_period_query(start, end),
            form=form,
            report=report,
            shortcuts=_shortcuts(start, end),
        ),
        status=status,
    )


@require_GET
@clinic_page()
def account_statement_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Ledger statement (razão) of one chosen account in a period, with opening and running balance."""
    book = _require_book(request)
    try:
        accounts = _service().ledger_accounts(actor=request.user)
    except (NotFound, Forbidden):
        raise Http404 from None
    accounts_by_id = {str(item.sysid): item for item in accounts}
    this_month = _month(timezone.localdate())
    has_query = any(key in request.GET for key in ("account", "start", "end"))
    report = None
    selected_account = None
    start: date | None = None
    end: date | None = None
    status = 200
    if not has_query:
        form = finance_forms.AccountStatementForm(
            initial={"start": this_month[0], "end": this_month[1]},
            accounts=accounts,
            auto_id="%s",
        )
        start, end = this_month
    elif "account" not in request.GET:
        # Navigating from another statement with ?start=...&end=... only: keep the period and prompt for the account.
        period_form = finance_forms.ReportPeriodForm(request.GET, auto_id="%s")
        if period_form.is_valid():
            start, end = period_form.cleaned_data["start"], period_form.cleaned_data["end"]
            form = finance_forms.AccountStatementForm(
                initial={"start": start, "end": end},
                accounts=accounts,
                auto_id="%s",
            )
        else:
            form = finance_forms.AccountStatementForm(request.GET, accounts=accounts, auto_id="%s")
            status = 400
    else:
        form = finance_forms.AccountStatementForm(request.GET, accounts=accounts, auto_id="%s")
        if form.is_valid():
            account_id = UUID(form.cleaned_data["account"])
            start, end = form.cleaned_data["start"], form.cleaned_data["end"]
            selected_account = accounts_by_id.get(str(account_id))
            cursor = request.GET.get("cursor") or None
            try:
                report = _service().ledger_account_statement(
                    actor=request.user,
                    account_id=account_id,
                    start=start,
                    end=end,
                    cursor=cursor,
                    page_size=50,
                )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                finance_forms.apply_service_errors(form, error)
                status = 400
        else:
            status = 400
    extra = {"account": str(selected_account.sysid)} if selected_account is not None else {}
    next_query = ""
    if report is not None and report.page.next_cursor and selected_account is not None:
        next_query = urlencode(
            {
                "account": str(selected_account.sysid),
                "start": report.start.isoformat(),
                "end": report.end.isoformat(),
                "cursor": report.page.next_cursor,
            }
        )
    return render(
        request,
        "med_finance/accounting_statement.html",
        _context(
            organization_id,
            book,
            "statement",
            period_query=_period_query(start, end),
            form=form,
            report=report,
            selected_account=selected_account,
            shortcuts=_shortcuts(start, end, extra=extra),
            next_query=next_query,
        ),
        status=status,
    )
