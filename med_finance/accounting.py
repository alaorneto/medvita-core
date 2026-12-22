"""Read-only accounting consultation on the clinic's default ledger book (#246).

Mixed into ``FinanceService`` (like ``PayablesService``): all calls delegate to ``ledger_bridge``,
which talks to ``skeleton_ledger.service_api.LedgerService``. Authorization is the ledger's own
(read on the book) narrowed to the book of the clinic's default cash desk; nonexistent and
unauthorized both answer ``NotFound``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext

from skeleton.service_api import InvalidInput, NotFound, Page, as_uuid, service_method

from .models import CashDesk

ACCOUNTING_MAX_DAYS = 366


# --------------------------------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class MonthPendingInfo:
    """What of a period still needs a look before its files go to the accountant (#466)."""

    open_sessions: int
    draft_charges: int
    overdue_bills: int
    overdue_amount: int


@dataclass(frozen=True, slots=True)
class LedgerBookInfo:
    """The clinic's default ledger book, as read through ``FinanceService`` (#246)."""

    sysid: UUID
    name: str
    currency: str
    basis: str
    locked_until: date | None


@dataclass(frozen=True, slots=True)
class LedgerAccountInfo:
    """One account of the chart of accounts of the clinic's book (#246)."""

    sysid: UUID
    code: str
    name: str
    kind: str
    parent_id: UUID | None
    is_group: bool
    is_active: bool


@dataclass(frozen=True, slots=True)
class LedgerEntryLineInfo:
    """One debit or credit line of a sealed ledger entry (#246)."""

    sysid: UUID
    account_id: UUID
    debit: int
    credit: int
    memo: str


@dataclass(frozen=True, slots=True)
class LedgerEntryInfo:
    """One sealed entry of the clinic's book, with its lines and reversal link (#246)."""

    sysid: UUID
    book_id: UUID
    year: int
    number: int
    date: date
    description: str
    kind: str
    rule: str
    source_app: str
    source_table: str
    source_id: UUID | None
    reverses_id: UUID | None
    reversed_by_id: UUID | None
    total: int
    digest: str
    lines: tuple[LedgerEntryLineInfo, ...]


@dataclass(frozen=True, slots=True)
class LedgerReportRow:
    """One account row of a trial balance or income statement (#246)."""

    account_id: UUID
    code: str
    name: str
    kind: str
    parent_id: UUID | None
    is_group: bool
    opening: int
    debit: int
    credit: int
    closing: int


@dataclass(frozen=True, slots=True)
class LedgerTrialBalance:
    """Trial balance of ``[start, end]``: every account, totals summing analytic accounts (#246)."""

    start: date
    end: date
    rows: tuple[LedgerReportRow, ...]
    total_debit: int
    total_credit: int


@dataclass(frozen=True, slots=True)
class LedgerIncomeStatement:
    """Revenue, expense and result of ``[start, end]`` (#246)."""

    start: date
    end: date
    revenue: int
    expense: int
    result: int
    rows: tuple[LedgerReportRow, ...]


@dataclass(frozen=True, slots=True)
class LedgerCashFlowMonth:
    """One month of the cash flow: realized and forecast inflows and outflows (#246)."""

    month: date
    realized_in: int
    realized_out: int
    forecast_in: int
    forecast_out: int


@dataclass(frozen=True, slots=True)
class LedgerCashFlow:
    """Realized and forecast cash flow of ``[start, end]`` (#246)."""

    start: date
    end: date
    opening: int
    realized_in: int
    realized_out: int
    closing: int
    forecast_in: int
    forecast_out: int
    months: tuple[LedgerCashFlowMonth, ...]


@dataclass(frozen=True, slots=True)
class LedgerStatementLine:
    """One line of an account statement with the running balance (#246)."""

    line_id: UUID
    entry_id: UUID
    date: date
    year: int
    number: int
    description: str
    memo: str
    debit: int
    credit: int
    balance: int


@dataclass(frozen=True, slots=True)
class LedgerAccountStatement:
    """Ledger statement of one account in ``[start, end]``, with opening balance and paginated lines (#246)."""

    account_id: UUID
    start: date
    end: date
    opening: int
    page: Page[LedgerStatementLine]


# --------------------------------------------------------------------------------------- helpers


def _book_id(actor: Any) -> UUID:
    """The ledger book of the default cash desk the actor reads; NotFound otherwise."""
    from skeleton.access.policies import authorized_queryset

    try:
        desk = (
            authorized_queryset(CashDesk, user=actor, action="read")
            .order_by("-is_default", "created_at", "sysid")
            .first()
        )
    except PermissionDenied:
        raise NotFound() from None
    if desk is None:
        raise NotFound()
    return desk.book_id


def _period(start: object, end: object) -> tuple[date, date]:
    """Validate an inclusive date window of at most 366 days (#246)."""
    for value, name in ((start, "start"), (end, "end")):
        if not isinstance(value, date) or isinstance(value, datetime):
            raise InvalidInput({name: [gettext("Informe uma data válida.")]})
    if end < start:
        raise InvalidInput({"end": [gettext("Use uma data igual ou depois de “De”.")]})
    if (end - start).days + 1 > ACCOUNTING_MAX_DAYS:
        raise InvalidInput({"end": [gettext("Use um período de até %(days)s dias.") % {"days": ACCOUNTING_MAX_DAYS}]})
    return start, end


def _entry_dto(item: Any) -> LedgerEntryInfo:
    return LedgerEntryInfo(
        sysid=item.sysid,
        book_id=item.book_id,
        year=item.year,
        number=item.number,
        date=item.date,
        description=item.description,
        kind=item.kind,
        rule=item.rule,
        source_app=item.source_app,
        source_table=item.source_table,
        source_id=item.source_id,
        reverses_id=item.reverses_id,
        reversed_by_id=item.reversed_by_id,
        total=item.total,
        digest=item.digest,
        lines=tuple(
            LedgerEntryLineInfo(line.sysid, line.account_id, line.debit, line.credit, line.memo) for line in item.lines
        ),
    )


def _row_dto(row: Any) -> LedgerReportRow:
    return LedgerReportRow(
        account_id=row.account_id,
        code=row.code,
        name=row.name,
        kind=row.kind,
        parent_id=row.parent_id,
        is_group=row.is_group,
        opening=row.opening,
        debit=row.debit,
        credit=row.credit,
        closing=row.closing,
    )


# --------------------------------------------------------------------------------------- service mixin


class AccountingService:
    """Read-only methods of ``FinanceService`` on the clinic's default ledger book (#246)."""

    @service_method(read_only=True, since="0.32.0")
    def month_pending(self, *, actor: Any, start: date, end: date) -> MonthPendingInfo:
        """What of a period still needs a look before its files go to the accountant (#466).

        Cash desks opened on a day of the period before today and never closed, charges due in it still in
        draft (not in the book yet) and bills due in it and before today with something left to pay. Each
        count is of what the actor reads.
        Autorização: leitura de um caixa e do livro dele; caixas e contas a pagar, os que o ator lê.
        Erros: NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido.
        Efeitos: nenhum.
        """
        from datetime import time, timedelta

        from django.db.models import Count, F, Sum

        from skeleton.access.policies import authorized_queryset

        from .models import Bill, CashSession, Charge
        from .service_api import _today, _zone

        first, last = _period(start, end)
        self.ledger_book(actor=actor)  # Who does not read the book gets nothing to check.
        today = _today(actor)
        yesterday = min(last, today - timedelta(days=1))
        zone = _zone(actor)
        sessions = authorized_queryset(CashSession, user=actor, action="read").filter(
            status=CashSession.Status.OPEN,
            opened_at__gte=datetime.combine(first, time(0), tzinfo=zone),
            opened_at__lt=datetime.combine(yesterday + timedelta(days=1), time(0), tzinfo=zone),
        )
        drafts = authorized_queryset(Charge, user=actor, action="read").filter(
            status=Charge.Status.DRAFT, due_date__gte=first, due_date__lte=last
        )
        overdue = (
            authorized_queryset(Bill, user=actor, action="read")
            .filter(
                status__in=(Bill.Status.OPEN, Bill.Status.PARTIALLY_PAID), due_date__gte=first, due_date__lte=yesterday
            )
            .aggregate(count=Count("sysid"), amount=Sum(F("amount") - F("paid_total")))
        )
        return MonthPendingInfo(sessions.count(), drafts.count(), overdue["count"], int(overdue["amount"] or 0))

    @service_method(read_only=True, since="0.8.0")
    def ledger_book(self, *, actor: Any) -> LedgerBookInfo:
        """The clinic's default ledger book, when the actor reads both a cash desk and the book (#246).

        Autorização: leitura de um caixa do financeiro e leitura do livro contábil padrão dele.
        Erros: NotFound sem caixa configurado ou sem leitura do livro; Unavailable com o livro
        contábil desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        book = ledger_bridge.book(actor, book_id=_book_id(actor))
        return LedgerBookInfo(book.sysid, book.name, book.currency, book.basis, book.locked_until)

    @service_method(read_only=True, since="0.8.0")
    def ledger_accounts(self, *, actor: Any) -> tuple[LedgerAccountInfo, ...]:
        """The chart of accounts of the clinic's default ledger book, by code (#246).

        Autorização: leitura de um caixa e leitura do livro contábil padrão dele.
        Erros: NotFound sem leitura do caixa ou do livro; Unavailable com o livro desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        rows = ledger_bridge.accounts(actor, book_id=_book_id(actor))
        return tuple(
            LedgerAccountInfo(
                item.sysid, item.code, item.name, item.kind, item.parent_id, item.is_group, item.is_active
            )
            for item in rows
        )

    @service_method(read_only=True, since="0.8.0")
    def ledger_entries(
        self,
        *,
        actor: Any,
        start: date,
        end: date,
        cursor: str | None = None,
        page_size: int = 50,
    ) -> Page[LedgerEntryInfo]:
        """Sealed entries of the clinic's book in ``[start, end]`` (at most 366 days), by date and number (#246).

        Autorização: leitura de um caixa e leitura do livro contábil padrão dele.
        Erros: NotFound sem leitura do caixa ou do livro; InvalidInput para período invertido, acima
        de 366 dias, data, cursor ou página inválidos; Unavailable com o livro desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        first, last = _period(start, end)
        page = ledger_bridge.entries(
            actor, book_id=_book_id(actor), start=first, end=last, cursor=cursor, page_size=page_size
        )
        return Page(
            items=tuple(_entry_dto(item) for item in page.items),
            next_cursor=page.next_cursor,
            page_size=page.page_size,
        )

    @service_method(read_only=True, since="0.8.0")
    def ledger_entry(self, *, actor: Any, entry_id: UUID) -> LedgerEntryInfo:
        """One sealed entry of the clinic's book with its lines and reversal reference (#246).

        Autorização: leitura de um caixa e leitura do livro contábil padrão dele.
        Erros: NotFound para lançamento inexistente, de outro livro, de outra organização ou sem
        leitura do livro; InvalidInput para ``entry_id`` inválido; Unavailable com o livro desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        identifier = as_uuid(entry_id, field="entry_id")
        return _entry_dto(ledger_bridge.entry(actor, book_id=_book_id(actor), entry_id=identifier))

    @service_method(read_only=True, since="0.8.0")
    def ledger_trial_balance(self, *, actor: Any, start: date, end: date) -> LedgerTrialBalance:
        """Trial balance of the clinic's book in ``[start, end]`` (at most 366 days) (#246).

        Autorização: leitura de um caixa e leitura do livro contábil padrão dele.
        Erros: NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido;
        Unavailable com o livro desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        first, last = _period(start, end)
        report = ledger_bridge.trial_balance(actor, book_id=_book_id(actor), start=first, end=last)
        return LedgerTrialBalance(
            start=report.start,
            end=report.end,
            rows=tuple(_row_dto(row) for row in report.rows),
            total_debit=report.total_debit,
            total_credit=report.total_credit,
        )

    @service_method(read_only=True, since="0.8.0")
    def ledger_income_statement(self, *, actor: Any, start: date, end: date) -> LedgerIncomeStatement:
        """Income statement (revenues minus expenses) of the clinic's book in ``[start, end]`` (#246).

        Autorização: leitura de um caixa e leitura do livro contábil padrão dele.
        Erros: NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido;
        Unavailable com o livro desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        first, last = _period(start, end)
        report = ledger_bridge.income_statement(actor, book_id=_book_id(actor), start=first, end=last)
        return LedgerIncomeStatement(
            start=report.start,
            end=report.end,
            revenue=report.revenue,
            expense=report.expense,
            result=report.result,
            rows=tuple(_row_dto(row) for row in report.rows),
        )

    @service_method(read_only=True, since="0.8.0")
    def ledger_cash_flow(self, *, actor: Any, start: date, end: date) -> LedgerCashFlow:
        """Realized and forecast cash flow of the clinic's book in ``[start, end]`` (#246).

        Autorização: leitura de um caixa e leitura do livro contábil padrão dele.
        Erros: NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido;
        Unavailable com o livro desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        first, last = _period(start, end)
        report = ledger_bridge.cash_flow(actor, book_id=_book_id(actor), start=first, end=last)
        return LedgerCashFlow(
            start=report.start,
            end=report.end,
            opening=report.opening,
            realized_in=report.realized_in,
            realized_out=report.realized_out,
            closing=report.closing,
            forecast_in=report.forecast_in,
            forecast_out=report.forecast_out,
            months=tuple(
                LedgerCashFlowMonth(
                    month=item.month,
                    realized_in=item.realized_in,
                    realized_out=item.realized_out,
                    forecast_in=item.forecast_in,
                    forecast_out=item.forecast_out,
                )
                for item in report.months
            ),
        )

    @service_method(read_only=True, since="0.8.0")
    def ledger_account_statement(
        self,
        *,
        actor: Any,
        account_id: UUID,
        start: date,
        end: date,
        cursor: str | None = None,
        page_size: int = 50,
    ) -> LedgerAccountStatement:
        """Ledger statement of one account of the clinic's book in ``[start, end]`` (#246).

        Autorização: leitura de um caixa e leitura do livro contábil padrão dele.
        Erros: NotFound para conta inexistente, de outro livro ou sem leitura do livro; InvalidInput
        para período, conta, cursor ou página inválidos; Unavailable com o livro desativado.
        Efeitos: nenhum.
        """
        from . import ledger_bridge

        identifier = as_uuid(account_id, field="account_id")
        first, last = _period(start, end)
        report = ledger_bridge.account_statement(
            actor,
            book_id=_book_id(actor),
            account_id=identifier,
            start=first,
            end=last,
            cursor=cursor,
            page_size=page_size,
        )
        return LedgerAccountStatement(
            account_id=report.account_id,
            start=report.start,
            end=report.end,
            opening=report.opening,
            page=Page(
                items=tuple(
                    LedgerStatementLine(
                        line_id=line.line_id,
                        entry_id=line.entry_id,
                        date=line.date,
                        year=line.year,
                        number=line.number,
                        description=line.description,
                        memo=line.memo,
                        debit=line.debit,
                        credit=line.credit,
                        balance=line.balance,
                    )
                    for line in report.page.items
                ),
                next_cursor=report.page.next_cursor,
                page_size=report.page.page_size,
            ),
        )
