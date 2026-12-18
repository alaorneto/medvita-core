"""Accounts payable of the finance app (ADR-006): the clinic's wallet, suppliers, bills and payments.

The methods are part of ``FinanceService`` (``service_api.py`` mixes ``PayablesService`` in), so
other apps keep importing only the service API. Everything here works on the models of the
payables wallet, a container of its own: the reception, who works at the cash desk, does not read
it. ``ledger_bridge`` is still the only module that calls the ledger: a bill is a payable title
whose source is the bill and whose party is only the supplier's ``sysid``, never a name or a
document. A bill paid in cash comes out of an open session of a cash desk, and lowers the cash
expected there.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from django.utils import timezone
from django.utils.translation import gettext

from skeleton.service_api import Conflict, InvalidInput, NotFound, Page, as_uuid, paginate, request_memo, service_method
from skeleton.service_api.files import AttachmentInfo

from . import common
from .models import Bill, BillPayment, BillRecurrence, CashDesk, CashSession, PayableWallet, Supplier

WALLET_TABLE = "med_finance.payablewallet"
RECURRENCE_HORIZON_DAYS = 30
MAX_INSTALLMENTS = 120
MAX_OCCURRENCES_PER_RUN = 200


# --------------------------------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class WalletInfo:
    """The accounts payable of the clinic: a container; ``writable`` says the actor creates and pays bills."""

    sysid: UUID
    name: str
    book_id: UUID
    is_default: bool
    writable: bool
    revision: int


@dataclass(frozen=True, slots=True)
class ExpenseCategory:
    """An expense category of the bills: the account key of the ledger and its label."""

    code: str
    label: str


@dataclass(frozen=True, slots=True)
class SupplierDueInfo:
    """Due state of open payable bills for one supplier (#394): never carries money amounts."""

    supplier_id: UUID
    state: str
    earliest_due: date


@dataclass(frozen=True, slots=True)
class SupplierInfo:
    """Who the clinic pays; ``name``, ``document``, ``pix_key``, ``phone`` and ``email`` are personal data."""

    sysid: UUID
    wallet_id: UUID
    name: str
    document: str
    pix_key: str
    phone: str
    email: str
    note: str
    is_active: bool
    revision: int


@dataclass(frozen=True, slots=True)
class BillInfo:
    """A bill of the clinic; ``balance`` is what is left to pay (the principal, without interest)."""

    sysid: UUID
    wallet_id: UUID
    code: str
    supplier_id: UUID
    supplier_name: str
    description: str
    category: str
    amount: int
    paid_total: int
    balance: int
    issue_date: date
    due_date: date
    status: str
    document_number: str
    barcode: str
    series: UUID | None
    installment_number: int
    installment_count: int
    recurrence_id: UUID | None
    origin_app: str
    origin_key: str
    ledger_title: UUID | None
    note: str
    cancelled_at: datetime | None
    cancel_reason: str
    cancelled_by_id: UUID | None
    revision: int


@dataclass(frozen=True, slots=True)
class BillPaymentInfo:
    """A payment of a bill; ``outflow`` is what left the account: amount + interest - discount."""

    sysid: UUID
    bill_id: UUID
    method: str
    amount: int
    interest_amount: int
    discount_amount: int
    outflow: int
    paid_on: date
    paid_at: datetime
    session_id: UUID | None
    paid_by_id: UUID
    status: str
    reversed_at: datetime | None
    reversed_by_id: UUID | None
    reverse_reason: str
    revision: int


@dataclass(frozen=True, slots=True)
class BillDetail:
    """A bill with its payments; ``writable`` says the actor pays, reverses and cancels it."""

    bill: BillInfo
    payments: tuple[BillPaymentInfo, ...]
    writable: bool


@dataclass(frozen=True, slots=True)
class RecurrenceInfo:
    """A bill that repeats; ``pending`` is how many bills are due to be generated up to 30 days ahead."""

    sysid: UUID
    wallet_id: UUID
    supplier_id: UUID
    supplier_name: str
    description: str
    category: str
    amount: int
    day_of_month: int
    interval_months: int
    start_date: date
    end_date: date | None
    max_occurrences: int | None
    status: str
    generated_until: date | None
    generated: int
    revision: int


@dataclass(frozen=True, slots=True)
class DueBucket:
    """One bucket of the bills to pay; ``due_from`` and ``due_to`` (both included, ``None`` = open) are its due dates."""

    name: str
    amount: int
    count: int
    due_from: date | None = None
    due_to: date | None = None


@dataclass(frozen=True, slots=True)
class PayablesReport:
    """The balance of the open bills on a day, by due date: overdue by age, due in 7 days, later."""

    as_of: date
    buckets: tuple[DueBucket, ...]
    total: int


@dataclass(frozen=True, slots=True)
class PaymentBreakdown:
    """One row of a breakdown of the bill payments: a category, a method or a supplier, with the net outflow."""

    key: str
    label: str
    amount: int
    count: int


@dataclass(frozen=True, slots=True)
class BillPaymentLine:
    """One bill payment of the period: the bill's code, the supplier's name and the amounts."""

    payment_id: UUID
    paid_on: date
    bill_id: UUID
    bill_code: str
    supplier_name: str
    category: str
    method: str
    status: str
    amount: int
    interest_amount: int
    discount_amount: int
    outflow: int


@dataclass(frozen=True, slots=True)
class BillPaymentsReport:
    """The bill payments of a period of days (by the day paid), up to 366 days.

    ``paid`` is every payment's principal in the period, ``interest`` and ``discount`` theirs,
    ``outflow`` what left the accounts (paid + interest - discount); ``reversed`` is the outflow of
    those reversed since and ``net`` the outflow that stands, which every breakdown adds up to.
    ``lines`` has up to 5,000 payments; ``more`` says there were more (the totals count them all).
    """

    start: date
    end: date
    paid: int
    interest: int
    discount: int
    outflow: int
    reversed: int
    net: int
    by_category: tuple[PaymentBreakdown, ...]
    by_method: tuple[PaymentBreakdown, ...]
    by_supplier: tuple[PaymentBreakdown, ...]
    lines: tuple[BillPaymentLine, ...]
    more: bool


def wallet_info(row: PayableWallet, *, writable: bool) -> WalletInfo:
    return WalletInfo(row.sysid, row.name, row.book_id, row.is_default, writable, row.revision)


def supplier_info(row: Supplier) -> SupplierInfo:
    return SupplierInfo(
        row.sysid,
        row.wallet_id,
        row.name,
        row.document,
        row.pix_key,
        row.phone,
        row.email,
        row.note,
        row.is_active,
        row.revision,
    )


def bill_info(row: Bill) -> BillInfo:
    return BillInfo(
        row.sysid,
        row.wallet_id,
        row.code,
        row.supplier_id,
        row.supplier.name,
        row.description,
        row.category,
        row.amount,
        row.paid_total,
        row.amount - row.paid_total if row.status != Bill.Status.CANCELLED else 0,
        row.issue_date,
        row.due_date,
        row.status,
        row.document_number,
        row.barcode,
        row.series,
        row.installment_number,
        row.installment_count,
        row.recurrence_id,
        row.origin_app,
        row.origin_key,
        row.ledger_title,
        row.note,
        row.cancelled_at,
        row.cancel_reason,
        row.cancelled_by_id,
        row.revision,
    )


def bill_payment_info(row: BillPayment) -> BillPaymentInfo:
    return BillPaymentInfo(
        row.sysid,
        row.bill_id,
        row.method,
        row.amount,
        row.interest_amount,
        row.discount_amount,
        row.amount + row.interest_amount - row.discount_amount,
        row.paid_on,
        row.paid_at,
        row.session_id,
        row.paid_by_id,
        row.status,
        row.reversed_at,
        row.reversed_by_id,
        row.reverse_reason,
        row.revision,
    )


# ------------------------------------------------------------------------------------ helpers


def expense_categories() -> tuple[ExpenseCategory, ...]:
    from .registration import EXPENSE_CATEGORIES

    return tuple(ExpenseCategory(f"{common.APP_LABEL}.{name}", gettext(label)) for name, label, _ in EXPENSE_CATEGORIES)


def category_label(code: str) -> str:
    return {item.code: item.label for item in expense_categories()}.get(code, code)


def _category(value: object, field: str = "category") -> str:
    if value not in {item.code for item in expense_categories()}:
        raise InvalidInput({field: [gettext("Escolha uma categoria de despesa.")]})
    return str(value)


def _text(value: object, field: str, limit: int, *, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        message = gettext("Informe até %(limit)s caracteres.") if required else gettext("Use até %(limit)s caracteres.")
        raise InvalidInput({field: [message % {"limit": limit}]})
    return value.strip()


def _day(value: object, field: str) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise InvalidInput({field: [gettext("Informe uma data.")]})
    return value


def _supplier_values(values: dict[str, Any]) -> dict[str, Any]:
    from .validators import digits, valid_tax_id

    clean: dict[str, Any] = {}
    if "name" in values:
        clean["name"] = _text(values["name"], "name", 200, required=True)
    if "document" in values:
        document = digits(values["document"]) if isinstance(values["document"], str) else None
        if document is None or not valid_tax_id(document):
            message = (
                gettext("Informe o CPF (11 dígitos) ou o CNPJ (14 dígitos).")
                if document is None or len(document) not in (11, 14)
                else gettext("Os dígitos verificadores não batem. Confira o número.")
            )
            raise InvalidInput({"document": [message]})
        clean["document"] = document
    for name, limit in (("pix_key", 140), ("phone", 30), ("email", 200), ("note", 300)):
        if name in values:
            clean[name] = _text(values[name], name, limit)
    if "is_active" in values:
        if type(values["is_active"]) is not bool:
            raise InvalidInput({"is_active": [gettext("Use verdadeiro ou falso.")]})
        clean["is_active"] = values["is_active"]
    return clean


def _unique_document(wallet_id: UUID, document: str, exclude: UUID | None = None) -> None:
    if not document:
        return
    rows = Supplier.objects.filter(wallet_id=wallet_id, document=document)
    if exclude is not None:
        rows = rows.exclude(pk=exclude)
    if rows.exists():
        raise InvalidInput({"document": [gettext("Já existe um fornecedor com este CPF ou CNPJ.")]})


def add_months(day: date, months: int, day_of_month: int | None = None) -> date:
    """``day`` moved ``months`` ahead, on ``day_of_month`` (or its own day), the last day of shorter months."""
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    wanted = day_of_month or day.day
    return date(year, month, min(wanted, calendar.monthrange(year, month)[1]))


def split_installments(amount: int, count: int) -> list[int]:
    """``count`` installments of ``amount`` in whole centavos; the remainder goes to the last one."""
    share = amount // count
    return [share] * (count - 1) + [amount - share * (count - 1)]


def _wallet(actor: Any, wallet_id: object, *, write: bool = False) -> PayableWallet:
    from .service_api import _default

    return _default(actor, PayableWallet, wallet_id, field="wallet_id", write=write)


def _bill(actor: Any, bill_id: object, *, write: bool = False, lock: bool = False) -> Bill:
    return common.row(actor, Bill, bill_id, field="bill_id", write=write, lock=lock)


def _bill_detail(actor: Any, bill: Bill) -> BillDetail:
    from skeleton.access.policies import authorized_queryset

    from .service_api import _writable_ids

    payments = authorized_queryset(BillPayment, user=actor, action="read").filter(bill=bill)
    return BillDetail(
        bill_info(bill),
        tuple(bill_payment_info(row) for row in payments.order_by("paid_at", "sysid")),
        bill.wallet_id in _writable_ids(actor, PayableWallet),
    )


def _publish_bill(actor: Any, suffix: str, row: Bill) -> None:
    from skeleton.service_api.events import EventService

    EventService().publish(
        actor=actor,
        event_type=f"med_finance.bill_{suffix}",
        record_id=row.pk,
        data=(
            ("code", row.code),
            ("wallet", str(row.wallet_id)),
            ("supplier", str(row.supplier_id)),
            ("status", row.status),
            ("amount", row.amount),
            ("origin_app", row.origin_app),
            ("origin_key", row.origin_key),
        ),
    )


def _publish_bill_payment(actor: Any, suffix: str, row: BillPayment) -> None:
    from skeleton.service_api.events import EventService

    EventService().publish(
        actor=actor,
        event_type=f"med_finance.bill_payment_{suffix}",
        record_id=row.pk,
        data=(("bill", str(row.bill_id)), ("method", row.method), ("amount", row.amount), ("status", row.status)),
    )


def _new_bill(
    actor: Any,
    *,
    sysid: UUID,
    wallet: PayableWallet,
    supplier: Supplier,
    description: str,
    category: str,
    amount: int,
    issue_date: date,
    due_date: date,
    document_number: str = "",
    barcode: str = "",
    note: str = "",
    series: UUID | None = None,
    installment: tuple[int, int] = (1, 1),
    recurrence: BillRecurrence | None = None,
    origin: tuple[str, str] = ("", ""),
) -> Bill:
    """Number the bill, save it and create its payable title; publishes ``bill_created``."""
    from skeleton.access.policies import require_parent_action
    from skeleton.service_api.sequences import SequenceService

    from . import ledger_bridge
    from .registration import BILL_SEQUENCE
    from .service_api import _ledger_errors

    require_parent_action(Bill, wallet, user=actor, action="create")
    number = SequenceService().next_number(actor=actor, key=BILL_SEQUENCE)
    bill = Bill(
        sysid=sysid,
        organization_id=wallet.organization_id,
        wallet=wallet,
        code=number.formatted,
        supplier=supplier,
        description=description,
        category=category,
        amount=amount,
        issue_date=issue_date,
        due_date=due_date,
        document_number=document_number,
        barcode=barcode,
        note=note,
        series=series,
        installment_number=installment[0],
        installment_count=installment[1],
        recurrence=recurrence,
        origin_app=origin[0],
        origin_key=origin[1],
    )
    bill.save()
    with _ledger_errors():
        bill.ledger_title = ledger_bridge.create_payable_title(
            actor,
            bill=bill,
            description=gettext("Conta a pagar %(code)s") % {"code": bill.code},
            idempotency_key=f"med_finance:bill:{bill.pk}",
        )
    bill.save(update_fields={"ledger_title"})
    _publish_bill(actor, "created", bill)
    return bill


def _occurrences(recurrence: BillRecurrence, until: date) -> list[date]:
    """The due dates of the recurrence up to ``until`` that have no bill yet, oldest first."""
    if recurrence.status != BillRecurrence.Status.ACTIVE:
        return []
    taken = set(Bill.objects.filter(recurrence=recurrence).values_list("due_date", flat=True))
    count = len(taken)
    found: list[date] = []
    step = 0
    while len(found) < MAX_OCCURRENCES_PER_RUN:
        due = add_months(recurrence.start_date, step * recurrence.interval_months, recurrence.day_of_month)
        step += 1
        if due < recurrence.start_date:
            continue
        if due > until or (recurrence.end_date is not None and due > recurrence.end_date):
            break
        if due in taken:
            continue
        if recurrence.max_occurrences is not None and count + len(found) >= recurrence.max_occurrences:
            break
        found.append(due)
    return found


def _recurrence_info(row: BillRecurrence) -> RecurrenceInfo:
    return RecurrenceInfo(
        row.sysid,
        row.wallet_id,
        row.supplier_id,
        row.supplier.name,
        row.description,
        row.category,
        row.amount,
        row.day_of_month,
        row.interval_months,
        row.start_date,
        row.end_date,
        row.max_occurrences,
        row.status,
        row.generated_until,
        Bill.objects.filter(recurrence=row).count(),
        row.revision,
    )


def _recurrence_values(values: dict[str, Any]) -> dict[str, Any]:
    from .service_api import _amount

    clean: dict[str, Any] = {}
    if "description" in values:
        clean["description"] = _text(values["description"], "description", 200, required=True)
    if "amount" in values:
        clean["amount"] = _amount(values["amount"], positive=True)
    if "day_of_month" in values:
        day = values["day_of_month"]
        if type(day) is not int or not 1 <= day <= 31:
            raise InvalidInput({"day_of_month": [gettext("Use um dia de 1 a 31.")]})
        clean["day_of_month"] = day
    if "end_date" in values:
        clean["end_date"] = None if values["end_date"] is None else _day(values["end_date"], "end_date")
    if "max_occurrences" in values:
        limit = values["max_occurrences"]
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 600):
            raise InvalidInput({"max_occurrences": [gettext("Use de 1 a 600 contas.")]})
        clean["max_occurrences"] = limit
    return clean


def bill_cash_payments(session: CashSession) -> int:
    """What the bills paid in cash took out of the session, without the reversed ones."""
    from django.db.models import F, Sum

    total = BillPayment.objects.filter(session=session, status="registered").aggregate(
        total=Sum(F("amount") + F("interest_amount") - F("discount_amount"))
    )
    return int(total["total"] or 0)


# ------------------------------------------------------------------------------------ service


class PayablesService:
    """The accounts payable methods of ``FinanceService`` (mixed in by ``service_api``)."""

    # ------------------------------------------------------------------ wallet and suppliers

    @service_method(read_only=False, since="0.6.0")
    def setup_payables(
        self,
        *,
        actor: Any,
        wallet_name: str = "",
        writer_group_ids: tuple[UUID, ...] = (),
        reader_group_ids: tuple[UUID, ...] = (),
        idempotency_key: str,
    ) -> WalletInfo:
        """Create the default accounts payable wallet and prepare the ledger book for it (#230).

        Autorização: a capacidade ``access.manage``, ``create`` na tabela de carteiras de contas a
        pagar e a gestão do livro contábil padrão (que é criado se não existir).
        Erros: Forbidden; InvalidInput para nome inválido ou mais de 20 grupos;
        Conflict("already_set_up") com uma carteira padrão criada por outra chave; Unavailable com
        o livro contábil desativado.
        Efeitos: prepara o livro como o ``setup`` do caixa (idempotente) com o cartão de crédito da
        clínica e as categorias de despesa; cria a carteira padrão (privada, do ator), dá ao papel
        ``member`` leitura e alteração da tabela, concede leitura aos grupos de leitura e leitura e
        alteração aos de escrita. A mesma chave devolve a já criada.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService
        from skeleton.tenancy.context import current_context

        from . import ledger_bridge
        from .service_api import Forbidden, _grant, _name

        key = common.key(idempotency_key)
        label = _name(wallet_name or gettext("Contas a pagar"), "wallet_name")
        writers = common.group_ids(writer_group_ids, "writer_group_ids")
        readers = tuple(
            group for group in common.group_ids(reader_group_ids, "reader_group_ids") if group not in writers
        )
        common.require_access_manager(actor)
        if not has_table_permission(PayableWallet, user=actor, action="create"):
            raise Forbidden()
        wallet_id = common.deterministic_id("wallet", actor, key)
        existing = PayableWallet.objects.filter(pk=wallet_id).first()
        if existing is not None:
            return wallet_info(existing, writable=True)
        if PayableWallet.objects.filter(is_default=True).exists():
            raise Conflict("already_set_up")
        book_id, accounts = ledger_bridge.setup_payables_book(actor)
        wallet = PayableWallet(
            sysid=wallet_id,
            organization_id=current_context().organization_id,
            owner_id=actor.pk,
            visibility=PayableWallet.Visibility.PRIVATE,
            name=label,
            book_id=book_id,
            payment_accounts=accounts,
            is_default=True,
        )
        wallet.save()
        AccessService().grant_member_table_access(actor=actor, table_key=WALLET_TABLE, actions=("read", "update"))
        _grant(actor, WALLET_TABLE, wallet.pk, writers + readers, ("read",))
        _grant(actor, WALLET_TABLE, wallet.pk, writers, ("update",))
        return wallet_info(wallet, writable=True)

    @service_method(read_only=True, since="0.6.0")
    def wallets(self, *, actor: Any) -> tuple[WalletInfo, ...]:
        """The accounts payable wallets the actor reads, the default first.

        Autorização: leitura de cada carteira; sem a permissão na tabela (as contas a pagar ainda não
        configuradas), nenhuma.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset, has_table_permission

        from .service_api import _writable_ids

        if not has_table_permission(PayableWallet, user=actor, action="read"):
            return ()
        rows = authorized_queryset(PayableWallet, user=actor, action="read").order_by("-is_default", "name", "sysid")
        writable = _writable_ids(actor, PayableWallet)
        return tuple(wallet_info(row, writable=row.pk in writable) for row in rows[:100])

    @service_method(read_only=True, since="0.6.0")
    def expense_categories(self, *, actor: Any) -> tuple[ExpenseCategory, ...]:
        """The expense categories of the bills: the account keys of the finance app in the ledger.

        Autorização: nenhuma além do contrato (a lista é fixa).
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return expense_categories()

    @service_method(read_only=True, since="0.6.0")
    def suppliers(
        self, *, actor: Any, wallet_id: UUID | None = None, active: bool | None = None, query: str = ""
    ) -> tuple[SupplierInfo, ...]:
        """The suppliers of the wallets the actor reads, by name; ``query`` finds by name or document.

        Autorização: leitura da carteira.
        Erros: InvalidInput para busca de mais de 100 caracteres.
        Efeitos: nenhum.
        """
        from django.db.models import Q

        from skeleton.access.policies import authorized_queryset

        from .validators import digits

        text = _text(query, "query", 100)
        rows = authorized_queryset(Supplier, user=actor, action="read")
        if wallet_id is not None:
            rows = rows.filter(wallet_id=as_uuid(wallet_id, field="wallet_id"))
        if active is not None:
            rows = rows.filter(is_active=bool(active))
        if text:
            match = Q(name__icontains=text)
            if digits(text):
                match |= Q(document__startswith=digits(text))
            rows = rows.filter(match)
        return tuple(supplier_info(row) for row in rows.order_by("name", "sysid")[:500])

    @service_method(read_only=True, since="0.6.0")
    def supplier(self, *, actor: Any, supplier_id: UUID) -> SupplierInfo:
        """A supplier.

        Autorização: leitura da carteira.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        return supplier_info(common.row(actor, Supplier, supplier_id, field="supplier_id", write=False))

    @service_method(read_only=True, since="0.20.0")
    def suppliers_by_id(self, *, actor: Any, supplier_ids: tuple[UUID, ...]) -> tuple[SupplierInfo, ...]:
        """Up to 50 suppliers by id in one read (#392), in the order asked.

        A supplier that does not exist, is of another organization or that the actor does not read
        is left out, the same way for the three; one repeated in ``supplier_ids`` comes once.
        Autorização: leitura de cada carteira.
        Erros: InvalidInput para mais de 50 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if not isinstance(supplier_ids, tuple) or len(supplier_ids) > 50:
            raise InvalidInput({"supplier_ids": [gettext("Informe até 50 fornecedores.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="supplier_ids") for item in supplier_ids))
        if not wanted:
            return ()

        def load() -> tuple[SupplierInfo, ...]:
            rows = {
                row.pk: row for row in authorized_queryset(Supplier, user=actor, action="read").filter(pk__in=wanted)
            }
            return tuple(supplier_info(rows[pk]) for pk in wanted if pk in rows)

        return request_memo("med_finance.suppliers_by_id", (wanted, getattr(actor, "pk", None)), load)

    @service_method(read_only=True, since="0.20.0")
    def suppliers_due(
        self, *, actor: Any, supplier_ids: tuple[UUID, ...], on: date | None = None
    ) -> tuple[SupplierDueInfo, ...]:
        """Due state of open bills due on or before ``on`` (default: clinic's today) for up to 20 suppliers (#394).

        Returns only suppliers with at least one overdue (``"overdue"``) or due-today
        (``"due_today"``) readable bill, in the order asked. Never returns money amounts.
        Autorização: leitura de cada carteira.
        Erros: InvalidInput para mais de 20 fornecedores, identificador inválido ou data inválida.
        Efeitos: nenhum.
        """
        from django.db.models import Min

        from applications.med_patients.service_api import clinic_today
        from skeleton.access.policies import authorized_queryset

        if not isinstance(supplier_ids, tuple) or len(supplier_ids) > 20:
            raise InvalidInput({"supplier_ids": [gettext("Informe até 20 fornecedores.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="supplier_ids") for item in supplier_ids))
        if on is not None and (not isinstance(on, date) or isinstance(on, datetime)):
            raise InvalidInput({"on": [gettext("Informe uma data.")]})
        if not wanted:
            return ()
        day = clinic_today(actor=actor) if on is None else on
        actor_pk = getattr(actor, "pk", None)

        def load() -> tuple[SupplierDueInfo, ...]:
            rows = (
                authorized_queryset(Bill, user=actor, action="read")
                .filter(
                    supplier_id__in=wanted,
                    status__in=(Bill.Status.OPEN, Bill.Status.PARTIALLY_PAID),
                    due_date__lte=day,
                )
                .values("supplier_id")
                .annotate(earliest_due=Min("due_date"))
            )
            found = []
            for row in rows:
                due = row["earliest_due"]
                state = "overdue" if due < day else "due_today"
                found.append(SupplierDueInfo(row["supplier_id"], state, due))
            return tuple(found)

        batch = request_memo("med_finance.suppliers_due", (frozenset(wanted), day, actor_pk), load)
        by_supplier = {info.supplier_id: info for info in batch}
        return tuple(by_supplier[pk] for pk in wanted if pk in by_supplier)

    @service_method(read_only=False, since="0.6.0")
    def add_supplier(
        self,
        *,
        actor: Any,
        name: str,
        document: str = "",
        pix_key: str = "",
        phone: str = "",
        email: str = "",
        note: str = "",
        wallet_id: UUID | None = None,
        idempotency_key: str,
    ) -> SupplierInfo:
        """Add a supplier (a company or a person) to the wallet (the default one without ``wallet_id``).

        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; InvalidInput para nome, CPF ou CNPJ inválido ou já cadastrado na
        carteira, ou texto longo demais.
        Efeitos: grava o fornecedor. A mesma chave devolve o já criado.
        """
        from skeleton.access.policies import require_parent_action

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("supplier", actor, key)
        existing = Supplier.objects.filter(pk=sysid).first()
        if existing is not None:
            return supplier_info(existing)
        values = _supplier_values(
            {"name": name, "document": document, "pix_key": pix_key, "phone": phone, "email": email, "note": note}
        )
        wallet = _wallet(actor, wallet_id, write=True)
        require_parent_action(Supplier, wallet, user=actor, action="create")
        _unique_document(wallet.pk, values["document"])
        row = Supplier(sysid=sysid, organization_id=wallet.organization_id, wallet=wallet, **values)
        row.save()
        return supplier_info(row)

    @service_method(read_only=False, since="0.6.0")
    def update_supplier(
        self, *, actor: Any, supplier_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> SupplierInfo:
        """Change a supplier's data or deactivate it (``is_active`` false); a supplier is never deleted.

        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; InvalidInput para campo desconhecido ou valor inválido;
        Conflict("stale_revision").
        Efeitos: grava as mudanças; as contas já lançadas não mudam.
        """
        values = common.changes_dict(changes)
        common.refuse_unknown(values, ("name", "document", "pix_key", "phone", "email", "note", "is_active"))
        clean = _supplier_values(values)
        row = common.row(actor, Supplier, supplier_id, field="supplier_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if "document" in clean:
            _unique_document(row.wallet_id, clean["document"], exclude=row.pk)
        common.apply_changes(row, clean)
        return supplier_info(row)

    # ------------------------------------------------------------------ bills

    @service_method(read_only=False, since="0.6.0")
    def create_bill(
        self,
        *,
        actor: Any,
        supplier_id: UUID,
        description: str,
        category: str,
        amount: int,
        due_date: date,
        idempotency_key: str,
        issue_date: date | None = None,
        installments: int = 1,
        document_number: str = "",
        barcode: str = "",
        note: str = "",
        origin_app: str = "",
        origin_key: str = "",
    ) -> tuple[BillInfo, ...]:
        """Create a bill of the supplier's wallet, a payable title in the ledger; or N installments of it.

        With ``installments`` N (2 to 120), the amount is split in N bills of one ``series``, due
        month by month from ``due_date``, the remainder of the centavos in the last one, and the
        description ends with "(n/N)". With ``origin_app`` (a registered bill origin) and
        ``origin_key``, the same origin returns the same bills.
        Autorização: alteração na carteira do fornecedor.
        Erros: NotFound; Forbidden; InvalidInput para fornecedor inativo, categoria, valor, datas,
        parcelas, textos ou origem não registrada; Conflict("ledger_rejected").
        Efeitos: grava as contas e cria o título a pagar de cada uma no livro (sem nome nem
        documento do fornecedor, só ``party_ref``); publica ``bill_created`` por conta. A mesma
        chave devolve as já criadas.
        """
        import uuid

        from .extension import bill_origin
        from .service_api import _amount, _today

        key = common.key(idempotency_key)
        if origin_app or origin_key:
            if bill_origin(origin_app) is None:
                raise InvalidInput({"origin_app": [gettext("Origem de conta a pagar não registrada.")]})
            if not isinstance(origin_key, str) or not 1 <= len(origin_key) <= 80:
                raise InvalidInput({"origin_key": [gettext("Informe a chave da origem (até 80 caracteres).")]})
            existing = Bill.objects.filter(origin_app=origin_app, origin_key=origin_key).select_related("supplier")
            if existing:
                return tuple(bill_info(row) for row in existing.order_by("installment_number"))
        first_id = common.deterministic_id("bill", actor, key)
        found = Bill.objects.filter(pk=first_id).first()
        if found is not None:
            rows = Bill.objects.filter(series=found.series) if found.series else Bill.objects.filter(pk=found.pk)
            return tuple(bill_info(row) for row in rows.select_related("supplier").order_by("installment_number"))
        label = _text(description, "description", 190, required=True)
        kind = _category(category)
        total = _amount(amount, positive=True)
        due = _day(due_date, "due_date")
        issued = _today(actor) if issue_date is None else _day(issue_date, "issue_date")
        if type(installments) is not int or not 1 <= installments <= MAX_INSTALLMENTS:
            raise InvalidInput({"installments": [gettext("Use de 1 a 120 parcelas.")]})
        if installments > total:
            raise InvalidInput({"installments": [gettext("Cada parcela precisa de ao menos um centavo.")]})
        number = _text(document_number, "document_number", 60)
        line = _text(barcode, "barcode", 60)
        remark = _text(note, "note", 300)
        supplier = common.row(actor, Supplier, supplier_id, field="supplier_id", write=True)
        if not supplier.is_active:
            raise InvalidInput({"supplier_id": [gettext("O fornecedor está desativado.")]})
        wallet = _wallet(actor, supplier.wallet_id, write=True)
        series = uuid.uuid5(first_id, "series") if installments > 1 else None
        bills = []
        for index, share in enumerate(split_installments(total, installments), start=1):
            text = label if installments == 1 else f"{label} ({index}/{installments})"
            bills.append(
                _new_bill(
                    actor,
                    sysid=first_id if index == 1 else uuid.uuid5(first_id, f"installment-{index}"),
                    wallet=wallet,
                    supplier=supplier,
                    description=text,
                    category=kind,
                    amount=share,
                    issue_date=issued,
                    due_date=add_months(due, index - 1, due.day),
                    document_number=number,
                    barcode=line if index == 1 else "",
                    note=remark,
                    series=series,
                    installment=(index, installments),
                    origin=(origin_app, origin_key) if index == 1 else ("", ""),
                )
            )
        return tuple(bill_info(row) for row in bills)

    @service_method(read_only=True, since="0.6.0")
    def bill(self, *, actor: Any, bill_id: UUID) -> BillDetail:
        """A bill with its payments.

        Autorização: leitura da carteira.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        return _bill_detail(actor, _bill(actor, bill_id))

    @service_method(read_only=True, since="0.6.0")
    def bills(
        self,
        *,
        actor: Any,
        status: str | None = None,
        outstanding: bool = False,
        start: date | None = None,
        end: date | None = None,
        supplier_id: UUID | None = None,
        category: str = "",
        series: UUID | None = None,
        recurrence_id: UUID | None = None,
        code: str = "",
        cursor: str | None = None,
        page_size: int = 50,
    ) -> Page[BillInfo]:
        """The bills of the wallets the actor reads, by due date (the oldest first).

        ``outstanding`` keeps the bills with a balance to pay (open or partially paid); ``start``
        and ``end`` bound the due date, both included.
        Autorização: leitura de cada carteira.
        Erros: InvalidInput para situação, datas, categoria, número, cursor ou tamanho inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(Bill, user=actor, action="read").select_related("supplier")
        if status is not None:
            if status not in Bill.Status.values:
                raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
            rows = rows.filter(status=status)
        if type(outstanding) is not bool:
            raise InvalidInput({"outstanding": [gettext("Informe verdadeiro ou falso.")]})
        if outstanding:
            rows = rows.filter(status__in=(Bill.Status.OPEN, Bill.Status.PARTIALLY_PAID))
        for value, name, lookup in ((start, "start", "due_date__gte"), (end, "end", "due_date__lte")):
            if value is not None:
                rows = rows.filter(**{lookup: _day(value, name)})
        if supplier_id is not None:
            rows = rows.filter(supplier_id=as_uuid(supplier_id, field="supplier_id"))
        if category:
            rows = rows.filter(category=_category(category))
        if series is not None:
            rows = rows.filter(series=as_uuid(series, field="series"))
        if recurrence_id is not None:
            rows = rows.filter(recurrence_id=as_uuid(recurrence_id, field="recurrence_id"))
        code = _text(code, "code", 20)
        if code:
            rows = rows.filter(code=code.upper())
        return paginate(
            rows.order_by("due_date", "code", "sysid"),
            convert=bill_info,
            cursor=cursor,
            page_size=page_size,
            key=("due_date", "code", "sysid"),
        )

    @service_method(read_only=True, since="0.6.0")
    def bills_for_origin(self, *, actor: Any, origin_app: str, origin_key: str) -> tuple[BillInfo, ...]:
        """The bills another app created for one of its records (a payout, for example).

        Autorização: leitura da carteira.
        Erros: InvalidInput para origem não registrada.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        from .extension import bill_origin

        if bill_origin(origin_app) is None:
            raise InvalidInput({"origin_app": [gettext("Origem de conta a pagar não registrada.")]})
        rows = authorized_queryset(Bill, user=actor, action="read").filter(origin_app=origin_app, origin_key=origin_key)
        return tuple(bill_info(row) for row in rows.select_related("supplier").order_by("installment_number"))

    @service_method(read_only=False, since="0.6.0")
    def cancel_bill(self, *, actor: Any, bill_id: UUID, reason: str, expected_revision: int) -> BillDetail:
        """Cancel a bill with no active payment (reverse them first); its title is cancelled in the ledger.

        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; InvalidInput sem motivo; Conflict("cancelled") para conta já
        cancelada, Conflict("has_payments") com pagamento ativo, Conflict("stale_revision"),
        Conflict("ledger_rejected").
        Efeitos: grava quando, quem e por quê, cancela o título e publica ``bill_cancelled``.
        """
        from . import ledger_bridge
        from .service_api import _ledger_errors

        why = _text(reason, "reason", 200, required=True)
        bill = _bill(actor, bill_id, write=True, lock=True)
        common.check_revision(bill, expected_revision)
        if bill.status == Bill.Status.CANCELLED:
            raise Conflict("cancelled", gettext("A conta a pagar já está cancelada."))
        if BillPayment.objects.filter(bill=bill, status="registered").exists():
            raise Conflict("has_payments", gettext("Estorne os pagamentos antes de cancelar a conta a pagar."))
        if bill.ledger_title:
            with _ledger_errors():
                ledger_bridge.cancel_title(actor, title_id=bill.ledger_title, reason=why)
        common.apply_changes(
            bill,
            {
                "status": Bill.Status.CANCELLED,
                "cancelled_at": timezone.now(),
                "cancel_reason": why,
                "cancelled_by_id": actor.pk,
            },
        )
        _publish_bill(actor, "cancelled", bill)
        return _bill_detail(actor, bill)

    @service_method(read_only=False, since="0.6.0")
    def pay_bill(
        self,
        *,
        actor: Any,
        bill_id: UUID,
        method: str,
        amount: int,
        expected_revision: int,
        idempotency_key: str,
        interest_amount: int = 0,
        discount_amount: int = 0,
        paid_on: date | None = None,
        desk_id: UUID | None = None,
    ) -> BillPaymentInfo:
        """Pay a bill, all or part of it, and settle its title from the book account of the method.

        ``amount`` is the principal (up to the balance); ``interest_amount`` (interest and fine) and
        ``discount_amount`` change only what leaves the account. Cash comes out of the open session
        of the desk (the default one without ``desk_id``) and lowers the cash expected there.
        Autorização: alteração na carteira; no dinheiro, também alteração no caixa.
        Erros: NotFound; Forbidden; InvalidInput para forma, valor acima do saldo, juros, desconto
        maior que o valor ou data no futuro; Conflict("not_open") para conta paga ou cancelada;
        Conflict("no_open_session") no dinheiro sem caixa aberto; Conflict("insufficient_cash") no
        dinheiro acima do esperado no caixa; Conflict("stale_revision") com a revisão da conta;
        Conflict("ledger_rejected"). Recusado, nada muda.
        Efeitos: grava o pagamento e a baixa no livro, atualiza o total pago e a situação, publica
        ``bill_payment_registered`` e, ao quitar, ``bill_paid``. A mesma chave devolve o já registrado.
        """
        from skeleton.access.policies import require_parent_action

        from . import ledger_bridge
        from .service_api import _amount, _container, _default, _expected_cash, _ledger_errors, _today

        key = common.key(idempotency_key)
        if method not in BillPayment.Method.values:
            raise InvalidInput({"method": [gettext("Forma de pagamento desconhecida.")]})
        value = _amount(amount, positive=True)
        interest = _amount(interest_amount, "interest_amount")
        discount = _amount(discount_amount, "discount_amount")
        if discount >= value + interest:
            raise InvalidInput({"discount_amount": [gettext("O desconto precisa ser menor que o valor pago.")]})
        today = _today(actor)
        day = today if paid_on is None else _day(paid_on, "paid_on")
        if day > today:
            raise InvalidInput({"paid_on": [gettext("O pagamento não pode ter data no futuro.")]})
        sysid = common.deterministic_id("bill-payment", actor, key)
        existing = BillPayment.objects.filter(pk=sysid).first()
        if existing is not None:
            return bill_payment_info(existing)
        bill = _bill(actor, bill_id, write=True, lock=True)
        common.check_revision(bill, expected_revision)
        if bill.status not in (Bill.Status.OPEN, Bill.Status.PARTIALLY_PAID):
            raise Conflict("not_open", gettext("Só uma conta a pagar em aberto recebe pagamento."))
        if value > bill.amount - bill.paid_total:
            raise InvalidInput({"amount": [gettext("O valor passa o saldo da conta a pagar.")]})
        desk = session = None
        if method == BillPayment.Method.CASH:
            desk = _default(actor, CashDesk, desk_id, field="desk_id", write=True)
            _container(actor, CashDesk, desk.pk, field="desk_id", write=True, lock=True)
            session = CashSession.objects.filter(desk=desk, status="open").select_for_update().first()
            if session is None:
                raise Conflict("no_open_session", gettext("Abra o caixa antes de pagar em dinheiro."))
            if value + interest - discount > _expected_cash(session):
                raise Conflict("insufficient_cash", gettext("O pagamento é maior que o dinheiro esperado no caixa."))
        require_parent_action(BillPayment, bill, user=actor, action="create")
        payment = BillPayment(
            sysid=sysid,
            organization_id=bill.organization_id,
            bill=bill,
            method=method,
            amount=value,
            interest_amount=interest,
            discount_amount=discount,
            paid_on=day,
            paid_at=timezone.now(),
            session=session,
            paid_by_id=actor.pk,
        )
        payment.save()
        with _ledger_errors():
            payment.ledger_settlement = ledger_bridge.settle_payable(
                actor,
                bill=bill,
                method=method,
                amount=value,
                interest=interest,
                discount=discount,
                on=day,
                desk=desk,
                idempotency_key=f"med_finance:bill-payment:{payment.pk}",
            )
        payment.save(update_fields={"ledger_settlement"})
        bill.paid_total += value
        bill.status = Bill.Status.PAID if bill.paid_total == bill.amount else Bill.Status.PARTIALLY_PAID
        bill.save(update_fields={"paid_total", "status"})
        _publish_bill_payment(actor, "registered", payment)
        if bill.status == Bill.Status.PAID:
            _publish_bill(actor, "paid", bill)
        return bill_payment_info(payment)

    @service_method(read_only=False, since="0.6.0")
    def reverse_bill_payment(
        self, *, actor: Any, payment_id: UUID, reason: str, expected_revision: int
    ) -> BillPaymentInfo:
        """Reverse a bill payment: the settlement is reversed in the ledger and the bill is open again.

        A cash payment reversed goes back to the cash expected of its session, if still open; the
        expected recorded at the closing of a closed session does not change.
        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; InvalidInput sem motivo; Conflict("reversed"),
        Conflict("stale_revision") com a revisão do pagamento, Conflict("ledger_rejected").
        Efeitos: grava o estorno, estorna a baixa, recalcula a conta e publica ``bill_payment_reversed``.
        """
        from . import ledger_bridge
        from .service_api import _ledger_errors, _today

        why = _text(reason, "reason", 200, required=True)
        payment = common.row(actor, BillPayment, payment_id, field="payment_id", write=True, lock=True)
        common.check_revision(payment, expected_revision)
        if payment.status == BillPayment.Status.REVERSED:
            raise Conflict("reversed", gettext("O pagamento já foi estornado."))
        bill = _bill(actor, payment.bill_id, write=True, lock=True)
        with _ledger_errors():
            ledger_bridge.reverse_settlement(
                actor,
                title_id=bill.ledger_title,
                settlement_id=payment.ledger_settlement,
                on=_today(actor),
                reason=why,
            )
        common.apply_changes(
            payment,
            {
                "status": BillPayment.Status.REVERSED,
                "reversed_at": timezone.now(),
                "reversed_by_id": actor.pk,
                "reverse_reason": why,
            },
        )
        bill.paid_total -= payment.amount
        bill.status = Bill.Status.PARTIALLY_PAID if bill.paid_total else Bill.Status.OPEN
        bill.save(update_fields={"paid_total", "status"})
        _publish_bill_payment(actor, "reversed", payment)
        return bill_payment_info(payment)

    # ------------------------------------------------------------------ attachments (#233)

    @service_method(read_only=False, since="0.6.0")
    def attach_to_bill(
        self, *, actor: Any, bill_id: UUID, filename: str, stream: Any, content_type: str | None = None
    ) -> AttachmentInfo:
        """Attach the boleto or the invoice of a bill: PDF, PNG or JPEG up to 10 MB, checked by the content.

        Pass a ``filename`` without personal data: the pages keep the bill's code and the extension.
        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; InvalidInput para tipo não permitido ou arquivo acima do limite;
        Conflict("quota_exceeded").
        Efeitos: grava o arquivo pelos anexos do núcleo.
        """
        from skeleton.service_api.files import FileService

        bill = _bill(actor, bill_id, write=True)
        return FileService().attach(
            actor=actor,
            table_key="med_finance.bill",
            record_id=bill.pk,
            filename=filename,
            stream=stream,
            content_type=content_type,
        )

    @service_method(read_only=True, since="0.6.0")
    def bill_attachments(self, *, actor: Any, bill_id: UUID) -> tuple[AttachmentInfo, ...]:
        """The files attached to a bill (``AttachmentInfo`` of the core), oldest first.

        Autorização: leitura da carteira.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        from skeleton.service_api.files import FileService

        bill = _bill(actor, bill_id)
        return tuple(
            FileService().list(actor=actor, table_key="med_finance.bill", record_id=bill.pk, page_size=100).items
        )

    @service_method(read_only=True, since="0.6.0")
    def bill_attachment_url(self, *, actor: Any, bill_id: UUID, attachment_id: UUID) -> str:
        """The core's authorized download address of a file of the bill.

        Autorização: leitura da carteira.
        Erros: NotFound para anexo de outra conta, ilegível, pendente ou em quarentena.
        Efeitos: nenhum.
        """
        from skeleton.service_api.files import FileService

        bill = _bill(actor, bill_id)
        wanted = as_uuid(attachment_id, field="attachment_id")
        if not any(item.sysid == wanted for item in self.bill_attachments(actor=actor, bill_id=bill.pk)):
            raise NotFound()
        return FileService().download_url(actor=actor, attachment_id=wanted)

    # ------------------------------------------------------------------ recurrences

    @service_method(read_only=False, since="0.6.0")
    def create_recurrence(
        self,
        *,
        actor: Any,
        supplier_id: UUID,
        description: str,
        category: str,
        amount: int,
        day_of_month: int,
        start_date: date,
        idempotency_key: str,
        interval_months: int = 1,
        end_date: date | None = None,
        max_occurrences: int | None = None,
    ) -> RecurrenceInfo:
        """Create a bill that repeats every ``interval_months`` on ``day_of_month``, from ``start_date``.

        The bills due up to 30 days ahead are generated at once (``generate_recurring_bills``); a day
        past the end of a month falls on its last day.
        Autorização: alteração na carteira do fornecedor.
        Erros: NotFound; Forbidden; InvalidInput para fornecedor inativo, categoria, valor, dia,
        intervalo, datas ou limite; Conflict("ledger_rejected").
        Efeitos: grava a recorrência e gera as contas a pagar que vencem até 30 dias. A mesma chave
        devolve a já criada.
        """
        from skeleton.access.policies import require_parent_action

        from .service_api import _today

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("recurrence", actor, key)
        existing = BillRecurrence.objects.filter(pk=sysid).select_related("supplier").first()
        if existing is not None:
            return _recurrence_info(existing)
        values = _recurrence_values(
            {
                "description": description,
                "amount": amount,
                "day_of_month": day_of_month,
                "end_date": end_date,
                "max_occurrences": max_occurrences,
            }
        )
        kind = _category(category)
        first = _day(start_date, "start_date")
        if type(interval_months) is not int or not 1 <= interval_months <= 12:
            raise InvalidInput({"interval_months": [gettext("Use um intervalo de 1 a 12 meses.")]})
        if values["end_date"] is not None and values["end_date"] < first:
            raise InvalidInput({"end_date": [gettext("Use uma data igual ou depois do início.")]})
        supplier = common.row(actor, Supplier, supplier_id, field="supplier_id", write=True)
        if not supplier.is_active:
            raise InvalidInput({"supplier_id": [gettext("O fornecedor está desativado.")]})
        wallet = _wallet(actor, supplier.wallet_id, write=True)
        require_parent_action(BillRecurrence, wallet, user=actor, action="create")
        row = BillRecurrence(
            sysid=sysid,
            organization_id=wallet.organization_id,
            wallet=wallet,
            supplier=supplier,
            category=kind,
            start_date=first,
            interval_months=interval_months,
            **values,
        )
        row.save()
        today = _today(actor)
        _generate(actor, row, today + timedelta(days=RECURRENCE_HORIZON_DAYS), today)
        return _recurrence_info(row)

    @service_method(read_only=True, since="0.6.0")
    def recurrences(self, *, actor: Any, status: str | None = None) -> tuple[RecurrenceInfo, ...]:
        """The recurring bills of the wallets the actor reads, by description.

        Autorização: leitura de cada carteira.
        Erros: InvalidInput para situação desconhecida.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(BillRecurrence, user=actor, action="read").select_related("supplier")
        if status is not None:
            if status not in BillRecurrence.Status.values:
                raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
            rows = rows.filter(status=status)
        return tuple(_recurrence_info(row) for row in rows.order_by("description", "sysid")[:500])

    @service_method(read_only=True, since="0.6.0")
    def recurrence(self, *, actor: Any, recurrence_id: UUID) -> RecurrenceInfo:
        """A recurring bill.

        Autorização: leitura da carteira.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        return _recurrence_info(common.row(actor, BillRecurrence, recurrence_id, field="recurrence_id", write=False))

    @service_method(read_only=False, since="0.6.0")
    def update_recurrence(
        self, *, actor: Any, recurrence_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> RecurrenceInfo:
        """Change the description, amount, day, end or limit of a recurrence, or pause, resume or end it.

        ``status`` takes ``active``, ``paused`` or ``ended``; an ended recurrence never comes back.
        The bills already generated do not change.
        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; InvalidInput para campo desconhecido ou valor inválido;
        Conflict("ended") para recorrência encerrada; Conflict("stale_revision").
        Efeitos: grava as mudanças.
        """
        values = common.changes_dict(changes)
        common.refuse_unknown(
            values, ("description", "amount", "day_of_month", "end_date", "max_occurrences", "status")
        )
        return _change_recurrence(actor, recurrence_id, values, expected_revision)

    @service_method(read_only=False, since="0.6.0")
    def pause_recurrence(self, *, actor: Any, recurrence_id: UUID, expected_revision: int) -> RecurrenceInfo:
        """Pause a recurring bill so it stops generating new bills until resumed, with CAS (#232).

        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; Conflict("ended") para recorrência encerrada; Conflict("stale_revision").
        Efeitos: grava a situação "pausada".
        """
        return _change_recurrence(actor, recurrence_id, {"status": BillRecurrence.Status.PAUSED}, expected_revision)

    @service_method(read_only=False, since="0.6.0")
    def resume_recurrence(self, *, actor: Any, recurrence_id: UUID, expected_revision: int) -> RecurrenceInfo:
        """Resume a paused recurring bill so it generates new bills again, with CAS (#232).

        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; Conflict("ended") para recorrência encerrada; Conflict("stale_revision").
        Efeitos: grava a situação "ativa".
        """
        return _change_recurrence(actor, recurrence_id, {"status": BillRecurrence.Status.ACTIVE}, expected_revision)

    @service_method(read_only=False, since="0.6.0")
    def end_recurrence(self, *, actor: Any, recurrence_id: UUID, expected_revision: int) -> RecurrenceInfo:
        """End a recurring bill for good, with CAS (#232); the bills already generated stay.

        Autorização: alteração na carteira.
        Erros: NotFound; Forbidden; Conflict("ended") para recorrência já encerrada; Conflict("stale_revision").
        Efeitos: grava a situação "encerrada".
        """
        return _change_recurrence(actor, recurrence_id, {"status": BillRecurrence.Status.ENDED}, expected_revision)

    @service_method(read_only=True, since="0.6.0")
    def pending_recurring_bills(self, *, actor: Any, until: date | None = None) -> int:
        """How many bills of the active recurrences fall due up to ``until`` (30 days ahead) and were not generated.

        Autorização: leitura de cada carteira.
        Erros: InvalidInput para data inválida.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        from .service_api import _today

        limit = _today(actor) + timedelta(days=RECURRENCE_HORIZON_DAYS) if until is None else _day(until, "until")
        rows = authorized_queryset(BillRecurrence, user=actor, action="read").filter(status="active")
        return sum(len(_occurrences(row, limit)) for row in rows[:500])

    @service_method(read_only=False, since="0.6.0")
    def generate_recurring_bills(self, *, actor: Any, until: date | None = None) -> tuple[BillInfo, ...]:
        """Generate the bills of the active recurrences due up to ``until`` (30 days ahead, at most a year).

        Generating again creates nothing that exists: one bill per recurrence and due date. It runs
        with an actor, from the pages: the core's consumer runs without one and cannot number a bill.
        Autorização: alteração na carteira de cada recorrência (as que o ator só lê ficam de fora).
        Erros: InvalidInput para data inválida ou mais de um ano à frente; Conflict("ledger_rejected").
        Efeitos: cria as contas a pagar e os títulos, e publica ``bill_created`` por conta.
        """
        from skeleton.access.policies import authorized_queryset

        from .service_api import _today

        today = _today(actor)
        limit = today + timedelta(days=RECURRENCE_HORIZON_DAYS) if until is None else _day(until, "until")
        if limit > today + timedelta(days=366):
            raise InvalidInput({"until": [gettext("Gere até um ano à frente.")]})
        created: list[Bill] = []
        rows = authorized_queryset(BillRecurrence, user=actor, action="update").filter(status="active")
        for row in rows.select_for_update().select_related("supplier", "wallet")[:500]:
            created.extend(_generate(actor, row, limit, today))
        return tuple(bill_info(row) for row in created)

    # ------------------------------------------------------------------ reports

    @service_method(read_only=True, since="0.6.0")
    def payables(self, *, actor: Any, as_of: date | None = None) -> PayablesReport:
        """The balance of the open bills by due date: overdue 90+, 61–90, 31–60, 1–30, due in 7 days and later.

        Each bucket says its due dates, so a page lists its bills with ``bills(outstanding=True, start, end)``.
        Autorização: leitura de cada carteira.
        Erros: InvalidInput para data inválida.
        Efeitos: nenhum.
        """
        from django.db.models import Case, CharField, Count, F, Sum, Value, When

        from skeleton.access.policies import authorized_queryset

        from .service_api import _today

        day = _today(actor) if as_of is None else _day(as_of, "as_of")
        bucket = Case(
            When(due_date__gt=day + timedelta(days=7), then=Value("later")),
            When(due_date__gte=day, then=Value("next_7")),
            When(due_date__gte=day - timedelta(days=30), then=Value("1-30")),
            When(due_date__gte=day - timedelta(days=60), then=Value("31-60")),
            When(due_date__gte=day - timedelta(days=90), then=Value("61-90")),
            default=Value("90+"),
            output_field=CharField(),
        )
        rows = (
            authorized_queryset(Bill, user=actor, action="read")
            .filter(status__in=("open", "partially_paid"))
            .annotate(bucket=bucket)
            .values("bucket")
            .annotate(total=Sum(F("amount") - F("paid_total")), count=Count("sysid"))
        )
        found = {row["bucket"]: (int(row["total"] or 0), row["count"]) for row in rows}
        ranges = (
            ("90+", None, day - timedelta(days=91)),
            ("61-90", day - timedelta(days=90), day - timedelta(days=61)),
            ("31-60", day - timedelta(days=60), day - timedelta(days=31)),
            ("1-30", day - timedelta(days=30), day - timedelta(days=1)),
            ("next_7", day, day + timedelta(days=7)),
            ("later", day + timedelta(days=8), None),
        )
        buckets = tuple(DueBucket(name, *found.get(name, (0, 0)), first, last) for name, first, last in ranges)
        return PayablesReport(day, buckets, sum(item.amount for item in buckets))

    @service_method(read_only=True, since="0.6.0")
    def bill_payments_report(self, *, actor: Any, start: date, end: date) -> BillPaymentsReport:
        """The bill payments of a period of days (the day paid, both included, up to 366 days), with breakdowns.

        A payment counts on the day it was paid; one reversed since is in ``outflow`` and
        ``reversed``. The net outflow is broken down by expense category, by method and by supplier.
        Autorização: leitura de cada carteira.
        Erros: NotFound para quem não lê carteira nenhuma; InvalidInput para data inválida, fim
        antes do início ou período acima de 366 dias.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        from .service_api import REPORT_MAX_DAYS

        first, last = _day(start, "start"), _day(end, "end")
        if last < first:
            raise InvalidInput({"end": [gettext("Use uma data igual ou depois do início do período.")]})
        if (last - first).days + 1 > REPORT_MAX_DAYS:
            raise InvalidInput({"end": [gettext("Use um período de até %(days)s dias.") % {"days": REPORT_MAX_DAYS}]})
        if not authorized_queryset(PayableWallet, user=actor, action="read").exists():
            raise NotFound()
        rows = list(
            authorized_queryset(BillPayment, user=actor, action="read")
            .filter(paid_on__gte=first, paid_on__lte=last)
            .select_related("bill", "bill__supplier")
            .order_by("paid_on", "paid_at", "sysid")
        )
        methods = dict(BillPayment.Method.choices)
        lines = []
        totals = {"paid": 0, "interest": 0, "discount": 0, "reversed": 0}
        groups: dict[str, dict[str, list[Any]]] = {"category": {}, "method": {}, "supplier": {}}
        for row in rows:
            outflow = row.amount + row.interest_amount - row.discount_amount
            totals["paid"] += row.amount
            totals["interest"] += row.interest_amount
            totals["discount"] += row.discount_amount
            if row.status == BillPayment.Status.REVERSED:
                totals["reversed"] += outflow
            else:
                for name, key, label in (
                    ("category", row.bill.category, category_label(row.bill.category)),
                    ("method", row.method, str(methods.get(row.method, row.method))),
                    ("supplier", str(row.bill.supplier_id), row.bill.supplier.name),
                ):
                    entry = groups[name].setdefault(key, [label, 0, 0])
                    entry[1] += outflow
                    entry[2] += 1
            if len(lines) < 5000:
                lines.append(
                    BillPaymentLine(
                        row.sysid,
                        row.paid_on,
                        row.bill_id,
                        row.bill.code,
                        row.bill.supplier.name,
                        row.bill.category,
                        row.method,
                        row.status,
                        row.amount,
                        row.interest_amount,
                        row.discount_amount,
                        outflow,
                    )
                )
        outflow_total = totals["paid"] + totals["interest"] - totals["discount"]

        def breakdown(name: str) -> tuple[PaymentBreakdown, ...]:
            items = (
                PaymentBreakdown(key, label, amount, count) for key, (label, amount, count) in groups[name].items()
            )
            return tuple(sorted(items, key=lambda item: (-item.amount, item.label)))

        return BillPaymentsReport(
            first,
            last,
            totals["paid"],
            totals["interest"],
            totals["discount"],
            outflow_total,
            totals["reversed"],
            outflow_total - totals["reversed"],
            breakdown("category"),
            breakdown("method"),
            breakdown("supplier"),
            tuple(lines),
            len(rows) > len(lines),
        )


def _change_recurrence(
    actor: Any, recurrence_id: UUID, values: dict[str, Any], expected_revision: int
) -> RecurrenceInfo:
    status = values.pop("status", None)
    clean = _recurrence_values(values)
    if status is not None:
        if status not in BillRecurrence.Status.values:
            raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
        clean["status"] = status
    row = common.row(actor, BillRecurrence, recurrence_id, field="recurrence_id", write=True, lock=True)
    common.check_revision(row, expected_revision)
    if row.status == BillRecurrence.Status.ENDED:
        raise Conflict("ended", gettext("A recorrência foi encerrada."))
    if clean.get("end_date") is not None and clean["end_date"] < row.start_date:
        raise InvalidInput({"end_date": [gettext("Use uma data igual ou depois do início.")]})
    common.apply_changes(row, clean)
    return _recurrence_info(BillRecurrence.objects.select_related("supplier").get(pk=row.pk))


def _generate(actor: Any, recurrence: BillRecurrence, until: date, today: date) -> list[Bill]:
    """The bills of one recurrence due up to ``until`` that do not exist yet.

    ``today`` is the clinic's day (``_today``, #217): a bill due before it is issued on its due date,
    any other on ``today``, inside a page or outside one (#399).
    """
    import uuid

    created = []
    for due in _occurrences(recurrence, until):
        created.append(
            _new_bill(
                actor,
                sysid=uuid.uuid5(recurrence.sysid, due.isoformat()),
                wallet=recurrence.wallet,
                supplier=recurrence.supplier,
                description=recurrence.description,
                category=recurrence.category,
                amount=recurrence.amount,
                issue_date=min(due, today),
                due_date=due,
                recurrence=recurrence,
            )
        )
    if created:
        recurrence.generated_until = max(recurrence.generated_until or until, created[-1].due_date)
        recurrence.save(update_fields={"generated_until"})
    return created
