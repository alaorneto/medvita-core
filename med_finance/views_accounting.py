"""Read-only accounting pages of the finance app (#246): the result of the month, with its files for the
accountant (#466), and the entries and statements of the ledger.

Every read goes through ``FinanceService`` (backed by ``LedgerService`` on the default cash desk's
book). Who does not read the clinic's default book receives 404 on every route. Period errors
(invalid date, inverted range or more than 366 days) return 400 with the error on its field.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.translation import gettext, ngettext
from django.views.decorators.http import require_GET

from applications.med_patients.service_api import clinic_page
from skeleton.service_api import Forbidden, InvalidInput, NotFound

from . import forms as finance_forms
from . import month_files
from .extension import MonthCheck, provided
from .service_api import FinanceService
from .views import _month, period_shortcuts, report_page


def _is_local(url: str) -> bool:
    """Whether another app's address is a path of this site, never another host."""
    return url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts=None)


def _service() -> FinanceService:
    return FinanceService()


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
            shortcuts=period_shortcuts(start, end, today=timezone.localdate()),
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


def _account_rows(organization_id: UUID, report: Any) -> list[dict[str, Any]]:
    """The accounts of a report, each with the way to its ledger statement in the same period."""
    base = reverse("med_finance:accounting_statement", args=(organization_id,))
    period = {"start": report.start.isoformat(), "end": report.end.isoformat()}
    return [
        {"row": row, "statement_url": f"{base}?{urlencode({'account': str(row.account_id), **period})}"}
        for row in report.rows
    ]


@require_GET
@clinic_page()
def trial_balance_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Trial balance of the clinic's book in a period: every account, debits = credits."""
    book = _require_book(request)
    form, start, end = _period_form(request)

    def body() -> dict[str, Any]:
        report = _report(request, "ledger_trial_balance", start, end)
        return {"report": report, "rows": _account_rows(organization_id, report)}

    return report_page(
        request,
        organization_id,
        template="med_finance/accounting_trial_balance.html",
        body_template="med_finance/_trial_balance_body.html",
        title=gettext("Balancete"),
        form=form,
        period=(start, end),
        body=body,
        book=book,
        accounting_tab="trial_balance",
    )


def _report(request: HttpRequest, name: str, start: date | None, end: date | None) -> Any:
    """A report of the book by its service method; the period was already checked by the form."""
    try:
        return getattr(_service(), name)(actor=request.user, start=start, end=end)
    except (NotFound, Forbidden, InvalidInput):
        raise Http404 from None


# ------------------------------------------------------------------- the result and the month (#466)


def _previous_month(start: date, end: date) -> tuple[date, date] | None:
    """The month before the one shown, to compare with; ``None`` for a period that is not one month."""
    return _month(start, back=1) if start.day == 1 and _month(start)[1] == end else None


def _month_checks(request: HttpRequest, organization_id: UUID, start: date, end: date) -> list[dict[str, Any]]:
    """What still needs a look before the files go to the accountant: ours first, then what other apps say."""
    from .templatetags.med_finance_format import brl

    pending = _service().month_pending(actor=request.user, start=start, end=end)
    rows = []
    if pending.open_sessions:
        rows.append(
            {
                "title": ngettext(
                    "%(count)d caixa de um dia anterior ainda aberto",
                    "%(count)d caixas de dias anteriores ainda abertos",
                    pending.open_sessions,
                )
                % {"count": pending.open_sessions},
                "detail": gettext("O dinheiro contado só entra na conferência quando o caixa fecha."),
                "url": reverse("med_finance:sessions", args=(organization_id,)),
                "icon": "warning",
                "tone": "warning",
                "action": gettext("Ver os caixas"),
            }
        )
    if pending.draft_charges:
        rows.append(
            {
                "title": ngettext(
                    "%(count)d conta a receber em rascunho",
                    "%(count)d contas a receber em rascunho",
                    pending.draft_charges,
                )
                % {"count": pending.draft_charges},
                "detail": gettext("Um rascunho não entra no resultado até ser confirmado."),
                "url": reverse("med_finance:charges", args=(organization_id,))
                + "?"
                + urlencode({"status": "draft", "due_from": start.isoformat(), "due_to": end.isoformat()}),
                "icon": "warning",
                "tone": "warning",
                "action": gettext("Ver os rascunhos"),
            }
        )
    if pending.overdue_bills:
        until = min(end, timezone.localdate() - timedelta(days=1))
        rows.append(
            {
                "title": ngettext(
                    "%(count)d conta a pagar vencida sem pagamento registrado",
                    "%(count)d contas a pagar vencidas sem pagamento registrado",
                    pending.overdue_bills,
                )
                % {"count": pending.overdue_bills},
                "detail": gettext("Falta pagar %(amount)s. Se já saiu do banco, registre o pagamento.")
                % {"amount": brl(pending.overdue_amount)},
                "url": reverse("med_finance:bills", args=(organization_id,))
                + "?"
                + urlencode({"status": "outstanding", "due_from": start.isoformat(), "due_to": until.isoformat()}),
                "icon": "warning",
                "tone": "warning",
                "action": gettext("Abrir as contas"),
            }
        )
    for answer in provided("month_checks", actor=request.user, start=start, end=end):
        for item in answer:
            if isinstance(item, MonthCheck) and _is_local(item.url):
                rows.append(
                    {
                        "title": item.label,
                        "detail": item.detail,
                        "url": item.url,
                        "icon": "warning",
                        "tone": "warning",
                        "action": item.action or gettext("Conferir"),
                    }
                )
    for row in rows:
        row["action"] = {"label": row["action"], "url": row["url"], "subject": row["title"]}
    return rows


def _fits_a_download(start: date, end: date) -> bool:
    return (end - start).days < month_files.MONTH_FILES_MAX_DAYS


@require_GET
@clinic_page()
def income_statement_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The result of a period, what still needs a look and the files for the accountant (#466)."""
    from .templatetags.med_finance_format import brl, month_label

    book = _require_book(request)
    form, start, end = _period_form(request)

    def body() -> dict[str, Any]:
        report = _report(request, "ledger_income_statement", start, end)
        before = _previous_month(start, end)
        previous = _report(request, "ledger_income_statement", *before) if before is not None else None

        def stat(key: str, label: str) -> dict[str, Any]:
            hint = f"{month_label(before[0])}: {brl(getattr(previous, key))}" if before is not None else ""
            return {"key": key, "label": label, "value": brl(getattr(report, key)), "hint": hint}

        found: dict[str, Any] = {
            "report": report,
            "rows": _account_rows(organization_id, report),
            "stats": [
                stat("revenue", gettext("Receitas")),
                stat("expense", gettext("Despesas")),
                stat("result", gettext("Resultado")),
            ],
            "checks": _month_checks(request, organization_id, start, end),
        }
        if _fits_a_download(start, end):
            found["files"] = month_files.month_files(request.user, start, end)
        return found

    return report_page(
        request,
        organization_id,
        template="med_finance/accounting_income_statement.html",
        body_template="med_finance/_income_statement_body.html",
        title=gettext("Resultado"),
        form=form,
        period=(start, end),
        body=body,
        book=book,
        accounting_tab="income_statement",
        downloads=start is not None and _fits_a_download(start, end),
        until_today=start is not None and start <= timezone.localdate() <= end,
    )


def _files_period(request: HttpRequest) -> tuple[date, date]:
    """The period of a download; 404 without one that fits it (the page never links to such a period)."""
    form = finance_forms.ReportPeriodForm(request.GET, auto_id="%s")
    if not form.is_valid() or not _fits_a_download(form.cleaned_data["start"], form.cleaned_data["end"]):
        raise Http404
    return form.cleaned_data["start"], form.cleaned_data["end"]


def _download(
    request: HttpRequest, organization_id: UUID, start: date, end: date, name: str, content: Callable[[], bytes]
) -> HttpResponse:
    """A file as an attachment, or back to the result saying which one could not be written."""
    try:
        data = content()
    except month_files.MonthFileFailed as error:
        messages.error(
            request,
            gettext("Não foi possível montar o arquivo “%(name)s”. Nada foi baixado: tente de novo em instantes.")
            % {"name": error.label},
        )
        page = reverse("med_finance:accounting_income_statement", args=(organization_id,))
        return redirect(f"{page}?{_period_query(start, end)}")
    types = {"csv": "text/csv; charset=utf-8", "pdf": "application/pdf", "zip": "application/zip"}
    response = HttpResponse(data, content_type=types.get(name.rsplit(".", 1)[-1], "application/octet-stream"))
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
@clinic_page()
def month_files_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Every file of the month in one ZIP (#466): the reports the person reads and the files of other apps."""
    _require_book(request)
    start, end = _files_period(request)
    files = month_files.month_files(request.user, start, end)
    name = f"contabilidade-{start.isoformat()}-a-{end.isoformat()}.zip"
    return _download(request, organization_id, start, end, name, lambda: month_files.month_archive(files))


@require_GET
@clinic_page()
def month_file_view(request: HttpRequest, organization_id: UUID, filename: str) -> HttpResponse:
    """One file of the month; only a name the list of that period has."""
    _require_book(request)
    start, end = _files_period(request)
    item = next((f for f in month_files.month_files(request.user, start, end) if f.filename == filename), None)
    if item is None:
        raise Http404
    return _download(request, organization_id, start, end, filename, lambda: month_files.read_file(item))


@require_GET
@clinic_page()
def cash_flow_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """What came in and went out of the clinic's money in a period, and what the open bills foresee."""
    from .templatetags.med_finance_format import brl

    book = _require_book(request)
    form, start, end = _period_form(request)

    def body() -> dict[str, Any]:
        report = _report(request, "ledger_cash_flow", start, end)
        today = timezone.localdate()
        closing = gettext("Saldo de hoje") if start <= today <= end else gettext("Saldo final")
        stats = [
            {"key": "opening", "label": gettext("Saldo inicial"), "value": brl(report.opening)},
            {"key": "in", "label": gettext("Entradas"), "value": brl(report.realized_in)},
            {"key": "out", "label": gettext("Saídas"), "value": brl(report.realized_out)},
            {"key": "closing", "label": closing, "value": brl(report.closing)},
        ]
        return {"report": report, "stats": stats}

    return report_page(
        request,
        organization_id,
        template="med_finance/accounting_cash_flow.html",
        body_template="med_finance/_cash_flow_body.html",
        title=gettext("Fluxo de caixa"),
        form=form,
        period=(start, end),
        body=body,
        book=book,
        accounting_tab="cash_flow",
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
            shortcuts=period_shortcuts(start, end, today=timezone.localdate(), extra=extra),
            next_query=next_query,
        ),
        status=status,
    )
