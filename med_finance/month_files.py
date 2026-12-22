"""The files of the month for the accountant (#466), and the CSV of each report.

Each report is written once, here: its page's "Exportar CSV" and the download of the month give the same
lines and totals. Separated by semicolons, amounts with a decimal comma, UTF-8 with the mark a spreadsheet
looks for. A file never carries a patient's data and its name has only the subject and the period.

``month_files`` gives what the actor may read of a period: the reports of this app, each authorized by its
own service method, then the files other apps registered (``register_month_files``). Nothing is read until
``MonthFile.read()``.
"""

from __future__ import annotations

import csv
import io
import logging
import zipfile
from collections.abc import Callable, Iterable
from datetime import date
from typing import Any

from django.utils.translation import gettext

from .extension import MonthFile, provided
from .service_api import FinanceService

logger = logging.getLogger(__name__)

# One download holds a month: a year of every report would not fit the time of a request.
MONTH_FILES_MAX_DAYS = 31
# The entries written in one file, read 100 at a time; past it the file says it was cut.
MAX_ENTRIES = 5000
# A cell a spreadsheet would run as a formula.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n")


class MonthFileFailed(Exception):
    """A file of the month could not be written: the download is refused whole, never handed over without it."""

    def __init__(self, label: str) -> None:
        super().__init__(label)
        self.label = label


def cell(value: Any) -> str:
    """A text as a spreadsheet shows it: one that starts as a formula is quoted."""
    text = str(value)
    return "'" + text if text.startswith(FORMULA_START) else text


def reais(amount: int) -> str:
    """Centavos as the number a Brazilian spreadsheet reads: "1234,56", with no sign of the currency."""
    sign = "-" if amount < 0 else ""
    return f"{sign}{abs(amount) // 100},{abs(amount) % 100:02d}"


def _csv(rows: Iterable[Iterable[Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerows([[str(value) for value in row] for row in rows])
    return ("\ufeff" + buffer.getvalue()).encode()


def _day(day: date) -> str:
    return day.strftime("%d/%m/%Y")


# --------------------------------------------------------------------------------------- each report


def receipts_csv(report: Any) -> bytes:
    """The receipts report (#216): the same lines and totals as its page, no patient data."""
    from django.utils import timezone

    from .templatetags.med_finance_format import finance_label

    rows: list[Any] = [
        (
            gettext("Data"),
            gettext("Hora"),
            gettext("Conta"),
            gettext("Forma de pagamento"),
            gettext("Situação"),
            gettext("Profissional"),
            gettext("Tipo de atendimento"),
            gettext("Valor"),
        )
    ]
    for line in report.lines:
        local = timezone.localtime(line.received_at)
        rows.append(
            (
                _day(local.date()),
                local.strftime("%H:%M"),
                cell(line.charge_code),
                finance_label(line.method, "method"),
                finance_label(line.status, "payment_status"),
                cell(line.professional),
                cell(line.kind),
                reais(line.amount),
            )
        )
    rows += [
        (),
        (gettext("Recebido (bruto)"), reais(report.gross)),
        (gettext("Estornado"), reais(report.reversed)),
        (gettext("Líquido"), reais(report.net)),
    ]
    for title, items in (
        (gettext("Por forma de pagamento"), [(finance_label(i.method, "method"), i) for i in report.by_method]),
        (gettext("Por profissional"), [(cell(i.label), i) for i in report.by_professional]),
        (gettext("Por tipo de atendimento"), [(cell(i.label), i) for i in report.by_kind]),
    ):
        rows += [(), (title, gettext("Pagamentos"), gettext("Líquido"))]
        rows += [(label, item.count, reais(item.amount)) for label, item in items]
    rows += [
        (),
        (gettext("Contas emitidas"), report.charges_issued, reais(report.charged)),
        (gettext("Contas canceladas"), report.cancelled, reais(report.cancelled_total)),
    ]
    if report.truncated:
        rows += [(), (gettext("Linhas limitadas às primeiras; os totais contam todos os pagamentos."),)]
    return _csv(rows)


def bill_payments_breakdowns(report: Any) -> tuple[tuple[str, Any], ...]:
    """The breakdowns of the bill payments, with their titles: the page and the CSV use the same."""
    return (
        (gettext("Por categoria"), report.by_category),
        (gettext("Por forma de pagamento"), report.by_method),
        (gettext("Por fornecedor"), report.by_supplier),
    )


def bill_payments_csv(report: Any) -> bytes:
    """The bill payments of a period (#234): the same lines and totals as its page."""
    from .templatetags.med_finance_format import expense_category, finance_label

    rows: list[Any] = [
        (
            gettext("Pago em"),
            gettext("Conta a pagar"),
            gettext("Fornecedor"),
            gettext("Categoria"),
            gettext("Forma de pagamento"),
            gettext("Situação"),
            gettext("Valor"),
            gettext("Juros e multa"),
            gettext("Desconto"),
            gettext("Saída"),
        )
    ]
    rows += [
        (
            _day(line.paid_on),
            cell(line.bill_code),
            cell(line.supplier_name),
            cell(expense_category(line.category)),
            finance_label(line.method, "bill_method"),
            finance_label(line.status, "bill_payment_status"),
            reais(line.amount),
            reais(line.interest_amount),
            reais(line.discount_amount),
            reais(line.outflow),
        )
        for line in report.lines
    ]
    rows += [
        (),
        (gettext("Pago (principal)"), reais(report.paid)),
        (gettext("Juros e multa"), reais(report.interest)),
        (gettext("Descontos"), reais(report.discount)),
        (gettext("Saída (bruta)"), reais(report.outflow)),
        (gettext("Estornado"), reais(report.reversed)),
        (gettext("Saída líquida"), reais(report.net)),
    ]
    for title, items in bill_payments_breakdowns(report):
        rows += [(), (title, gettext("Pagamentos"), gettext("Saída líquida"))]
        rows += [(cell(item.label), item.count, reais(item.amount)) for item in items]
    if report.more:
        rows += [(), (gettext("Linhas limitadas às primeiras; os totais contam todos os pagamentos."),)]
    return _csv(rows)


def income_statement_csv(report: Any) -> bytes:
    """Revenue, expense and result of a period, by account."""
    kinds = {"revenue": gettext("Receita"), "expense": gettext("Despesa")}
    rows: list[Any] = [(gettext("Conta"), gettext("Nome"), gettext("Tipo"), gettext("Valor"))]
    rows += [(cell(row.code), cell(row.name), kinds.get(row.kind, row.kind), reais(row.closing)) for row in report.rows]
    rows += [
        (),
        (gettext("Receitas"), reais(report.revenue)),
        (gettext("Despesas"), reais(report.expense)),
        (gettext("Resultado"), reais(report.result)),
    ]
    return _csv(rows)


def trial_balance_csv(report: Any) -> bytes:
    """Every account of the book in a period; the totals sum the accounts that take entries."""
    rows: list[Any] = [
        (
            gettext("Conta"),
            gettext("Nome"),
            gettext("Saldo anterior"),
            gettext("Débito"),
            gettext("Crédito"),
            gettext("Saldo final"),
        )
    ]
    rows += [
        (cell(row.code), cell(row.name), reais(row.opening), reais(row.debit), reais(row.credit), reais(row.closing))
        for row in report.rows
    ]
    rows += [(), (gettext("Total"), "", "", reais(report.total_debit), reais(report.total_credit))]
    return _csv(rows)


def cash_flow_csv(report: Any) -> bytes:
    """What came in and went out by month, and what the open charges and bills foresee."""
    rows: list[Any] = [
        (gettext("Saldo inicial"), reais(report.opening)),
        (),
        (
            gettext("Mês"),
            gettext("Entradas"),
            gettext("Saídas"),
            gettext("Entradas previstas"),
            gettext("Saídas previstas"),
        ),
    ]
    rows += [
        (
            item.month.strftime("%m/%Y"),
            reais(item.realized_in),
            reais(item.realized_out),
            reais(item.forecast_in),
            reais(item.forecast_out),
        )
        for item in report.months
    ]
    return _csv(rows)


def entries_csv(actor: Any, start: date, end: date) -> bytes:
    """The sealed entries of the book in a period, one row per debit or credit line."""
    service = FinanceService()
    accounts = {item.sysid: item for item in service.ledger_accounts(actor=actor)}
    rows: list[Any] = [
        (
            gettext("Lançamento"),
            gettext("Data"),
            gettext("Histórico"),
            gettext("Conta"),
            gettext("Nome"),
            gettext("Débito"),
            gettext("Crédito"),
        )
    ]
    count, cursor = 0, None
    while True:
        page = service.ledger_entries(actor=actor, start=start, end=end, cursor=cursor, page_size=100)
        for entry in page.items:
            for line in entry.lines:
                account = accounts.get(line.account_id)
                rows.append(
                    (
                        f"{entry.year}/{entry.number}",
                        _day(entry.date),
                        cell(entry.description),
                        cell(account.code) if account is not None else "",
                        cell(account.name) if account is not None else "",
                        reais(line.debit) if line.debit else "",
                        reais(line.credit) if line.credit else "",
                    )
                )
        count += len(page.items)
        cursor = page.next_cursor
        if not cursor:
            break
        if count >= MAX_ENTRIES:
            rows += [(), (gettext("Lançamentos limitados aos primeiros %(count)s.") % {"count": count},)]
            break
    return _csv(rows)


# --------------------------------------------------------------------------------------- the month


def _own_files(actor: Any, start: date, end: date, reads: Callable[[str], bool]) -> list[MonthFile]:
    service = FinanceService()
    period = {"actor": actor, "start": start, "end": end}
    suffix = f"{start.isoformat()}-a-{end.isoformat()}.csv"
    found = [
        MonthFile(
            f"resultado-{suffix}",
            gettext("Resultado"),
            lambda: income_statement_csv(service.ledger_income_statement(**period)),
        ),
        MonthFile(
            f"balancete-{suffix}",
            gettext("Balancete"),
            lambda: trial_balance_csv(service.ledger_trial_balance(**period)),
        ),
        MonthFile(f"lancamentos-{suffix}", gettext("Lançamentos"), lambda: entries_csv(actor, start, end)),
        MonthFile(
            f"fluxo-de-caixa-{suffix}",
            gettext("Fluxo de caixa"),
            lambda: cash_flow_csv(service.ledger_cash_flow(**period)),
        ),
    ]
    if reads("desks"):
        found.append(
            MonthFile(
                f"recebimentos-{suffix}",
                gettext("Recebimentos"),
                lambda: receipts_csv(service.receipts_report(**period)),
            )
        )
    if reads("wallets"):
        found.append(
            MonthFile(
                f"pagamentos-{suffix}",
                gettext("Pagamentos"),
                lambda: bill_payments_csv(service.bill_payments_report(**period)),
            )
        )
    return found


def month_files(actor: Any, start: date, end: date) -> list[MonthFile]:
    """The files of a period the actor may download, ours first; the caller already read the book."""
    service = FinanceService()
    readers = {"desks": service.desks, "wallets": service.wallets}
    found = _own_files(actor, start, end, lambda name: bool(readers[name](actor=actor)))
    names = {item.filename for item in found}
    for answer in provided("month_files", actor=actor, start=start, end=end):
        for item in answer:
            # Two files of the same name would hide one another in the download.
            if isinstance(item, MonthFile) and item.filename not in names:
                names.add(item.filename)
                found.append(item)
    return found


def read_file(item: MonthFile) -> bytes:
    """The bytes of a file; a failure is logged by its kind only and refuses the download."""
    from django.db import transaction

    try:
        with transaction.atomic():
            return item.read()
    except Exception as exc:  # noqa: BLE001 - one file's failure becomes a message, never a broken download
        logger.warning("med_finance.month_file_failed", extra={"error": type(exc).__name__})
        raise MonthFileFailed(str(item.label)) from None


def month_archive(files: Iterable[MonthFile]) -> bytes:
    """Every file in one ZIP, or ``MonthFileFailed``: an accountant never gets a month with a file missing."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in files:
            archive.writestr(item.filename, read_file(item))
    return buffer.getvalue()
