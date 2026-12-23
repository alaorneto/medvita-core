"""Service API of the finance app: the only module other apps may import (docs/service-api.md).

The pages and the REST API of this app call it too. Money is an integer of the minor unit of the
currency (centavos), never a float. The ledger (skeleton_ledger) keeps titles, settlements and
reports; this app is the front desk: prices, charges, payments, cash sessions and receipts, and
the clinic's accounts payable (``payables.py``, mixed into ``FinanceService``, ADR-006). The
deprecated ``register_charge_panel`` and ``register_receipt_panel`` contribute to the slots of the
charge and of the receipt (#178).
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from django.utils import timezone
from django.utils.translation import gettext

from skeleton.service_api import (
    Conflict,
    Forbidden,
    InvalidInput,
    NotFound,
    Page,
    ServiceAPI,
    as_utc,
    as_uuid,
    paginate,
    request_memo,
    service_method,
)

from . import common, slots
from .accounting import (
    AccountingService,
    LedgerAccountInfo,
    LedgerAccountStatement,
    LedgerBookInfo,
    LedgerCashFlow,
    LedgerCashFlowMonth,
    LedgerEntryInfo,
    LedgerEntryLineInfo,
    LedgerIncomeStatement,
    LedgerReportRow,
    LedgerStatementLine,
    LedgerTrialBalance,
    MonthPendingInfo,
)
from .collection import (
    ChargeAppointmentInfo,
    ChargeNoticeInfo,
    ChargesOverview,
    CollectionService,
    InsuredAppointment,
    NoticeDraft,
    ReversalCheck,
    professional_names,
    seen_appointments,
)
from .extension import (
    BillOrigin,
    ChargeOrigin,
    ChargePanel,
    MonthCheck,
    MonthFile,
    PaymentConsequence,
    PaymentLink,
    ReceiptPanel,
    SentNotice,
    _caller_label,
    register_bill_origin,
    register_charge_notices,
    register_charge_origin,
    register_month_checks,
    register_month_files,
    register_payment_consequence,
    register_payment_link,
)
from .models import (
    CashDesk,
    CashMovement,
    CashSession,
    Charge,
    ChargeItem,
    ChargeWriteOff,
    Payment,
    PriceChange,
    PriceItem,
    PriceList,
    Receipt,
    ReceiptVoid,
)
from .payables import (
    BillDetail,
    BillInfo,
    BillPaymentInfo,
    BillPaymentInput,
    BillPaymentLine,
    BillPaymentsReport,
    DueBucket,
    ExpenseCategory,
    PayablesReport,
    PayablesService,
    PaymentBreakdown,
    PlannedBill,
    RecurrenceInfo,
    SupplierDueInfo,
    SupplierInfo,
    WalletInfo,
    bill_cash_payments,
)

APP_LABEL = common.APP_LABEL
APP_ID = "io.medvita.finance"
DESK_TABLE = "med_finance.cashdesk"
PRICE_LIST_TABLE = "med_finance.pricelist"
# Container tables the built-in member role gets read and update on (the records decide the rest).
MEMBER_TABLES = (PRICE_LIST_TABLE, DESK_TABLE)
# At most this many prices in one adjustment (``change_prices``), and in its page.
MAX_PRICE_CHANGES = 300
MAX_AMOUNT = 10**11  # R$ 1 bilhão em centavos: a sanity bound, not a business rule.

__all__ = [
    "LedgerAccountInfo",
    "LedgerAccountStatement",
    "LedgerBookInfo",
    "LedgerCashFlow",
    "LedgerCashFlowMonth",
    "LedgerEntryInfo",
    "LedgerEntryLineInfo",
    "LedgerIncomeStatement",
    "LedgerReportRow",
    "LedgerStatementLine",
    "LedgerTrialBalance",
    "BillDetail",
    "BillInfo",
    "BillOrigin",
    "BillPaymentInfo",
    "BillPaymentInput",
    "BillPaymentLine",
    "BillPaymentsReport",
    "DueBucket",
    "ExpenseCategory",
    "PayablesReport",
    "PaymentBreakdown",
    "PlannedBill",
    "RecurrenceInfo",
    "SupplierDueInfo",
    "SupplierInfo",
    "WalletInfo",
    "PatientDueInfo",
    "register_bill_origin",
    "SentNotice",
    "ChargeNoticeInfo",
    "ChargesOverview",
    "InsuredAppointment",
    "MonthCheck",
    "MonthFile",
    "MonthPendingInfo",
    "NoticeDraft",
    "PaymentConsequence",
    "PaymentLink",
    "ReversalCheck",
    "register_charge_notices",
    "register_month_checks",
    "register_month_files",
    "register_payment_consequence",
    "register_payment_link",
    "ReceivablesReport",
    "ReceiptsReport",
    "ReportLine",
    "ReportTotal",
    "DailySummary",
    "AgingRow",
    "ReceiptInfo",
    "ReceiptNotice",
    "PaymentInfo",
    "PaymentFiscalData",
    "ChargeDetail",
    "ChargeInfo",
    "ChargeItemInfo",
    "ChargeItemInput",
    "ChargeOrigin",
    "register_charge_origin",
    "ChargeAppointmentInfo",
    "AppointmentBilling",
    "UnbilledAppointment",
    "ChargePanel",
    "ReceiptPanel",
    "PanelInfo",
    "register_charge_panel",
    "register_receipt_panel",
    "MethodTotal",
    "MethodCount",
    "ClosingCheck",
    "MovementInfo",
    "SessionInfo",
    "SessionReport",
    "APP_ID",
    "DeskInfo",
    "FinanceUse",
    "PeriodTotals",
    "FinanceService",
    "PriceChangeInfo",
    "PriceChangeInput",
    "PriceItemInfo",
    "PriceListInfo",
]


# --------------------------------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class PatientDueInfo:
    """Due state of open charges for one patient (#394): never carries money amounts."""

    patient_id: UUID
    state: str
    earliest_due: date


@dataclass(frozen=True, slots=True)
class DeskInfo:
    sysid: UUID
    name: str
    book_id: UUID
    price_list_id: UUID | None
    is_default: bool
    revision: int
    writable: bool = False
    fiscal_issuer: str = "practice"
    # Whether the desk has the online account (#413): an app registers online payments into it.
    online: bool = False
    # Whether the desk has the book account of the write-offs (#468): see ``enable_write_offs``.
    write_offs: bool = False


@dataclass(frozen=True, slots=True)
class FinanceUse:
    """What the finances are to the actor (#460): who receives at the counter, who pays the bills.

    Only presentation: the menu and the home choose what to show by it; every page and method keeps
    authorizing on its own. It comes from the desks and wallets the person reads and changes, never
    from the name of a role. ``pays``: pays the bills as its work, being in the group of the
    profile Financeiro or not managing the access (who does writes every wallet by the role);
    ``manages`` is the capability ``access.manage``.
    """

    reads_desk: bool
    writes_desk: bool
    reads_wallet: bool
    writes_wallet: bool
    pays: bool
    manages: bool

    @property
    def counter(self) -> bool:
        """Receives and does not pay: the front desk's side of the finances."""
        return self.writes_desk and not self.writes_wallet and not self.manages


FINANCE_PROFILE = "med_finance.finance"


def _finance_use(actor: Any) -> FinanceUse:
    from django.core.exceptions import PermissionDenied

    from skeleton.service_api.access import AccessService

    access, service = AccessService(), FinanceService()
    manages = "access.manage" in access.capabilities(actor=actor)
    try:
        desks = service.desks(actor=actor)
    except (Forbidden, PermissionDenied):
        desks = ()
    wallets = service.wallets(actor=actor)
    writes_wallet = any(item.writable for item in wallets)
    pays = writes_wallet and not manages
    if writes_wallet and manages:
        group = access.profile_group(actor=actor, profile_id=FINANCE_PROFILE)
        pays = group is not None and group.sysid in {item.sysid for item in access.my_groups(actor=actor)}
    return FinanceUse(bool(desks), any(item.writable for item in desks), bool(wallets), writes_wallet, pays, manages)


def desk_info(row: CashDesk, *, writable: bool = False) -> DeskInfo:
    return DeskInfo(
        row.pk,
        row.name,
        row.book_id,
        row.price_list_id,
        row.is_default,
        row.revision,
        writable,
        str(row.fiscal_issuer),
        bool((row.payment_accounts or {}).get("online")),
        bool((row.payment_accounts or {}).get("write_offs")),
    )


@dataclass(frozen=True, slots=True)
class PriceListInfo:
    sysid: UUID
    name: str
    currency: str
    is_default: bool
    revision: int
    writable: bool = False


def price_list_info(row: PriceList, *, writable: bool = False) -> PriceListInfo:
    return PriceListInfo(row.pk, row.name, row.currency, row.is_default, row.revision, writable)


@dataclass(frozen=True, slots=True)
class PriceItemInfo:
    """An item of a price list with the amount in force today (#212).

    ``valid_from`` is the day that amount took effect (``None``: the amount the item was created
    with); ``next_amount`` and ``next_valid_from`` are the nearest change already scheduled.
    """

    sysid: UUID
    price_list_id: UUID
    code: str
    description: str
    amount: int
    is_active: bool
    revision: int
    valid_from: date | None = None
    next_amount: int | None = None
    next_valid_from: date | None = None


@dataclass(frozen=True, slots=True)
class PriceChangeInput:
    """The new amount of one item for ``change_prices`` (#463), with the revision the page showed."""

    item_id: UUID
    amount: int
    expected_revision: int


@dataclass(frozen=True, slots=True)
class PriceChangeInfo:
    """One price of an item in its history (#212); ``valid_from`` ``None`` is the amount it was created with."""

    sysid: UUID
    item_id: UUID
    amount: int
    valid_from: date | None
    changed_by_id: UUID | None
    recorded_at: datetime
    in_force: bool = False


def _price_changes(items: Any) -> dict[UUID, list[PriceChange]]:
    """The price changes of the items, oldest first by date and then by record (the newest of a day wins)."""
    found: dict[UUID, list[PriceChange]] = {}
    ids = [row.pk for row in items]
    if ids:
        for change in PriceChange.objects.filter(item_id__in=ids).order_by("valid_from", "created_at", "sysid"):
            found.setdefault(change.item_id, []).append(change)
    return found


def _price_on(item: PriceItem, changes: list[PriceChange], day: date) -> tuple[int, date | None, PriceChange | None]:
    """The amount of the item on the day, the day it took effect and the nearest change after the day."""
    amount, since, upcoming = item.amount, None, None
    for change in changes:
        if change.valid_from <= day:
            amount, since = change.amount, change.valid_from
        elif upcoming is None or change.valid_from == upcoming.valid_from:
            upcoming = change
    return amount, since, upcoming


def _today(actor: Any) -> date:
    """Today on the clinic's clock (#217): a page, the REST API and an event handler agree on the day."""
    from applications.med_patients.service_api import clinic_today

    return clinic_today(actor=actor)


def _zone(actor: Any) -> Any:
    """The zone of the clinic's clock (#217): the bounds of its days in the reports."""
    from zoneinfo import ZoneInfo

    from applications.med_patients.service_api import clinic_timezone

    return ZoneInfo(clinic_timezone(actor=actor).name)


def price_item_info(row: PriceItem, changes: list[PriceChange] | None = None, *, day: date) -> PriceItemInfo:
    """The item with the amount in force on ``day`` (the clinic's today, ``_today``) and the next change."""
    if changes is None:
        changes = _price_changes((row,)).get(row.pk, [])
    amount, since, upcoming = _price_on(row, changes, day)
    return PriceItemInfo(
        row.pk,
        row.price_list_id,
        row.code,
        row.description,
        amount,
        row.is_active,
        row.revision,
        since,
        upcoming.amount if upcoming else None,
        upcoming.valid_from if upcoming else None,
    )


def _price_item_infos(rows: Any, day: date) -> tuple[PriceItemInfo, ...]:
    rows = list(rows)
    changes = _price_changes(rows)
    return tuple(price_item_info(row, changes.get(row.pk, []), day=day) for row in rows)


@dataclass(frozen=True, slots=True)
class MethodCount:
    """One line of the check of a cash session (#214): what the method should have, what was informed, the gap.

    ``counted`` ``None``: the method was not informed (not checked), and ``difference`` is ``None`` too.
    The cash line's expected is the cash in the drawer (opening, cash payments, supplies, withdrawals).
    """

    method: str
    expected: int
    counted: int | None
    difference: int | None


# The methods the closing checks besides cash, always offered (#214); any other received is checked too.
CHECKED_METHODS = ("pix", "debit_card", "credit_card")


def _conference(
    expected_cash: int, counted_cash: int | None, expected: dict[str, int], counted: dict[str, int]
) -> tuple[MethodCount, ...]:
    """The check by method: cash first, then each other method received or informed, in the order of the methods."""
    rows = [
        MethodCount(
            Payment.Method.CASH.value,
            expected_cash,
            counted_cash,
            None if counted_cash is None else counted_cash - expected_cash,
        )
    ]
    for method in Payment.Method.values:
        if method == Payment.Method.CASH or (method not in expected and method not in counted):
            continue
        should, told = int(expected.get(method, 0)), counted.get(method)
        rows.append(MethodCount(method, should, told, None if told is None else told - should))
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class SessionInfo:
    sysid: UUID
    desk_id: UUID
    opened_by_id: UUID
    opened_at: datetime
    opening_amount: int
    status: str
    closed_by_id: UUID | None
    closed_at: datetime | None
    counted_amount: int | None
    expected_amount: int | None
    difference: int | None
    note: str
    revision: int
    # The check recorded at closing (#214): cash and each other method; only cash on a session closed before.
    conference: tuple[MethodCount, ...] = ()


def session_info(row: CashSession) -> SessionInfo:
    conference: tuple[MethodCount, ...] = ()
    if row.status == CashSession.Status.CLOSED and row.expected_amount is not None:
        conference = _conference(
            row.expected_amount, row.counted_amount, row.expected_by_method or {}, row.counted_by_method or {}
        )
    return SessionInfo(
        row.pk,
        row.desk_id,
        row.opened_by_id,
        as_utc(row.opened_at),
        row.opening_amount,
        row.status,
        row.closed_by_id,
        as_utc(row.closed_at) if row.closed_at else None,
        row.counted_amount,
        row.expected_amount,
        row.difference,
        row.note,
        row.revision,
        conference,
    )


@dataclass(frozen=True, slots=True)
class MovementInfo:
    sysid: UUID
    session_id: UUID
    kind: str
    amount: int
    reason: str
    at: datetime
    ledger_entry_id: UUID | None


def movement_info(row: CashMovement) -> MovementInfo:
    return MovementInfo(row.pk, row.session_id, row.kind, row.amount, row.reason, as_utc(row.at), row.ledger_entry)


@dataclass(frozen=True, slots=True)
class MethodTotal:
    method: str
    amount: int
    count: int


@dataclass(frozen=True, slots=True)
class SessionReport:
    session: SessionInfo
    by_method: tuple[MethodTotal, ...]
    supplies: int
    withdrawals: int
    expected_cash: int
    movements: tuple[MovementInfo, ...]
    # What the bills paid in cash took out of the session (#231), already out of ``expected_cash``.
    bills_paid_cash: int = 0


@dataclass(frozen=True, slots=True)
class ClosingCheck:
    """What closing the session would record (#214), before closing it.

    ``conference`` is the check by method with what was informed; ``open_charges`` the charges of
    the desk with a balance to receive due today or before, which stay open after the closing, and
    ``open_total`` what they add up to. ``unbilled`` are the private appointments seen today with no
    charge yet (#465), on the schedules the actor reads: the money most easily forgotten.
    """

    session: SessionInfo
    conference: tuple[MethodCount, ...]
    open_charges: int
    open_total: int = 0
    unbilled: tuple[UnbilledAppointment, ...] = ()


def _payments_by_method(actor: Any, session: CashSession) -> tuple[MethodTotal, ...]:
    """Registered (not reversed) payments of the session, by method."""
    from django.db.models import Count, Sum

    from skeleton.access.policies import authorized_queryset

    rows = (
        authorized_queryset(Payment, user=actor, action="read")
        .filter(session=session, status="registered")
        .values("method")
        .annotate(total=Sum("amount"), count=Count("sysid"))
        .order_by("method")
    )
    return tuple(MethodTotal(row["method"], row["total"] or 0, row["count"]) for row in rows)


def _expected_by_method(session: CashSession) -> dict[str, int]:
    """The registered (not reversed) payments of the session by method, without cash (#214)."""
    from django.db.models import Sum

    rows = (
        Payment.objects.filter(session=session, status="registered")
        .exclude(method=Payment.Method.CASH)
        .values("method")
        .annotate(total=Sum("amount"))
        .order_by("method")
    )
    return {row["method"]: int(row["total"] or 0) for row in rows}


def _counted_by_method(value: object) -> dict[str, int]:
    """The amounts informed at closing for the methods other than cash, as ``((method, amount), ...)``."""
    if not isinstance(value, tuple) or len(value) > len(Payment.Method.values):
        raise InvalidInput({"counted_by_method": [gettext("Informe pares de forma de pagamento e valor.")]})
    counted: dict[str, int] = {}
    for pair in value:
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise InvalidInput({"counted_by_method": [gettext("Informe pares de forma de pagamento e valor.")]})
        method, amount = pair
        if method not in Payment.Method.values or method == Payment.Method.CASH or method in counted:
            raise InvalidInput(
                {"counted_by_method": [gettext("Forma de pagamento desconhecida, repetida ou em dinheiro.")]}
            )
        counted[method] = _amount(amount, f"counted_{method}")
    return counted


def _open_charges(desk_id: UUID, today: date) -> tuple[int, int]:
    """How many charges of the desk have a balance to receive due ``today`` or before, and what they add up to."""
    from django.db.models import Count, Sum

    found = Charge.objects.filter(
        desk_id=desk_id,
        status__in=(Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID),
        due_date__lte=today,
    ).aggregate(count=Count("sysid"), total=Sum(uncollected_sql()))
    return found["count"], int(found["total"] or 0)


def _cash_payments(session: CashSession) -> int:
    """Cash payments of the session that were not reversed."""
    from django.db.models import Sum

    total = Payment.objects.filter(session=session, method="cash", status="registered").aggregate(total=Sum("amount"))
    return int(total["total"] or 0)


def _expected_cash(session: CashSession) -> int:
    """Opening cash + cash payments + supplies - withdrawals - bills paid in cash (#231) of the session."""
    from django.db.models import Sum

    totals = {
        row["kind"]: row["total"]
        for row in CashMovement.objects.filter(session=session).values("kind").annotate(total=Sum("amount"))
    }
    return (
        session.opening_amount
        + _cash_payments(session)
        + (totals.get("supply") or 0)
        - (totals.get("withdrawal") or 0)
        - bill_cash_payments(session)
    )


class _ledger_errors:
    """Turn a refusal of the ledger (period locked, unbound key) into Conflict("ledger_rejected")."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, kind: Any, error: Any, traceback: Any) -> bool:
        if isinstance(error, Conflict) and error.code != "ledger_rejected":
            raise Conflict("ledger_rejected", gettext("O livro contábil recusou o lançamento.")) from error
        return False


@dataclass(frozen=True, slots=True)
class ChargeItemInput:
    """A line to bill: with ``code`` and no ``unit_amount``, the price comes from the desk's price list."""

    code: str = ""
    description: str = ""
    quantity: int = 1
    unit_amount: int | None = None
    discount_amount: int = 0


@dataclass(frozen=True, slots=True)
class ChargeItemInfo:
    sysid: UUID
    code: str
    description: str
    quantity: int
    unit_amount: int
    discount_amount: int
    total: int


def charge_item_info(row: ChargeItem) -> ChargeItemInfo:
    return ChargeItemInfo(
        row.pk, row.code, row.description, row.quantity, row.unit_amount, row.discount_amount, row.total
    )


@dataclass(frozen=True, slots=True)
class ChargeInfo:
    sysid: UUID
    desk_id: UUID
    code: str
    patient_id: UUID
    payer_name: str
    payer_document: str
    status: str
    total: int
    paid_total: int
    balance: int
    due_date: date
    origin_app: str
    origin_key: str
    appointment_id: UUID | None
    ledger_title_id: UUID | None
    note: str
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str
    revision: int
    # Who cancelled the charge (#214); ``None`` before 0.5.0 or when it was not cancelled.
    cancelled_by_id: UUID | None = None
    # What was written off (#468): out of ``paid_total`` and of ``balance``.
    written_off_total: int = 0


def _uncollected(charge: Charge) -> int:
    """What is still to receive of the charge: neither paid nor written off (#468)."""
    return charge.total - charge.paid_total - charge.written_off_total


def uncollected_sql() -> Any:
    """``_uncollected`` of a row, for the sums of the lists: the only place that says what a balance is in SQL."""
    from django.db.models import F

    return F("total") - F("paid_total") - F("written_off_total")


def _settled_status(charge: Charge) -> str:
    """The status of a confirmed charge from what was paid and written off (#468)."""
    if _uncollected(charge) <= 0:
        return Charge.Status.WRITTEN_OFF if charge.written_off_total else Charge.Status.PAID
    return Charge.Status.PARTIALLY_PAID if charge.paid_total else Charge.Status.OPEN


def charge_info(row: Charge) -> ChargeInfo:
    return ChargeInfo(
        row.pk,
        row.desk_id,
        row.code,
        row.patient_id,
        row.payer_name,
        row.payer_document,
        row.status,
        row.total,
        row.paid_total,
        _uncollected(row) if row.status in ("open", "partially_paid") else 0,
        row.due_date,
        row.origin_app,
        row.origin_key,
        row.appointment_id,
        row.ledger_title,
        row.note,
        as_utc(row.confirmed_at) if row.confirmed_at else None,
        as_utc(row.cancelled_at) if row.cancelled_at else None,
        row.cancel_reason,
        row.revision,
        row.cancelled_by_id,
        row.written_off_total,
    )


@dataclass(frozen=True, slots=True)
class ChargeDetail:
    charge: ChargeInfo
    items: tuple[ChargeItemInfo, ...]
    writable: bool


@dataclass(frozen=True, slots=True)
class AppointmentBilling:
    """What "Receber" of an appointment would bill (#213): the item of its billing code and the charge it has.

    ``amount`` is the price in force today (``None`` without an active item the actor reads);
    ``charge_id`` and ``charge_code`` are the active charge of the appointment, when it has one.
    """

    appointment: ChargeAppointmentInfo
    patient_id: UUID
    payment_kind: str
    billing_code: str
    description: str
    amount: int | None
    charge_id: UUID | None
    charge_code: str


@dataclass(frozen=True, slots=True)
class UnbilledAppointment:
    """A completed private appointment with no active charge (#213), with the item its charge would have."""

    appointment_id: UUID
    code: str
    patient_id: UUID
    starts_at: datetime
    professional_name: str
    billing_code: str
    description: str
    amount: int | None


# "Atendimentos realizados": the appointments that were seen; cancelled ones and no-shows never bill.
BILLABLE_STATUS = "completed"


def _active_charge(appointment_id: UUID) -> Charge | None:
    """The live charge of an appointment, in any desk: one appointment has at most one (#213)."""
    return (
        Charge.objects.filter(appointment_id=appointment_id)
        .exclude(status=Charge.Status.CANCELLED)
        .order_by("created_at", "sysid")
        .first()
    )


def _appointment_of(actor: Any, appointment_id: UUID) -> ChargeAppointmentInfo:
    """The appointment as the actor reads it through the scheduling service; unreadable, only its sysid."""
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.service_api import Unavailable

    scheduling = SchedulingService()
    try:
        appointment = scheduling.appointment(actor=actor, appointment_id=appointment_id).appointment
    except (NotFound, Forbidden, Unavailable):
        return ChargeAppointmentInfo(appointment_id, False)
    name, council = "", ""
    if appointment.professional_id is not None:
        try:
            professional = scheduling.professional(actor=actor, professional_id=appointment.professional_id)
            name, council = professional.display_name, professional.council_label
        except (NotFound, Forbidden):
            pass
    return ChargeAppointmentInfo(
        appointment.sysid,
        True,
        appointment.code,
        appointment.starts_at,
        appointment.status,
        appointment.professional_id,
        name,
        council,
    )


def _prices_by_code(actor: Any) -> dict[str, PriceItemInfo]:
    """The active items of the default price list the actor reads, by code (empty when it reads none)."""
    from skeleton.access.policies import authorized_queryset

    try:
        prices = _default(actor, PriceList, None, field="price_list_id")
    except NotFound:
        return {}
    rows = authorized_queryset(PriceItem, user=actor, action="read").filter(price_list=prices, is_active=True)
    return {item.code: item for item in _price_item_infos(rows.order_by("code", "sysid")[:500], _today(actor))}


CHARGE_EVENT_PAYLOAD = ("code", "desk", "patient", "status", "total", "origin_app", "origin_key")


def _publish_charge(actor: Any, suffix: str, row: Charge) -> None:
    from skeleton.service_api.events import EventService

    EventService().publish(
        actor=actor,
        event_type=f"med_finance.charge_{suffix}",
        record_id=row.pk,
        data=(
            ("code", row.code),
            ("desk", str(row.desk_id)),
            ("patient", str(row.patient_id)),
            ("status", row.status),
            ("total", row.total),
            ("origin_app", row.origin_app),
            ("origin_key", row.origin_key),
        ),
    )


def _has_active_payments(charge: Charge) -> bool:
    """Whether the charge has a registered (not reversed) payment."""
    return Payment.objects.filter(charge=charge, status="registered").exists()


def _has_active_write_offs(charge: Charge) -> bool:
    """Whether the charge has a registered (not reversed) write-off (#468)."""
    return ChargeWriteOff.objects.filter(charge=charge, status="registered").exists()


@dataclass(frozen=True, slots=True)
class WriteOffInfo:
    """Part of the balance of a charge that will not be received (#468), with the reason and who wrote it off."""

    sysid: UUID
    charge_id: UUID
    amount: int
    reason: str
    written_off_at: datetime
    written_off_by_id: UUID
    status: str
    reversed_at: datetime | None
    reversed_by_id: UUID | None
    reverse_reason: str
    ledger_settlement_id: UUID | None
    revision: int


def write_off_info(row: ChargeWriteOff) -> WriteOffInfo:
    return WriteOffInfo(
        row.pk,
        row.charge_id,
        row.amount,
        row.reason,
        as_utc(row.written_off_at),
        row.written_off_by_id,
        row.status,
        as_utc(row.reversed_at) if row.reversed_at else None,
        row.reversed_by_id,
        row.reverse_reason,
        row.ledger_settlement,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class PaymentInfo:
    """A payment; an online one (#413) has no ``session_id`` nor ``received_by_id``, and ``origin`` its app."""

    sysid: UUID
    charge_id: UUID
    session_id: UUID | None
    method: str
    amount: int
    received_at: datetime
    installments: int
    authorization_code: str
    received_by_id: UUID | None
    status: str
    reversed_at: datetime | None
    reverse_reason: str
    ledger_settlement_id: UUID | None
    revision: int
    # Cash handed over and the change given back (#214); ``None`` and 0 when no change was asked.
    tendered_amount: int | None = None
    change: int = 0
    # Online (#413): the label of the app that registered it and the provider's fee.
    origin: str = ""
    fee: int = 0


def payment_info(row: Payment) -> PaymentInfo:
    return PaymentInfo(
        row.pk,
        row.charge_id,
        row.session_id,
        row.method,
        row.amount,
        as_utc(row.received_at),
        row.installments,
        row.authorization_code,
        row.received_by_id,
        row.status,
        as_utc(row.reversed_at) if row.reversed_at else None,
        row.reverse_reason,
        row.ledger_settlement,
        row.revision,
        row.tendered_amount,
        row.tendered_amount - row.amount if row.tendered_amount is not None else 0,
        row.origin,
        row.fee,
    )


ONLINE_METHODS = ("pix", "credit_card", "debit_card")


def _system_only(actor: Any) -> None:
    """A method made for the jobs of an app (#413): a person never calls it, not even an admin."""
    if actor is not None:
        raise Forbidden(gettext("Operação só para tarefas do sistema."))


def _origin(value: object) -> str:
    """The label of the installed app that calls (#413); never the finance app itself."""
    from django.apps import apps

    if not isinstance(value, str) or not value or value == APP_LABEL or value not in apps.app_configs:
        raise InvalidInput({"origin": [gettext("Informe o rótulo da app que registra o pagamento.")]})
    return value


def _online_id(origin: str, idempotency_key: str) -> UUID:
    import uuid

    from skeleton.tenancy.context import current_context

    organization = current_context().organization_id
    return uuid.uuid5(uuid.NAMESPACE_URL, f"med-finance:online-payment:{organization}:{origin}:{idempotency_key}")


def _local_day(moment: datetime) -> date:
    return timezone.localtime(moment, _zone(None)).date()


def _publish_payment(actor: Any, suffix: str, row: Payment) -> None:
    from skeleton.service_api.events import EventService

    EventService().publish(
        actor=actor,
        event_type=f"med_finance.payment_{suffix}",
        record_id=row.pk,
        data=(("charge", str(row.charge_id)), ("method", row.method), ("amount", row.amount), ("status", row.status)),
    )


@dataclass(frozen=True, slots=True)
class ReceiptNotice:
    """What a notice to the patient may say of a receipt (#428): whose it is and its number, never amounts or names."""

    receipt_id: UUID
    patient_id: UUID
    number: str
    issued_at: datetime
    voided: bool


@dataclass(frozen=True, slots=True)
class ReceiptInfo:
    sysid: UUID
    charge_id: UUID
    payment_id: UUID
    number: str
    issued_at: datetime
    amount: int
    method: str
    payer_name: str
    payer_document: str
    patient_name: str
    description: str
    issuer_name: str
    issuer_document: str
    professional_name: str
    professional_council: str
    professional_tax_id: str
    seal_digest: str
    voided: bool
    void_reason: str
    voided_at: datetime | None
    revision: int
    # What the receipt photographed besides the columns (#215); empty on a receipt issued before 0.5.0.
    issuer_address: str = ""
    issuer_phone: str = ""
    charge_code: str = ""
    charge_total: int | None = None
    balance: int | None = None
    installments: int = 1
    appointment_code: str = ""
    service_at: datetime | None = None
    patient_id: UUID | None = None


def receipt_info(row: Receipt, void: ReceiptVoid | None = None, *, patient_id: UUID | None = None) -> ReceiptInfo:
    details = row.details or {}
    service_at = details.get("service_at")
    return ReceiptInfo(
        row.pk,
        row.charge_id,
        row.payment_id,
        row.number,
        as_utc(row.issued_at),
        row.amount,
        row.method,
        row.payer_name,
        row.payer_document,
        row.patient_name,
        row.description,
        row.issuer_name,
        row.issuer_document,
        row.professional_name,
        row.professional_council,
        row.professional_tax_id,
        row.seal_digest,
        void is not None,
        void.reason if void is not None else "",
        as_utc(void.voided_at) if void is not None else None,
        row.revision,
        str(details.get("issuer_address", "")),
        str(details.get("issuer_phone", "")),
        str(details.get("charge_code", "")),
        details.get("charge_total"),
        details.get("balance"),
        int(details.get("installments", 1)),
        str(details.get("appointment_code", "")),
        datetime.fromisoformat(service_at) if service_at else None,
        patient_id,
    )


@dataclass(frozen=True, slots=True)
class PaymentFiscalData:
    """What a fiscal document of one payment needs (Receita Saúde, NFS-e), read through the cash desk.

    It carries personal data (names, CPF or CNPJ) and is never put in an event, a log or a URL.
    ``issuer_kind`` is "practice" or "professional": the professional of the appointment issues
    when the desk says so and the charge has one with a CPF; otherwise the practice. Without a
    payer on the charge the payer is the patient. ``beneficiary_*`` is the patient who was seen.
    ``status`` is the payment's ("registered" or "reversed"): a reversed payment is still returned,
    marked, so that a document already issued for it can be cancelled.
    """

    payment_id: UUID
    charge_id: UUID
    charge_code: str
    desk_id: UUID
    appointment_id: UUID | None
    status: str
    amount: int
    received_at: datetime
    method: str
    installments: int
    issuer_kind: str
    issuer_name: str
    issuer_document: str
    professional_name: str
    professional_council: str
    professional_tax_id: str
    payer_name: str
    payer_document: str
    beneficiary_name: str
    beneficiary_document: str
    description: str
    receipt_number: str


def receipt_extra(receipt: Receipt) -> dict[str, Any]:
    """What the seal digest covers besides the frozen columns: the immutable references and the details.

    The details (#215) enter only when the receipt has them: a receipt sealed before them keeps its digest.
    """
    extra: dict[str, Any] = {"references": {"charge": receipt.charge_id, "payment": receipt.payment_id}}
    if receipt.details:
        extra["details"] = receipt.details
    return extra


def _portal_patient_ids(actor: Any) -> tuple[UUID, ...]:
    """The patients the portal app links to the external person (``PatientService.portal_patients``)."""
    from applications.med_patients.service_api import PatientService

    return tuple(item.sysid for item in PatientService().portal_patients(actor=actor, scope="receipts"))


def _receipt_with_void(row: Receipt) -> ReceiptInfo:
    patient_id = Charge.objects.filter(pk=row.charge_id).values_list("patient_id", flat=True).first()
    return receipt_info(row, ReceiptVoid.objects.filter(receipt=row).first(), patient_id=patient_id)


def _practice_address(practice: Any) -> str:
    """The address of the practice in one line, as the receipt prints it."""
    if practice is None:
        return ""
    place = "/".join(part for part in (practice.city, practice.state) if part)
    return " · ".join(part for part in (practice.address, place) if part)


def _has_live_receipt(payment: Payment) -> bool:
    """Whether the payment has a receipt that was not voided."""
    receipt = Receipt.objects.filter(payment=payment).first()
    return receipt is not None and not ReceiptVoid.objects.filter(receipt=receipt).exists()


def _parties(actor: Any, charge: Charge) -> tuple[Any, Any]:
    """The practice and the professional of the charge's appointment, as the actor reads them (``None`` when not)."""
    from applications.med_scheduling.service_api import SchedulingService

    scheduling = SchedulingService()
    try:
        practice = scheduling.practice(actor=actor)
    except (NotFound, Forbidden):
        practice = None
    professional = None
    if charge.appointment_id is not None:
        try:
            appointment = scheduling.appointment(actor=actor, appointment_id=charge.appointment_id).appointment
            if appointment.professional_id is not None:
                professional = scheduling.professional(actor=actor, professional_id=appointment.professional_id)
        except (NotFound, Forbidden):
            professional = None
    return practice, professional


def _description(charge: Charge) -> str:
    items = ChargeItem.objects.filter(charge=charge).order_by("created_at", "sysid")
    return "; ".join(f"{row.quantity}x {row.description}" for row in items)[:500]


def _issue_receipt(actor: Any, payment: Payment, *, key: str) -> Receipt:
    """Photograph payer, patient, issuer and professional, number the receipt and seal it."""
    from applications.med_patients.service_api import PatientService
    from skeleton.access.policies import require_parent_action
    from skeleton.records.sealing import seal_record
    from skeleton.service_api.sequences import SequenceService

    from .registration import RECEIPT_SEQUENCE

    existing = Receipt.objects.filter(payment=payment).first()
    if existing is not None:
        return existing
    if payment.status != Payment.Status.REGISTERED:
        raise Conflict("reversed", gettext("Pagamento estornado não recebe recibo."))
    charge = payment.charge
    patient = PatientService().get(actor=actor, patient_id=charge.patient_id)
    practice, professional = _parties(actor, charge)
    issuer_name, issuer_document = (practice.legal_name or practice.name, practice.tax_id) if practice else ("", "")
    description = _description(charge)
    # What the patient asks for a refund or the income tax (#215), photographed with the seal.
    details: dict[str, Any] = {
        "issuer_address": _practice_address(practice),
        "issuer_phone": practice.phone if practice else "",
        "charge_code": charge.code,
        "charge_total": charge.total,
        "balance": max(_uncollected(charge), 0),
        "installments": payment.installments,
    }
    if charge.appointment_id is not None:
        appointment = _appointment_of(actor, charge.appointment_id)
        if appointment.readable:
            details["appointment_code"] = appointment.code
            details["service_at"] = appointment.starts_at.isoformat()
    issued_at = timezone.now()
    require_parent_action(Receipt, charge, user=actor, action="create")
    number = SequenceService().next_number(actor=actor, key=RECEIPT_SEQUENCE, at=issued_at)
    receipt = Receipt(
        sysid=common.deterministic_id("receipt", actor, key),
        organization_id=charge.organization_id,
        charge=charge,
        payment=payment,
        number=number.formatted,
        issued_at=issued_at,
        amount=payment.amount,
        method=payment.method,
        payer_name=charge.payer_name or patient.display_name,
        # The patient who pays is the payer: the CPF goes too (#215).
        payer_document=charge.payer_document if charge.payer_name else (charge.payer_document or patient.cpf),
        patient_name=patient.display_name,
        description=description or gettext("Atendimento"),
        issuer_name=issuer_name or gettext("Consultório"),
        issuer_document=issuer_document,
        professional_name=professional.display_name if professional else "",
        professional_council=professional.council_label if professional else "",
        professional_tax_id=professional.tax_id if professional else "",
        details=details,
    )
    receipt.save()
    sealed = seal_record(receipt, user=actor, expected_revision=receipt.revision, extra=receipt_extra(receipt))
    from skeleton.service_api.events import EventService

    EventService().publish(
        actor=actor,
        event_type="med_finance.receipt_issued",
        record_id=sealed.pk,
        data=(
            ("number", sealed.number),
            ("charge", str(sealed.charge_id)),
            ("amount", sealed.amount),
            ("seal_digest", sealed.seal_digest),
        ),
    )
    return sealed


def _void(actor: Any, receipt: Receipt, reason: str) -> None:
    """Record the voiding of a live receipt and publish ``receipt_voided``; the receipt stays intact."""
    from skeleton.access.policies import require_parent_action
    from skeleton.service_api.events import EventService

    if actor is not None:  # In system context, the app reverses its own online payment (#413).
        require_parent_action(ReceiptVoid, receipt, user=actor, action="create")
    ReceiptVoid(
        organization_id=receipt.organization_id,
        receipt=receipt,
        reason=reason,
        voided_at=timezone.now(),
        voided_by_id=getattr(actor, "pk", None),
    ).save()
    EventService().publish(
        actor=actor,
        event_type="med_finance.receipt_voided",
        record_id=receipt.pk,
        data=(
            ("number", receipt.number),
            ("charge", str(receipt.charge_id)),
            ("amount", receipt.amount),
            ("seal_digest", receipt.seal_digest),
        ),
    )


def _clean_payer(name: object, document: object) -> tuple[str, str]:
    from .validators import digits, valid_tax_id

    if not isinstance(name, str) or len(name) > 200:
        raise InvalidInput({"payer_name": [gettext("Use até 200 caracteres.")]})
    clean = digits(document)
    if not valid_tax_id(clean):
        # Without repeating the document typed (#159).
        message = (
            gettext("Informe o CPF (11 dígitos) ou o CNPJ (14 dígitos).")
            if len(clean) not in (11, 14)
            else gettext("Os dígitos verificadores não batem. Confira o número.")
        )
        raise InvalidInput({"payer_document": [message]})
    return name.strip(), clean


def _item_rows(actor: Any, charge: Charge, desk: CashDesk, items: object, *, keyed: bool = False) -> list[ChargeItem]:
    """The rows of the items; with ``keyed``, an error names its item: ``items.<index>.<field>`` (#158)."""
    if not isinstance(items, tuple) or not 1 <= len(items) <= 50:
        raise InvalidInput({"items": [gettext("Informe de 1 a 50 itens.")]})
    rows, today = [], _today(actor)
    for index, item in enumerate(items):
        try:
            rows.append(_item_row(actor, charge, desk, item, today))
        except InvalidInput as error:
            if not keyed:
                raise
            raise InvalidInput({f"items.{index}.{name}": texts for name, texts in error.errors.items()}) from None
    return rows


def _item_row(actor: Any, charge: Charge, desk: CashDesk, item: object, today: date) -> ChargeItem:
    from skeleton.access.policies import authorized_queryset

    if not isinstance(item, ChargeItemInput):
        raise InvalidInput({"items": [gettext("Use ChargeItemInput.")]})
    if type(item.quantity) is not int or not 1 <= item.quantity <= 1000:
        raise InvalidInput({"quantity": [gettext("Use uma quantidade de 1 a 1000.")]})
    price = None
    if item.code:
        if desk.price_list_id is None:
            raise InvalidInput({"code": [gettext("O caixa não tem tabela de preços.")]})
        # A job or consumer (``actor=None``, #417) prices from the desk's list of its organization.
        prices = PriceItem.objects.all() if actor is None else authorized_queryset(PriceItem, user=actor, action="read")
        price = prices.filter(price_list_id=desk.price_list_id, code=item.code, is_active=True).first()
        if price is None and item.unit_amount is None:
            raise InvalidInput({"code": [gettext("Código sem preço ativo na tabela do caixa.")]})
    # The amount in force on the charge's day (#212); the line keeps it, whatever the list says later.
    listed = price_item_info(price, day=today).amount if price is not None else None
    unit = _amount(item.unit_amount if item.unit_amount is not None else listed, "unit_amount")
    discount = _amount(item.discount_amount, "discount_amount")
    if discount > unit * item.quantity:
        raise InvalidInput({"discount_amount": [gettext("O desconto passa o valor do item.")]})
    description = (item.description or (price.description if price else "")).strip()
    if not description or len(description) > 200:
        raise InvalidInput({"description": [gettext("Informe a descrição do item (até 200 caracteres).")]})
    return ChargeItem(
        organization_id=charge.organization_id,
        charge=charge,
        price_item=price,
        code=item.code[:40],
        description=description,
        quantity=item.quantity,
        unit_amount=unit,
        discount_amount=discount,
        total=unit * item.quantity - discount,
    )


def _recalculate(charge: Charge) -> None:
    from django.db.models import Sum

    total = ChargeItem.objects.filter(charge=charge).aggregate(total=Sum("total"))["total"] or 0
    if total > MAX_AMOUNT:
        raise InvalidInput({"items": [gettext("O total passa o limite.")]})
    charge.total = total
    charge.save(update_fields={"total"})


def _confirm(actor: Any, charge: Charge) -> None:
    from . import ledger_bridge

    if charge.total <= 0:
        raise InvalidInput({"items": [gettext("A conta precisa de um total maior que zero.")]})
    with _ledger_errors():
        charge.ledger_title = ledger_bridge.create_title(
            actor,
            charge=charge,
            desk=charge.desk,
            description=gettext("Conta %(code)s") % {"code": charge.code},
            idempotency_key=f"med_finance:charge:{charge.pk}",
        )
    charge.status = Charge.Status.OPEN
    charge.confirmed_at = timezone.now()
    charge.save(update_fields={"ledger_title", "status", "confirmed_at"})
    _publish_charge(actor, "confirmed", charge)


def _charge(actor: Any, charge_id: object, *, write: bool = False, lock: bool = False) -> Charge:
    return common.row(actor, Charge, charge_id, field="charge_id", write=write, lock=lock)


@dataclass(frozen=True, slots=True)
class DailySummary:
    """One local day: ``received`` is the net (payments not reversed), ``gross`` all the payments received
    that day and ``reversed`` those of them reversed since (#216): gross − reversed = received.

    ``charges_created`` and ``charged`` leave the cancelled charges out; ``cancelled`` and
    ``cancelled_total`` are the charges issued that day and cancelled (#216). ``open_due_total`` is
    the balance still to receive of the ``open_due`` charges (#319).
    """

    date: date
    by_method: tuple[MethodTotal, ...]
    received: int
    reversed: int
    charges_created: int
    charged: int
    open_due: int
    gross: int = 0
    cancelled: int = 0
    cancelled_total: int = 0
    # What is still to receive of the charges due that day (#319): the balance of ``open_due``.
    open_due_total: int = 0


@dataclass(frozen=True, slots=True)
class ReportTotal:
    """One row of a breakdown of the receipts report (#216): the net received of a professional or a kind.

    ``key`` is the professional's ``sysid`` or the price item's code; "" is "Sem atendimento" (a
    charge with no appointment) or "Item fora da tabela" (a line typed by hand), and "hidden" is an
    appointment of a schedule the actor does not read. ``count`` is the number of payments in it.
    """

    key: str
    label: str
    amount: int
    count: int


@dataclass(frozen=True, slots=True)
class ReportLine:
    """One payment received in the period (#216), with no patient data: the charge's code only."""

    payment_id: UUID
    received_at: datetime
    charge_id: UUID
    charge_code: str
    method: str
    status: str
    amount: int
    professional: str
    kind: str


@dataclass(frozen=True, slots=True)
class ReceiptsReport:
    """The payments received in a period of local days (#216), with the breakdowns of the net.

    ``gross`` is every payment received in the period, ``reversed`` those of them reversed since and
    ``net`` = gross − reversed; ``by_method``, ``by_professional`` and ``by_kind`` each add up to
    ``net``. ``charges_issued`` and ``charged`` are the charges issued in the period that are not
    cancelled; ``cancelled`` and ``cancelled_total``, those cancelled, apart. ``lines`` are the
    payments, oldest first, at most ``REPORT_MAX_LINES`` (``truncated`` says there were more; the
    totals count them all).
    """

    start: date
    end: date
    gross: int
    reversed: int
    net: int
    by_method: tuple[MethodTotal, ...]
    by_professional: tuple[ReportTotal, ...]
    by_kind: tuple[ReportTotal, ...]
    charges_issued: int
    charged: int
    cancelled: int
    cancelled_total: int
    lines: tuple[ReportLine, ...]
    truncated: bool


# The longest period of the receipts report, in days, and the most lines it lists (#216).
REPORT_MAX_DAYS = 366
REPORT_MAX_LINES = 5000


def _report_period(actor: Any, start: object, end: object) -> tuple[datetime, datetime]:
    """The instants of a period of local days, both included, in the clinic's time zone (#217)."""
    from datetime import time, timedelta

    for value, name in ((start, "start"), (end, "end")):
        if not isinstance(value, date) or isinstance(value, datetime):
            raise InvalidInput({name: [gettext("Informe uma data.")]})
    if end < start:
        raise InvalidInput({"end": [gettext("Use uma data igual ou depois do início do período.")]})
    if (end - start).days + 1 > REPORT_MAX_DAYS:
        raise InvalidInput({"end": [gettext("Use um período de até %(days)s dias.") % {"days": REPORT_MAX_DAYS}]})
    zone = _zone(actor)
    return datetime.combine(start, time(0), tzinfo=zone), datetime.combine(
        end + timedelta(days=1), time(0), tzinfo=zone
    )


def _allocate(amount: int, weights: list[int]) -> list[int]:
    """Split an amount by the weights in whole centavos, the remainder to the largest fractions (they add up)."""
    total = sum(weights)
    if total <= 0:
        return [amount] + [0] * (len(weights) - 1)
    shares = [amount * weight // total for weight in weights]
    rest = amount - sum(shares)
    order = sorted(range(len(weights)), key=lambda index: (-(amount * weights[index] % total), index))
    for index in order[:rest]:
        shares[index] += 1
    return shares


def _charge_kinds(actor: Any, charge_ids: list[UUID]) -> dict[UUID, list[tuple[str, str, int]]]:
    """The lines of each charge as ``(code, label, total)``: a line typed by hand has no code (#216).

    The label of a code is its description; a line without code is "Item fora da tabela", never what
    was typed (it may name someone).
    """
    from skeleton.access.policies import authorized_queryset

    found: dict[UUID, list[tuple[str, str, int]]] = {}
    rows = (
        authorized_queryset(ChargeItem, user=actor, action="read")
        .filter(charge_id__in=charge_ids)
        .order_by("created_at", "sysid")
        .values_list("charge_id", "code", "description", "total")
    )
    outside = gettext("Item fora da tabela")
    for charge_id, code, description, total in rows:
        found.setdefault(charge_id, []).append((code, description if code else outside, int(total)))
    return found


def _appointment_professionals(actor: Any, appointment_ids: set[UUID]) -> dict[UUID, tuple[str, str]]:
    """The professional of each appointment as ``(key, name)``, read by the scheduling service as the actor reads it.

    An appointment the actor does not read (or the agenda off) is ``("hidden", ...)``.
    """
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.service_api import Unavailable

    scheduling = SchedulingService()
    hidden = ("hidden", gettext("Consulta de agenda que você não vê"))
    try:
        names = {item.sysid: item.display_name for item in scheduling.professionals(actor=actor, active_only=False)}
    except (NotFound, Forbidden, Unavailable):
        return dict.fromkeys(appointment_ids, hidden)
    found: dict[UUID, tuple[str, str]] = {}
    for appointment_id in appointment_ids:
        try:
            appointment = scheduling.appointment(actor=actor, appointment_id=appointment_id).appointment
        except (NotFound, Forbidden, Unavailable):
            found[appointment_id] = hidden
            continue
        if appointment.professional_id is None:
            found[appointment_id] = ("", gettext("Sem profissional"))
        else:
            professional = appointment.professional_id
            found[appointment_id] = (str(professional), names.get(professional, gettext("Profissional")))
    return found


@dataclass(frozen=True, slots=True)
class AgingRow:
    """One bucket of the receivables; ``due_from`` and ``due_to`` (both included, ``None`` = open) are its due dates."""

    name: str
    amount: int
    count: int
    due_from: date | None = None
    due_to: date | None = None


@dataclass(frozen=True, slots=True)
class PeriodTotals:
    """What came in and went out in a period of days (#460), net of the reversals.

    ``received`` are the payments of the patients and ``paid`` the payments of the bills, interest
    and discount included; ``None`` for what the person does not read.
    """

    start: date
    end: date
    received: int | None
    paid: int | None


@dataclass(frozen=True, slots=True)
class ReceivablesReport:
    as_of: date
    buckets: tuple[AgingRow, ...]
    total: int


@dataclass(frozen=True, slots=True)
class PanelInfo:
    """A panel another app adds to the charge or the receipt page, ready to show.

    ``template`` is rendered with ``context`` (the pairs the app's ``context`` callable returned, as text);
    ``url_name`` is a link to a page of the app instead, for a panel of the deprecated registries.
    Only one of them is set.
    """

    code: str
    label: str
    template: str
    url_name: str
    order: int
    context: tuple[tuple[str, str], ...]


def _panels(actor: Any, slot_name: str, **target: UUID) -> tuple[PanelInfo, ...]:
    """The panels of the slot the record shows: the core's filter and a ``context`` with something to show."""
    result = []
    for contribution, values in slots.panel_rows(slot_name, actor=actor, **target):
        legacy = contribution.context
        url_name = legacy.url_name if isinstance(legacy, slots.LegacyPanel) else ""
        result.append(
            PanelInfo(
                slots.page_code(contribution),
                str(contribution.label),
                "" if url_name else contribution.template,
                url_name,
                contribution.order,
                tuple(sorted((str(key), str(value)) for key, value in values.items())),
            )
        )
    return tuple(result)


# ---------------------------------------------------------- deprecated registries of the pages (#178)

DEPRECATED_SINCE = "0.4.0"
REMOVED_IN = "0.5.0"


def _deprecated(function: str, slot: str) -> None:
    warnings.warn(
        f"{function} is deprecated since {DEPRECATED_SINCE} and goes away in {REMOVED_IN}: contribute to the "
        f"slot {slot} with skeleton.system.slots.contribute(SlotContribution(slot={slot!r}, ...)).",
        DeprecationWarning,
        stacklevel=3,
    )


def register_charge_panel(panel: ChargePanel) -> ChargePanel:
    """Deprecated since 0.4.0, removed in 0.5.0: contribute to ``med_finance.charge_panels`` (#178).

    Still adds the panel to the charge page, as the contribution ``<code>_charge`` with the panel's
    label, order, ``visible``, ``context`` (run without the request) and template, or a template
    that draws its link; the page code stays the panel's code. Emits ``DeprecationWarning``.
    """
    _deprecated("register_charge_panel", slots.CHARGE_PANELS)
    if not isinstance(panel, ChargePanel):
        raise TypeError("register_charge_panel takes a ChargePanel.")
    slots.contribute_legacy("charge panel", slots.CHARGE_PANELS, panel, caller=_caller_label())
    return panel


def register_receipt_panel(panel: ReceiptPanel) -> ReceiptPanel:
    """Deprecated since 0.4.0, removed in 0.5.0: contribute to ``med_finance.receipt_panels`` (#178).

    As ``register_charge_panel``, for the receipt page: the contribution ``<code>_receipt``.
    Emits ``DeprecationWarning``.
    """
    _deprecated("register_receipt_panel", slots.RECEIPT_PANELS)
    if not isinstance(panel, ReceiptPanel):
        raise TypeError("register_receipt_panel takes a ReceiptPanel.")
    slots.contribute_legacy("receipt panel", slots.RECEIPT_PANELS, panel, caller=_caller_label())
    return panel


# ------------------------------------------------------------------------------------ helpers


def _writable_ids(actor: Any, model: type) -> set[UUID]:
    """The rows of ``model`` the actor changes, read once per request for each table (#283)."""
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import authorized_queryset

    def load() -> frozenset[UUID]:
        try:
            return frozenset(authorized_queryset(model, user=actor, action="update").values_list("pk", flat=True))
        except PermissionDenied:
            return frozenset()

    key = (model._meta.label_lower, getattr(actor, "pk", None))
    return set(request_memo("med_finance.writable_ids", key, load))


def _container(actor: Any, model: type, record_id: object, *, field: str, write: bool = False, lock: bool = False):
    from skeleton.access.policies import authorized_queryset

    pk = as_uuid(record_id, field=field)
    if write:
        rows = authorized_queryset(model, user=actor, action="update").filter(pk=pk)
        found = (rows.select_for_update() if lock else rows).first()
        if found is not None:
            return found
    found = authorized_queryset(model, user=actor, action="read").filter(pk=pk).first()
    if found is None:
        raise NotFound()
    if write:
        raise Forbidden()
    return found


def priced_codes(actor: Any, codes: tuple[str, ...]) -> frozenset[str]:
    """The codes with an active item in the default price list, in one read (#283).

    ``price_for`` code by code read the list, the item and its changes for each one; the step
    "Preços" of the clinic setup only asks which codes have a price. No readable default list:
    none (as ``price_for`` answering NotFound).
    """
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import authorized_queryset

    try:
        prices = _default(actor, PriceList, None, field="price_list_id")
        rows = authorized_queryset(PriceItem, user=actor, action="read").filter(
            price_list=prices, code__in=[str(code) for code in codes], is_active=True
        )
        return frozenset(rows.values_list("code", flat=True))
    except (NotFound, Forbidden, PermissionDenied):
        return frozenset()


def _default(actor: Any, model: type, record_id: object, *, field: str, write: bool = False):
    """The record asked for, or the organization's default one the actor reads."""
    from skeleton.access.policies import authorized_queryset

    if record_id is not None:
        return _container(actor, model, record_id, field=field, write=write)
    row = authorized_queryset(model, user=actor, action="read").filter(is_default=True).first()
    if row is None:
        raise NotFound()
    if write:
        return _container(actor, model, row.pk, field=field, write=True)
    return row


def _name(value: object, field: str = "name") -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        raise InvalidInput({field: [gettext("Informe um nome de até 120 caracteres.")]})
    return value.strip()


def _write_off_reason(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise InvalidInput({"reason": [gettext("Informe o motivo (até 200 caracteres).")]})
    return value.strip()


def _amount(value: object, field: str = "amount", *, positive: bool = False) -> int:
    # The integer type is the API's business: the pages send what MoneyField cleaned, so the
    # range messages are written for whoever types reais (#154).
    if type(value) is not int:
        raise InvalidInput({field: [gettext("Informe o valor como um número inteiro de centavos.")]})
    if positive and value < 1:
        raise InvalidInput({field: [gettext("Informe um valor maior que zero.")]})
    if value < 0:
        raise InvalidInput({field: [gettext("O valor não pode ser negativo.")]})
    if value > MAX_AMOUNT:
        raise InvalidInput({field: [gettext("Informe até R$ 1.000.000.000,00.")]})
    return value


def _clean_price(values: dict[str, Any]) -> dict[str, Any]:
    import re

    clean: dict[str, Any] = {}
    if "code" in values:
        code = values["code"]
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", code):
            raise InvalidInput({"code": [gettext("Use até 40 letras, números, ponto, hífen ou sublinhado.")]})
        clean["code"] = code
    if "description" in values:
        description = values["description"]
        if not isinstance(description, str) or not description.strip() or len(description) > 200:
            raise InvalidInput({"description": [gettext("Informe uma descrição de até 200 caracteres.")]})
        clean["description"] = description.strip()
    if "amount" in values:
        clean["amount"] = _amount(values["amount"])
    if "is_active" in values:
        if type(values["is_active"]) is not bool:
            raise InvalidInput({"is_active": [gettext("Use verdadeiro ou falso.")]})
        clean["is_active"] = values["is_active"]
    return clean


def _add_price_change(actor: Any, item: PriceItem, amount: int, valid_from: date, *, sysid: UUID | None = None) -> None:
    """Record a new price of the item from a day on; never before the latest one it has (#212)."""
    from skeleton.access.policies import require_parent_action

    latest = PriceChange.objects.filter(item=item).order_by("-valid_from", "-created_at").first()
    if latest is not None and valid_from < latest.valid_from:
        raise InvalidInput(
            {
                "valid_from": [
                    gettext("Use uma data igual ou depois da última vigência, de %(day)s.")
                    % {"day": latest.valid_from.strftime("%d/%m/%Y")}
                ]
            }
        )
    require_parent_action(PriceChange, item.price_list, user=actor, action="create")
    change = PriceChange(
        organization_id=item.organization_id,
        price_list_id=item.price_list_id,
        item=item,
        amount=amount,
        valid_from=valid_from,
        changed_by_id=actor.pk,
    )
    if sysid is not None:
        change.sysid = sysid
    change.save()
    # The item's revision moves with its price: a page opened before the change does not save over it.
    item.save(update_fields={"updated_at"})


def _patient_ids(value: object) -> tuple[UUID, ...]:
    if not isinstance(value, tuple) or len(value) > 200:
        raise InvalidInput({"patient_ids": [gettext("Informe até 200 pacientes.")]})
    return tuple(as_uuid(item, field="patient_ids") for item in value)


def _grant(actor: Any, table: str, record_id: UUID, groups: tuple[UUID, ...], actions: tuple[str, ...]) -> None:
    from skeleton.service_api.access import AccessService

    access = AccessService()
    for group in groups:
        for action in actions:
            access.grant_record_access(actor=actor, table_key=table, record_id=record_id, action=action, group_id=group)


def _charge_detail(actor: Any, charge: Charge) -> ChargeDetail:
    from skeleton.access.policies import authorized_queryset

    items = authorized_queryset(ChargeItem, user=actor, action="read").filter(charge=charge)
    return ChargeDetail(
        charge_info(charge),
        tuple(charge_item_info(row) for row in items.order_by("created_at", "sysid")),
        charge.desk_id in _writable_ids(actor, CashDesk),
    )


# ------------------------------------------------------------------------------------ service


class FinanceService(PayablesService, AccountingService, CollectionService, ServiceAPI):
    """The clinic's front desk (prices, charges, payments, cash sessions, receipts) and accounts payable, on the ledger."""

    app_label = APP_LABEL

    # ------------------------------------------------------------------ setup

    @service_method(read_only=False, since="0.1.0")
    def setup(
        self,
        *,
        actor: Any,
        desk_name: str = "",
        price_list_name: str = "",
        writer_group_ids: tuple[UUID, ...] = (),
        reader_group_ids: tuple[UUID, ...] = (),
        price_manager_group_ids: tuple[UUID, ...] = (),
        idempotency_key: str,
    ) -> DeskInfo:
        """Create the default price list and cash desk, and prepare the ledger book for them.

        Autorização: a capacidade ``access.manage``, ``create`` nas tabelas de preços e de caixas,
        e a gestão do livro contábil padrão (que é criado se não existir).
        Erros: Forbidden; InvalidInput para nome inválido ou mais de 20 grupos;
        Conflict("already_set_up") com um caixa padrão criado por outra chave; Unavailable com o
        livro contábil desativado.
        Efeitos: cria o livro padrão (se faltar), aplica o plano de serviços, cria as contas e
        vincula as chaves do financeiro; cria a tabela de preços e o caixa padrão (privados, do
        ator), dá ao papel ``member`` leitura e alteração das duas tabelas, concede leitura aos
        grupos de leitura, leitura e alteração do caixa aos de escrita e alteração da tabela de
        preços aos gestores de preço. A mesma chave devolve o já criado.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService
        from skeleton.tenancy.context import current_context

        from . import ledger_bridge

        key = common.key(idempotency_key)
        desk_label = _name(desk_name or gettext("Caixa da recepção"), "desk_name")
        list_label = _name(price_list_name or gettext("Tabela particular"), "price_list_name")
        writers = common.group_ids(writer_group_ids, "writer_group_ids")
        readers = tuple(
            group for group in common.group_ids(reader_group_ids, "reader_group_ids") if group not in writers
        )
        price_managers = common.group_ids(price_manager_group_ids, "price_manager_group_ids")
        common.require_access_manager(actor)
        if not (
            has_table_permission(CashDesk, user=actor, action="create")
            and has_table_permission(PriceList, user=actor, action="create")
        ):
            raise Forbidden()
        desk_id = common.deterministic_id("desk", actor, key)
        existing = CashDesk.objects.filter(pk=desk_id).first()
        if existing is not None:
            return desk_info(existing, writable=True)
        if CashDesk.objects.filter(is_default=True).exists():
            raise Conflict("already_set_up")
        book_id, accounts = ledger_bridge.setup_book(actor)
        organization = current_context().organization_id
        prices = PriceList(
            sysid=common.deterministic_id("price-list", actor, key),
            organization_id=organization,
            owner_id=actor.pk,
            visibility=PriceList.Visibility.PRIVATE,
            name=list_label,
            is_default=True,
        )
        prices.save()
        desk = CashDesk(
            sysid=desk_id,
            organization_id=organization,
            owner_id=actor.pk,
            visibility=CashDesk.Visibility.PRIVATE,
            name=desk_label,
            book_id=book_id,
            price_list=prices,
            payment_accounts=accounts,
            is_default=True,
        )
        desk.save()
        access = AccessService()
        for table in MEMBER_TABLES:
            access.grant_member_table_access(actor=actor, table_key=table, actions=("read", "update"))
        _grant(actor, PRICE_LIST_TABLE, prices.pk, writers + readers + price_managers, ("read",))
        _grant(actor, PRICE_LIST_TABLE, prices.pk, price_managers, ("update",))
        _grant(actor, DESK_TABLE, desk.pk, writers + readers, ("read",))
        _grant(actor, DESK_TABLE, desk.pk, writers, ("update",))
        return desk_info(desk, writable=True)

    @service_method(read_only=True, since="0.1.0")
    def desks(self, *, actor: Any) -> tuple[DeskInfo, ...]:
        """The cash desks the actor reads, the default first.

        Autorização: leitura de cada caixa.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        def load() -> tuple[DeskInfo, ...]:
            rows = authorized_queryset(CashDesk, user=actor, action="read").order_by("-is_default", "name", "sysid")
            found = list(rows[:100])
            # The menu of every page asks this (#464): who reads no desk needs no second query.
            writable = _writable_ids(actor, CashDesk) if found else ()
            return tuple(desk_info(row, writable=row.pk in writable) for row in found)

        return request_memo("med_finance.desks", actor.pk, load)

    @service_method(read_only=True, since="0.32.0")
    def period_totals(self, *, actor: Any, start: date, end: date) -> PeriodTotals:
        """What came in and went out between two local days, both included, up to 366 (#460).

        The same net as ``receipts_report`` and ``bill_payments_report``, without their lines: at
        most four queries, whatever the number of payments.
        Autorização: leitura de cada caixa e de cada carteira; sem nenhum, o valor é ``None``.
        Erros: InvalidInput para data inválida, fim antes do início ou período acima de 366 dias.
        Efeitos: nenhum.
        """
        from django.db.models import F, Sum

        from skeleton.access.policies import authorized_queryset

        from .models import BillPayment

        low, high = _report_period(actor, start, end)
        received = paid = None
        if self.desks(actor=actor):
            received = (
                authorized_queryset(Payment, user=actor, action="read")
                .filter(received_at__gte=low, received_at__lt=high)
                .exclude(status=Payment.Status.REVERSED)
                .aggregate(total=Sum("amount"))["total"]
                or 0
            )
        if self.wallets(actor=actor):
            paid = (
                authorized_queryset(BillPayment, user=actor, action="read")
                .filter(paid_on__gte=start, paid_on__lte=end)
                .exclude(status=BillPayment.Status.REVERSED)
                .aggregate(total=Sum(F("amount") + F("interest_amount") - F("discount_amount")))["total"]
                or 0
            )
        return PeriodTotals(start, end, received, paid)

    @service_method(read_only=True, since="0.32.0")
    def finance_use(self, *, actor: Any) -> FinanceUse:
        """What the finances are to the actor (#460): whether it receives, pays the bills or manages.

        Only presentation: the menu and the home show each person what it uses.
        Autorização: vínculo ativo do ator; só os caixas e as carteiras que ele lê.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return request_memo("med_finance.finance_use", actor.pk, lambda: _finance_use(actor))

    @service_method(read_only=False, since="0.2.0")
    def set_fiscal_issuer(self, *, actor: Any, desk_id: UUID, fiscal_issuer: str, expected_revision: int) -> DeskInfo:
        """Say who issues the fiscal document of the desk's payments: "practice" or "professional", with CAS.

        "professional" is for the professional who receives directly inside a clinic: the
        professional of the appointment issues, with the CPF; a charge without one falls back to
        the practice. Nothing already issued changes.
        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden se só lê o caixa; InvalidInput para valor desconhecido;
        Conflict("stale_revision").
        Efeitos: grava a configuração do caixa.
        """
        if fiscal_issuer not in CashDesk.FiscalIssuer.values:
            raise InvalidInput({"fiscal_issuer": [gettext("Emitente fiscal desconhecido.")]})
        desk = _container(actor, CashDesk, desk_id, field="desk_id", write=True, lock=True)
        common.check_revision(desk, expected_revision)
        common.apply_changes(desk, {"fiscal_issuer": fiscal_issuer})
        return desk_info(desk, writable=True)

    @service_method(read_only=True, since="0.5.0")
    def managed_desks(self, *, actor: Any) -> tuple[DeskInfo, ...]:
        """The cash desks of the organization for whom manages their access (#219), the default first.

        For the page of what exists, Configurações › Financeiro › Caixas (#239), opened once the
        finance is set up, instead of the first form.
        Autorização: a capacidade ``access.manage`` e leitura de cada caixa.
        Erros: Forbidden sem a capacidade.
        Efeitos: nenhum.
        """
        common.require_access_manager(actor)
        return self.desks(actor=actor)

    @service_method(read_only=False, since="0.5.0")
    def rename_desk(self, *, actor: Any, desk_id: UUID, name: str, expected_revision: int) -> DeskInfo:
        """Rename a cash desk, with CAS (#219); its book, accounts and access stay as they are.

        Autorização: a capacidade ``access.manage`` e alteração do caixa.
        Erros: Forbidden; NotFound para caixa inexistente, de outra organização ou ilegível; InvalidInput
        para nome vazio ou com mais de 120 caracteres; Conflict("stale_revision").
        Efeitos: grava o nome novo (auditado pelo núcleo); o mesmo nome não muda nada.
        """
        clean = _name(name)
        common.require_access_manager(actor)
        desk = _container(actor, CashDesk, desk_id, field="desk_id", write=True, lock=True)
        common.check_revision(desk, expected_revision)
        common.apply_changes(desk, {"name": clean})
        return desk_info(desk, writable=True)

    @service_method(read_only=True, since="0.1.0")
    def price_lists(self, *, actor: Any) -> tuple[PriceListInfo, ...]:
        """The price lists the actor reads, the default first.

        Autorização: leitura de cada tabela de preços.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(PriceList, user=actor, action="read").order_by("-is_default", "name", "sysid")
        writable = _writable_ids(actor, PriceList)
        return tuple(price_list_info(row, writable=row.pk in writable) for row in rows[:100])

    # ------------------------------------------------------------------ prices

    @service_method(read_only=True, since="0.1.0")
    def price_items(
        self, *, actor: Any, price_list_id: UUID | None = None, query: str = "", active_only: bool = True
    ) -> tuple[PriceItemInfo, ...]:
        """Items of a price list (the default one when not informed), by code, with the amount in force today.

        Autorização: leitura da tabela de preços.
        Erros: NotFound para tabela ilegível ou sem tabela padrão; InvalidInput para busca longa demais.
        Efeitos: nenhum.
        """
        from django.db.models import Q

        from skeleton.access.policies import authorized_queryset

        if not isinstance(query, str) or len(query) > 100:
            raise InvalidInput({"query": [gettext("Use até 100 caracteres.")]})
        prices = _default(actor, PriceList, price_list_id, field="price_list_id")
        rows = authorized_queryset(PriceItem, user=actor, action="read").filter(price_list=prices)
        if active_only:
            rows = rows.filter(is_active=True)
        if query.strip():
            rows = rows.filter(Q(code__icontains=query.strip()) | Q(description__icontains=query.strip()))
        return _price_item_infos(rows.order_by("code", "sysid")[:500], _today(actor))

    @service_method(read_only=True, since="0.5.0")
    def price_item(self, *, actor: Any, item_id: UUID) -> PriceItemInfo:
        """One item of a price list, active or not, with the amount in force today and the next change.

        Autorização: leitura da tabela de preços.
        Erros: NotFound para item inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        return price_item_info(common.row(actor, PriceItem, item_id, field="item_id", write=False), day=_today(actor))

    @service_method(read_only=True, since="0.5.0")
    def price_history(self, *, actor: Any, item_id: UUID) -> tuple[PriceChangeInfo, ...]:
        """The prices of an item, newest first, down to the amount it was created with (#212).

        ``in_force`` marks the one that holds today; a change dated after today is scheduled.
        Autorização: leitura da tabela de preços.
        Erros: NotFound para item inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        item = common.row(actor, PriceItem, item_id, field="item_id", write=False)
        today = _today(actor)
        changes = list(
            authorized_queryset(PriceChange, user=actor, action="read")
            .filter(item=item)
            .order_by("valid_from", "created_at", "sysid")
        )
        current = item.pk
        for change in changes:
            if change.valid_from <= today:
                current = change.pk
        rows = [
            PriceChangeInfo(
                item.pk, item.pk, item.amount, None, item.created_by, as_utc(item.created_at), current == item.pk
            )
        ]
        rows += [
            PriceChangeInfo(
                row.pk,
                item.pk,
                row.amount,
                row.valid_from,
                row.changed_by_id,
                as_utc(row.created_at),
                row.pk == current,
            )
            for row in changes
        ]
        return tuple(reversed(rows))

    @service_method(read_only=True, since="0.1.0")
    def price_for(self, *, actor: Any, code: str, price_list_id: UUID | None = None) -> PriceItemInfo | None:
        """The active item of a code (the appointment type's billing code) with its amount today, or ``None``.

        Autorização: leitura da tabela de preços.
        Erros: NotFound para tabela ilegível ou sem tabela padrão.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        prices = _default(actor, PriceList, price_list_id, field="price_list_id")
        row = (
            authorized_queryset(PriceItem, user=actor, action="read")
            .filter(price_list=prices, code=str(code), is_active=True)
            .first()
        )
        return price_item_info(row, day=_today(actor)) if row is not None else None

    @service_method(read_only=False, since="0.1.0")
    def add_price_item(
        self,
        *,
        actor: Any,
        code: str,
        description: str,
        amount: int,
        price_list_id: UUID | None = None,
        idempotency_key: str,
    ) -> PriceItemInfo:
        """Add an item to a price list (the default one when not informed).

        An item is never removed: one deactivated keeps its code, and reactivating it brings it back.
        Autorização: alteração na tabela de preços.
        Erros: NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("duplicate_code") para
        código que a tabela já tem, ativo ou não, com a mensagem que diz o código.
        Efeitos: grava o item. A mesma chave devolve o já gravado.
        """
        from skeleton.access.policies import require_parent_action

        key = common.key(idempotency_key)
        values = _clean_price({"code": code, "description": description, "amount": amount})
        sysid = common.deterministic_id("price-item", actor, key)
        existing = PriceItem.objects.filter(pk=sysid).first()
        if existing is not None:
            return price_item_info(existing, day=_today(actor))
        prices = _default(actor, PriceList, price_list_id, field="price_list_id", write=True)
        require_parent_action(PriceItem, prices, user=actor, action="create")
        if PriceItem.objects.filter(price_list=prices, code=values["code"]).exists():
            raise Conflict(
                "duplicate_code", gettext("Já existe um item com o código %(code)s.") % {"code": values["code"]}
            )
        row = PriceItem(sysid=sysid, organization_id=prices.organization_id, price_list=prices, **values)
        row.save()
        return price_item_info(row, [], day=_today(actor))

    @service_method(read_only=False, since="0.1.0")
    def update_price_item(
        self, *, actor: Any, item_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> PriceItemInfo:
        """Change the description or activity of a price item, with CAS (the code never changes).

        ``is_active`` false deactivates the item (it leaves new charges) and true reactivates it.
        An ``amount`` is a new price from today on, as ``change_price`` (#212).
        Autorização: alteração na tabela de preços.
        Erros: NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram; contas já criadas não mudam.
        """
        values = common.changes_dict(changes)
        common.refuse_unknown(values, ("description", "amount", "is_active"))
        clean = _clean_price(values)
        row = common.row(actor, PriceItem, item_id, field="item_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        amount = clean.pop("amount", None)
        today = _today(actor)
        if amount is not None and amount != price_item_info(row, day=today).amount:
            _add_price_change(actor, row, amount, today)
        common.apply_changes(row, clean)
        return price_item_info(row, day=today)

    @service_method(read_only=False, since="0.5.0")
    def change_price(
        self, *, actor: Any, item_id: UUID, amount: int, valid_from: date, idempotency_key: str
    ) -> PriceItemInfo:
        """Give a price item a new amount from a day on (#212); the price before it keeps its days.

        A charge takes the amount in force on the day it is created and keeps it: charges already
        created never change. A day in the future schedules the change. Several changes on the same
        day: the last one recorded holds.
        Autorização: alteração na tabela de preços.
        Erros: NotFound; Forbidden; InvalidInput para valor negativo ou acima do limite, ou para
        vigência que não é data ou que vem antes da última vigência do item.
        Efeitos: grava a vigência no histórico do item. A mesma chave devolve o item sem gravar de novo.
        """
        key = common.key(idempotency_key)
        value = _amount(amount)
        if not isinstance(valid_from, date) or isinstance(valid_from, datetime):
            raise InvalidInput({"valid_from": [gettext("Informe a data a partir da qual o preço vale.")]})
        row = common.row(actor, PriceItem, item_id, field="item_id", write=True, lock=True)
        sysid = common.deterministic_id("price-change", actor, key)
        if not PriceChange.objects.filter(pk=sysid).exists():
            _add_price_change(actor, row, value, valid_from, sysid=sysid)
        return price_item_info(row, day=_today(actor))

    @service_method(read_only=False, since="0.32.0")
    def change_prices(
        self, *, actor: Any, changes: tuple[PriceChangeInput, ...], valid_from: date, idempotency_key: str
    ) -> tuple[PriceItemInfo, ...]:
        """Give several price items a new amount from the same day on (#463), all of them or none.

        The same rules as ``change_price`` for each item: a charge already created keeps its amount,
        a day ahead schedules the change. Each item is checked by its revision. An item whose amount
        today is already the new one is left as it is when the day is not ahead.
        Autorização: alteração na tabela de preços de cada item.
        Erros: NotFound; Forbidden; InvalidInput para lista vazia, repetida ou acima de 300 itens, valor
        inválido, ou data que não é data ou vem antes da última vigência de um item, com o nome dele;
        Conflict("stale_revision") quando um item mudou desde a leitura.
        Efeitos: grava uma vigência por item. A mesma chave devolve os itens sem gravar de novo.
        """
        from skeleton.access.policies import authorized_queryset

        key = common.key(idempotency_key)
        if (
            not isinstance(changes, tuple)
            or not 1 <= len(changes) <= MAX_PRICE_CHANGES
            or not all(isinstance(item, PriceChangeInput) for item in changes)
        ):
            raise InvalidInput({"changes": [gettext("Escolha de 1 a 300 itens.")]})
        wanted = {as_uuid(item.item_id, field="item_id"): item for item in changes}
        if len(wanted) != len(changes):
            raise InvalidInput({"changes": [gettext("Informe cada item uma vez.")]})
        if not isinstance(valid_from, date) or isinstance(valid_from, datetime):
            raise InvalidInput({"valid_from": [gettext("Informe a data a partir da qual o preço vale.")]})
        for item in changes:
            _amount(item.amount)
        # Always in the same order, so two people adjusting at once wait instead of blocking each other.
        rows = list(
            authorized_queryset(PriceItem, user=actor, action="update")
            .filter(pk__in=wanted)
            .select_related("price_list")
            .select_for_update(of=("self",))
            .order_by("sysid")
        )
        if len(rows) != len(wanted):
            readable = authorized_queryset(PriceItem, user=actor, action="read").filter(pk__in=wanted).count()
            raise Forbidden() if readable == len(wanted) else NotFound()
        ids = {row.pk: common.deterministic_id("price-changes", actor, f"{key}:{row.pk}") for row in rows}
        done = set(PriceChange.objects.filter(pk__in=ids.values()).values_list("pk", flat=True))
        today = _today(actor)
        before = {info.sysid: info.amount for info in _price_item_infos(rows, today)}
        for row in rows:
            change = wanted[row.pk]
            if ids[row.pk] in done:
                continue
            common.check_revision(row, change.expected_revision)
            if valid_from <= today and before[row.pk] == change.amount:
                continue
            try:
                _add_price_change(actor, row, change.amount, valid_from, sysid=ids[row.pk])
            except InvalidInput as error:
                raise InvalidInput(
                    {name: [f"{row.description}: {text}" for text in texts] for name, texts in error.errors.items()}
                ) from None
        return _price_item_infos(rows, today)

    # ------------------------------------------------------------------ cash sessions

    @service_method(read_only=True, since="0.1.0")
    def current_session(self, *, actor: Any, desk_id: UUID | None = None) -> SessionInfo | None:
        """The open session of a cash desk (the default one when not informed), or ``None``.

        Autorização: leitura do caixa.
        Erros: NotFound para caixa ilegível ou sem caixa padrão.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        desk = _default(actor, CashDesk, desk_id, field="desk_id")
        row = authorized_queryset(CashSession, user=actor, action="read").filter(desk=desk, status="open").first()
        return session_info(row) if row is not None else None

    @service_method(read_only=False, since="0.1.0")
    def open_session(
        self, *, actor: Any, desk_id: UUID | None = None, opening_amount: int = 0, idempotency_key: str
    ) -> SessionInfo:
        """Open a session of the cash desk with the cash in the drawer.

        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden; InvalidInput para valor inválido; Conflict("session_already_open").
        Efeitos: grava a sessão aberta. A mesma chave devolve a já aberta.
        """
        from django.db import IntegrityError, transaction

        from skeleton.access.policies import require_parent_action

        key = common.key(idempotency_key)
        amount = _amount(opening_amount, "opening_amount")
        sysid = common.deterministic_id("session", actor, key)
        existing = CashSession.objects.filter(pk=sysid).first()
        if existing is not None:
            return session_info(existing)
        desk = _default(actor, CashDesk, desk_id, field="desk_id", write=True)
        require_parent_action(CashSession, desk, user=actor, action="create")
        if CashSession.objects.filter(desk=desk, status="open").exists():
            raise Conflict("session_already_open", gettext("Este caixa já tem uma sessão aberta."))
        row = CashSession(
            sysid=sysid,
            organization_id=desk.organization_id,
            desk=desk,
            opened_by_id=actor.pk,
            opened_at=timezone.now(),
            opening_amount=amount,
        )
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError:
            raise Conflict("session_already_open", gettext("Este caixa já tem uma sessão aberta.")) from None
        return session_info(row)

    @service_method(read_only=False, since="0.1.0")
    def add_movement(
        self, *, actor: Any, session_id: UUID, kind: str, amount: int, reason: str, idempotency_key: str
    ) -> MovementInfo:
        """Record a supply or a withdrawal of cash in an open session and post it to the ledger.

        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden; InvalidInput para tipo, valor ou motivo inválidos;
        Conflict("session_closed"); Conflict("insufficient_cash") para sangria maior que o dinheiro
        esperado; Conflict("ledger_rejected") quando o livro recusa (período travado, chave sem conta).
        Efeitos: grava o movimento e o lançamento no livro (regra ``med_finance.cash_supply`` ou
        ``cash_withdrawal``), com a data do dia do movimento no relógio da clínica (#341). A mesma
        chave devolve o já gravado.
        """
        from skeleton.access.policies import require_parent_action

        from . import ledger_bridge

        key = common.key(idempotency_key)
        if kind not in CashMovement.Kind.values:
            raise InvalidInput({"kind": [gettext("Use suprimento ou sangria.")]})
        value = _amount(amount, positive=True)
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise InvalidInput({"reason": [gettext("Informe o motivo (até 200 caracteres).")]})
        sysid = common.deterministic_id("movement", actor, key)
        existing = CashMovement.objects.filter(pk=sysid).first()
        if existing is not None:
            return movement_info(existing)
        session = common.row(actor, CashSession, session_id, field="session_id", write=True, lock=True)
        if session.status != CashSession.Status.OPEN:
            raise Conflict("session_closed", gettext("A sessão do caixa está fechada."))
        if kind == CashMovement.Kind.WITHDRAWAL and value > _expected_cash(session):
            raise Conflict("insufficient_cash", gettext("A sangria é maior que o dinheiro esperado no caixa."))
        require_parent_action(CashMovement, session, user=actor, action="create")
        row = CashMovement(
            sysid=sysid,
            organization_id=session.organization_id,
            session=session,
            kind=kind,
            amount=value,
            reason=reason.strip(),
            at=timezone.now(),
        )
        row.save()
        with _ledger_errors():
            row.ledger_entry = ledger_bridge.post_movement(
                actor,
                movement=row,
                desk=session.desk,
                # The clinic's day of the movement (#341): in UTC a late movement falls on the next day.
                on=timezone.localtime(row.at, _zone(actor)).date(),
                idempotency_key=f"med_finance:movement:{row.pk}",
            )
        row.save(update_fields={"ledger_entry"})
        return movement_info(row)

    @service_method(read_only=False, since="0.1.0")
    def close_session(
        self,
        *,
        actor: Any,
        session_id: UUID,
        counted_amount: int,
        expected_revision: int,
        note: str = "",
        counted_by_method: tuple[tuple[str, int], ...] = (),
    ) -> SessionInfo:
        """Close a session with the counted cash and the amounts of the other methods; the differences are recorded.

        Who receives at the desk closes it, whoever opened the session (#196): the finance team
        checks and closes the session the reception opened. ``closed_by`` is who closed it.
        ``counted_by_method`` (#214) is what the statement or the card machine says for the methods
        other than cash, as ``(("pix", 20000), ...)``; a method left out is not checked. The session
        records, by method, what it received (registered payments) and what was informed:
        ``SessionInfo.conference`` gives expected, informed and difference of each one.
        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden para quem só lê o caixa; InvalidInput para valor, observação ou
        forma inválida, repetida ou em dinheiro em ``counted_by_method``; Conflict("session_closed") ou
        Conflict("stale_revision").
        Efeitos: grava quem fechou, quando, valor contado, esperado e diferença do dinheiro e o esperado e
        o informado das outras formas; a sessão fechada não recebe pagamento nem movimento.
        """
        counted = _amount(counted_amount, "counted_amount")
        others = _counted_by_method(counted_by_method)
        if not isinstance(note, str) or len(note) > 300:
            raise InvalidInput({"note": [gettext("Use até 300 caracteres.")]})
        session = common.row(actor, CashSession, session_id, field="session_id", write=True, lock=True)
        common.check_revision(session, expected_revision)
        if session.status != CashSession.Status.OPEN:
            raise Conflict("session_closed", gettext("A sessão do caixa já está fechada."))
        expected = _expected_cash(session)
        common.apply_changes(
            session,
            {
                "status": CashSession.Status.CLOSED,
                "closed_by_id": actor.pk,
                "closed_at": timezone.now(),
                "counted_amount": counted,
                "expected_amount": expected,
                "difference": counted - expected,
                "note": note.strip(),
                "expected_by_method": _expected_by_method(session),
                "counted_by_method": others,
            },
        )
        return session_info(session)

    @service_method(read_only=True, since="0.5.0")
    def closing_check(
        self,
        *,
        actor: Any,
        session_id: UUID,
        counted_amount: int,
        counted_by_method: tuple[tuple[str, int], ...] = (),
    ) -> ClosingCheck:
        """What closing the session with these amounts would record, without closing it (#214).

        The check by method (cash and each other method received or informed: expected, informed,
        difference), the charges of the desk still open, due today or before, and the private
        appointments seen today with no charge yet (#465).
        Autorização: leitura do caixa e, de cada consulta, a da agenda dela.
        Erros: NotFound para sessão ilegível; InvalidInput como em ``close_session``.
        Efeitos: nenhum.
        """
        counted = _amount(counted_amount, "counted_amount")
        others = _counted_by_method(counted_by_method)
        session = common.row(actor, CashSession, session_id, field="session_id", write=False)
        today = _today(actor)
        midnight = datetime.combine(today, datetime.min.time(), tzinfo=_zone(actor))
        return ClosingCheck(
            session_info(session),
            _conference(_expected_cash(session), counted, _expected_by_method(session), others),
            *_open_charges(session.desk_id, today),
            self.unbilled_appointments(actor=actor, start=midnight, limit=200),
        )

    @service_method(read_only=True, since="0.1.0")
    def session_report(self, *, actor: Any, session_id: UUID) -> SessionReport:
        """Totals of a session: by payment method, supplies, withdrawals and the expected cash.

        Autorização: leitura do caixa.
        Erros: NotFound para sessão ilegível.
        Efeitos: nenhum.
        """
        from django.db.models import Sum

        from skeleton.access.policies import authorized_queryset

        session = common.row(actor, CashSession, session_id, field="session_id", write=False)
        movements = authorized_queryset(CashMovement, user=actor, action="read").filter(session=session)
        totals = {row["kind"]: row["total"] for row in movements.values("kind").annotate(total=Sum("amount"))}
        return SessionReport(
            session_info(session),
            _payments_by_method(actor, session),
            totals.get("supply", 0) or 0,
            totals.get("withdrawal", 0) or 0,
            _expected_cash(session),
            tuple(movement_info(row) for row in movements.order_by("at", "sysid")),
            bill_cash_payments(session),
        )

    @service_method(read_only=True, since="0.1.0")
    def sessions(
        self,
        *,
        actor: Any,
        desk_id: UUID | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        cursor: str | None = None,
        page_size: int = 50,
    ) -> Page[SessionInfo]:
        """Sessions of a cash desk, newest first.

        Autorização: leitura do caixa.
        Erros: NotFound; InvalidInput para datas sem fuso, cursor ou tamanho inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        desk = _default(actor, CashDesk, desk_id, field="desk_id")
        rows = authorized_queryset(CashSession, user=actor, action="read").filter(desk=desk)
        for value, name, lookup in ((start, "start", "opened_at__gte"), (end, "end", "opened_at__lt")):
            if value is not None:
                if not isinstance(value, datetime) or value.tzinfo is None:
                    raise InvalidInput({name: [gettext("Informe data e hora com fuso.")]})
                rows = rows.filter(**{lookup: value})
        return paginate(
            rows.order_by("-opened_at", "-sysid"),
            convert=session_info,
            cursor=cursor,
            page_size=page_size,
            key=("-opened_at", "-sysid"),
        )

    # ------------------------------------------------------------------ charges

    @service_method(read_only=False, since="0.1.0")
    def create_charge(
        self,
        *,
        actor: Any,
        patient_id: UUID,
        items: tuple[ChargeItemInput, ...],
        desk_id: UUID | None = None,
        due_date: date | None = None,
        payer_name: str = "",
        payer_document: str = "",
        appointment_id: UUID | None = None,
        origin_app: str = "",
        origin_key: str = "",
        confirm: bool = True,
        note: str = "",
        idempotency_key: str,
    ) -> ChargeDetail:
        """Create a charge of the patient at a desk; confirmed (the default), it becomes a receivable title.

        With ``origin_app`` (a registered charge origin) and ``origin_key``, the same origin returns
        the same charge.
        With ``appointment_id``, the charge is the appointment's: one appointment has at most one
        live (not cancelled) charge (#213).
        Autorização: alteração no caixa e leitura do paciente (e da consulta, quando informada).
        Erros: NotFound; Forbidden; InvalidInput para itens, valores, pagador, origem não registrada,
        consulta de outro paciente, cancelada ou com falta, ou total zero ao confirmar;
        Conflict("appointment_charged") para consulta que já tem conta viva, com a mensagem que diz a
        conta; Conflict("ledger_rejected").
        Efeitos: grava a conta e os itens; ao confirmar, cria o título no livro (sem nome nem
        documento do paciente, só ``party_ref``) e publica ``charge_confirmed``. A mesma chave
        devolve a já criada.
        """
        from applications.med_patients.service_api import PatientService
        from skeleton.access.policies import require_parent_action
        from skeleton.service_api.sequences import SequenceService

        from .extension import charge_origin
        from .registration import CHARGE_SEQUENCE

        key = common.key(idempotency_key)
        if origin_app or origin_key:
            if charge_origin(origin_app) is None:
                raise InvalidInput({"origin_app": [gettext("Origem de conta não registrada.")]})
            if not isinstance(origin_key, str) or not 1 <= len(origin_key) <= 80:
                raise InvalidInput({"origin_key": [gettext("Informe a chave da origem (até 80 caracteres).")]})
            existing = Charge.objects.filter(origin_app=origin_app, origin_key=origin_key).first()
            if existing is not None:
                return _charge_detail(actor, existing)
        sysid = common.deterministic_id("charge", actor, key)
        existing = Charge.objects.filter(pk=sysid).first()
        if existing is not None:
            return _charge_detail(actor, existing)
        name, document = _clean_payer(payer_name, payer_document)
        if not isinstance(note, str) or len(note) > 300:
            raise InvalidInput({"note": [gettext("Use até 300 caracteres.")]})
        if due_date is not None and not isinstance(due_date, date):
            raise InvalidInput({"due_date": [gettext("Informe uma data.")]})
        desk = _default(actor, CashDesk, desk_id, field="desk_id", write=True)
        require_parent_action(Charge, desk, user=actor, action="create")
        patient = PatientService().summary(actor=actor, patient_id=as_uuid(patient_id, field="patient_id"))
        appointment = None
        if appointment_id is not None:
            from applications.med_scheduling.service_api import SchedulingService

            appointment = (
                SchedulingService()
                .appointment(actor=actor, appointment_id=as_uuid(appointment_id, field="appointment_id"))
                .appointment
            )
            if appointment.patient_id != patient.sysid:
                raise InvalidInput({"appointment_id": [gettext("A consulta é de outro paciente.")]})
            if appointment.status in ("cancelled", "no_show"):
                raise InvalidInput({"appointment_id": [gettext("A consulta foi cancelada ou o paciente faltou.")]})
            # One live charge per appointment (#213): the desk is locked, so two tabs do not both create one.
            _container(actor, CashDesk, desk.pk, field="desk_id", write=True, lock=True)
            taken = _active_charge(appointment.sysid)
            if taken is not None:
                raise Conflict(
                    "appointment_charged",
                    gettext("A consulta %(appointment)s já tem a conta %(charge)s.")
                    % {"appointment": appointment.code, "charge": taken.code},
                )
        number = SequenceService().next_number(actor=actor, key=CHARGE_SEQUENCE)
        charge = Charge(
            sysid=sysid,
            organization_id=desk.organization_id,
            desk=desk,
            code=number.formatted,
            patient_id=patient.sysid,
            payer_name=name,
            payer_document=document,
            due_date=due_date or _today(actor),
            origin_app=origin_app,
            origin_key=origin_key,
            appointment_id=appointment.sysid if appointment else None,
            note=note.strip(),
        )
        charge.save()
        for row in _item_rows(actor, charge, desk, items, keyed=True):
            row.save()
        _recalculate(charge)
        if confirm:
            _confirm(actor, charge)
        return _charge_detail(actor, charge)

    @service_method(read_only=False, since="0.1.0")
    def add_item(self, *, actor: Any, charge_id: UUID, item: ChargeItemInput, expected_revision: int) -> ChargeDetail:
        """Add a line to a draft charge, with CAS on the charge.

        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("not_draft") ou Conflict("stale_revision").
        Efeitos: grava o item e recalcula o total.
        """
        charge = _charge(actor, charge_id, write=True, lock=True)
        common.check_revision(charge, expected_revision)
        if charge.status != Charge.Status.DRAFT:
            raise Conflict("not_draft", gettext("Só a conta em rascunho muda de itens."))
        for row in _item_rows(actor, charge, charge.desk, (item,)):
            row.save()
        _recalculate(charge)
        return _charge_detail(actor, charge)

    @service_method(read_only=False, since="0.1.0")
    def remove_item(self, *, actor: Any, charge_id: UUID, item_id: UUID, expected_revision: int) -> ChargeDetail:
        """Remove a line of a draft charge, with CAS on the charge.

        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden; Conflict("not_draft") ou Conflict("stale_revision").
        Efeitos: exclusão lógica do item e novo total.
        """
        charge = _charge(actor, charge_id, write=True, lock=True)
        common.check_revision(charge, expected_revision)
        if charge.status != Charge.Status.DRAFT:
            raise Conflict("not_draft", gettext("Só a conta em rascunho muda de itens."))
        row = ChargeItem.objects.filter(charge=charge, pk=as_uuid(item_id, field="item_id")).first()
        if row is None:
            raise NotFound()
        row.delete()
        _recalculate(charge)
        return _charge_detail(actor, charge)

    @service_method(read_only=False, since="0.1.0")
    def confirm_charge(self, *, actor: Any, charge_id: UUID, expected_revision: int) -> ChargeDetail:
        """Confirm a draft charge: its items freeze and it becomes a receivable title in the ledger.

        Autorização: alteração no caixa (e, pelo livro, alteração na conta, que é a origem do título).
        Erros: NotFound; Forbidden; InvalidInput para total zero; Conflict("not_draft"),
        Conflict("stale_revision") ou Conflict("ledger_rejected").
        Efeitos: cria o título, grava a situação "em aberto" e publica ``charge_confirmed``.
        """
        charge = _charge(actor, charge_id, write=True, lock=True)
        common.check_revision(charge, expected_revision)
        if charge.status != Charge.Status.DRAFT:
            raise Conflict("not_draft", gettext("A conta já foi confirmada ou cancelada."))
        _confirm(actor, charge)
        return _charge_detail(actor, charge)

    @service_method(read_only=False, since="0.1.0")
    def cancel_charge(self, *, actor: Any, charge_id: UUID, reason: str, expected_revision: int) -> ChargeDetail:
        """Cancel a charge without registered payments (reverse them first); its title is cancelled.

        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden; InvalidInput sem motivo; Conflict("has_payments"),
        Conflict("has_write_offs"), Conflict("cancelled"), Conflict("stale_revision") ou
        Conflict("ledger_rejected").
        Efeitos: grava a situação, o motivo, quando e quem cancelou, cancela o título no livro e publica
        ``charge_cancelled``.
        """
        from . import ledger_bridge

        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise InvalidInput({"reason": [gettext("Informe o motivo (até 200 caracteres).")]})
        charge = _charge(actor, charge_id, write=True, lock=True)
        common.check_revision(charge, expected_revision)
        if charge.status in (Charge.Status.CANCELLED, Charge.Status.PAID):
            raise Conflict("cancelled", gettext("A conta já foi cancelada ou paga."))
        if _has_active_payments(charge):
            raise Conflict("has_payments", gettext("Estorne os pagamentos antes de cancelar a conta."))
        if _has_active_write_offs(charge):
            raise Conflict("has_write_offs", gettext("Estorne as baixas antes de cancelar a conta."))
        if charge.ledger_title:
            with _ledger_errors():
                ledger_bridge.cancel_title(actor, title_id=charge.ledger_title, reason=reason.strip())
        common.apply_changes(
            charge,
            {
                "status": Charge.Status.CANCELLED,
                "cancelled_at": timezone.now(),
                "cancel_reason": reason.strip(),
                "cancelled_by_id": actor.pk,
            },
        )
        _publish_charge(actor, "cancelled", charge)
        return _charge_detail(actor, charge)

    @service_method(read_only=False, since="0.24.0", allow_system=True)
    def cancel_charge_by_origin(self, *, actor: Any, origin_app: str, origin_key: str, reason: str) -> ChargeInfo:
        """Cancel, for the job or consumer of an app, the charge it created by its origin (#426).

        The app's prepayment that was not paid in time (alaorneto/medvita-business#49), say. A
        charge already cancelled is returned as it is; one paid, or with a registered payment, is
        refused, as at the desk.
        Autorização: só em ``system_context`` (``actor=None``), pela app da origem.
        Erros: Forbidden com um ator; NotFound para conta inexistente daquela origem; InvalidInput
        sem motivo ou para origem não registrada; Conflict("has_payments"), Conflict("has_write_offs"),
        Conflict("paid") ou Conflict("ledger_rejected").
        Efeitos: grava a situação, o motivo e quando, sem pessoa, cancela o título no livro e publica
        ``charge_cancelled``.
        """
        from . import ledger_bridge
        from .extension import charge_origin

        _system_only(actor)
        if charge_origin(origin_app) is None:
            raise InvalidInput({"origin_app": [gettext("Origem de conta não registrada.")]})
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise InvalidInput({"reason": [gettext("Informe o motivo (até 200 caracteres).")]})
        charge = (
            Charge.objects.select_for_update()
            .filter(origin_app=origin_app, origin_key=origin_key if isinstance(origin_key, str) else "")
            .first()
        )
        if charge is None:
            raise NotFound()
        if charge.status == Charge.Status.CANCELLED:
            return charge_info(charge)
        if charge.status == Charge.Status.PAID:
            raise Conflict("paid", gettext("A conta já foi paga."))
        if _has_active_payments(charge):
            raise Conflict("has_payments", gettext("Estorne os pagamentos antes de cancelar a conta."))
        if _has_active_write_offs(charge):
            raise Conflict("has_write_offs", gettext("Estorne as baixas antes de cancelar a conta."))
        if charge.ledger_title:
            with _ledger_errors():
                ledger_bridge.cancel_title(None, title_id=charge.ledger_title, reason=reason.strip())
        common.apply_changes(
            charge,
            {"status": Charge.Status.CANCELLED, "cancelled_at": timezone.now(), "cancel_reason": reason.strip()},
        )
        _publish_charge(None, "cancelled", charge)
        return charge_info(charge)

    @service_method(read_only=True, since="0.1.0")
    def charge(self, *, actor: Any, charge_id: UUID) -> ChargeDetail:
        """One charge with its items.

        Autorização: leitura do caixa.
        Erros: NotFound para conta inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        return _charge_detail(actor, _charge(actor, charge_id))

    @service_method(read_only=True, since="0.20.0")
    def charges_by_id(self, *, actor: Any, charge_ids: tuple[UUID, ...]) -> tuple[ChargeInfo, ...]:
        """Up to 50 charges by id in one read (#392), in the order asked.

        A charge that does not exist, is of another organization or that the actor does not read is
        left out, the same way for the three; one repeated in ``charge_ids`` comes once.
        Autorização: leitura de cada caixa.
        Erros: InvalidInput para mais de 50 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if not isinstance(charge_ids, tuple) or len(charge_ids) > 50:
            raise InvalidInput({"charge_ids": [gettext("Informe até 50 contas.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="charge_ids") for item in charge_ids))
        if not wanted:
            return ()

        def load() -> tuple[ChargeInfo, ...]:
            rows = {row.pk: row for row in authorized_queryset(Charge, user=actor, action="read").filter(pk__in=wanted)}
            return tuple(charge_info(rows[pk]) for pk in wanted if pk in rows)

        return request_memo("med_finance.charges_by_id", (wanted, getattr(actor, "pk", None)), load)

    @service_method(read_only=True, since="0.20.0")
    def patients_due(
        self, *, actor: Any, patient_ids: tuple[UUID, ...], on: date | None = None
    ) -> tuple[PatientDueInfo, ...]:
        """Due state of open charges on ``on`` (default: clinic's today) for up to 20 patients (#394).

        Returns only patients with at least one open or partially paid readable charge, in the
        order asked: ``"overdue"`` (earliest due before ``on``), ``"due_today"`` (on ``on``) or
        ``"open"`` (after ``on``). Never returns money amounts.
        Autorização: leitura de cada caixa.
        Erros: InvalidInput para mais de 20 pacientes, identificador inválido ou data inválida.
        Efeitos: nenhum.
        """
        from django.db.models import Min

        from applications.med_patients.service_api import clinic_today
        from skeleton.access.policies import authorized_queryset

        if not isinstance(patient_ids, tuple) or len(patient_ids) > 20:
            raise InvalidInput({"patient_ids": [gettext("Informe até 20 pacientes.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="patient_ids") for item in patient_ids))
        if on is not None and (not isinstance(on, date) or isinstance(on, datetime)):
            raise InvalidInput({"on": [gettext("Informe uma data.")]})
        if not wanted:
            return ()
        day = clinic_today(actor=actor) if on is None else on
        actor_pk = getattr(actor, "pk", None)

        def load() -> tuple[PatientDueInfo, ...]:
            rows = (
                authorized_queryset(Charge, user=actor, action="read")
                .filter(
                    patient_id__in=wanted,
                    status__in=(Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID),
                )
                .values("patient_id")
                .annotate(earliest_due=Min("due_date"))
            )
            found = []
            for row in rows:
                due = row["earliest_due"]
                state = "overdue" if due < day else ("due_today" if due == day else "open")
                found.append(PatientDueInfo(row["patient_id"], state, due))
            return tuple(found)

        batch = request_memo("med_finance.patients_due", (frozenset(wanted), day, actor_pk), load)
        by_patient = {info.patient_id: info for info in batch}
        return tuple(by_patient[pk] for pk in wanted if pk in by_patient)

    @service_method(read_only=True, since="0.1.0")
    def charges(
        self,
        *,
        actor: Any,
        patient_id: UUID | None = None,
        status: str | None = None,
        desk_id: UUID | None = None,
        start: date | None = None,
        end: date | None = None,
        outstanding: bool = False,
        cursor: str | None = None,
        page_size: int = 50,
        patient_ids: tuple[UUID, ...] | None = None,
        code: str = "",
        oldest_due_first: bool = False,
    ) -> Page[ChargeInfo]:
        """Charges of the desks the actor reads, newest first, by patient, status, desk, due date or balance to receive.

        ``outstanding`` keeps only the charges with a balance to receive (open or partially paid);
        ``start`` and ``end`` bound the due date, both included. ``patient_ids`` (up to 200) keeps the
        charges of those patients, as a patient search found them, and ``code`` the charge of that
        number (#215). ``oldest_due_first`` (#465) orders by due date, the most overdue first.
        Autorização: leitura de cada caixa.
        Erros: InvalidInput para situação, datas, ``outstanding``, pacientes, número, cursor ou tamanho inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(Charge, user=actor, action="read")
        if patient_id is not None:
            rows = rows.filter(patient_id=as_uuid(patient_id, field="patient_id"))
        if patient_ids is not None:
            rows = rows.filter(patient_id__in=_patient_ids(patient_ids))
        if not isinstance(code, str) or len(code) > 20:
            raise InvalidInput({"code": [gettext("Use até 20 caracteres.")]})
        if code:
            rows = rows.filter(code=code.strip().upper())
        if desk_id is not None:
            rows = rows.filter(desk_id=as_uuid(desk_id, field="desk_id"))
        if status is not None:
            if status not in Charge.Status.values:
                raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
            rows = rows.filter(status=status)
        if type(outstanding) is not bool:
            raise InvalidInput({"outstanding": [gettext("Informe verdadeiro ou falso.")]})
        if outstanding:
            rows = rows.filter(status__in=(Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID))
        for value, name, lookup in ((start, "start", "due_date__gte"), (end, "end", "due_date__lte")):
            if value is not None:
                if not isinstance(value, date):
                    raise InvalidInput({name: [gettext("Informe uma data.")]})
                rows = rows.filter(**{lookup: value})
        if type(oldest_due_first) is not bool:
            raise InvalidInput({"oldest_due_first": [gettext("Informe verdadeiro ou falso.")]})
        key = ("due_date", "sysid") if oldest_due_first else ("-created_at", "-sysid")
        return paginate(
            rows.order_by(*key),
            convert=charge_info,
            cursor=cursor,
            page_size=page_size,
            key=key,
        )

    @service_method(read_only=True, since="0.1.0")
    def charges_for_origin(self, *, actor: Any, origin_app: str, origin_key: str) -> tuple[ChargeInfo, ...]:
        """The charge another app created for one of its records (an appointment, for example).

        Autorização: leitura do caixa.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(Charge, user=actor, action="read").filter(
            origin_app=str(origin_app), origin_key=str(origin_key)
        )
        return tuple(charge_info(row) for row in rows[:10])

    @service_method(read_only=True, since="0.1.0")
    def patient_balance(self, *, actor: Any, patient_id: UUID) -> int:
        """What the patient still owes in the open and partially paid charges the actor reads (centavos).

        The charges of an origin registered with ``third_party`` are owed by someone else (a health
        plan operator) and stay out of it (#450).
        Autorização: leitura de cada caixa.
        Erros: InvalidInput para identificador inválido.
        Efeitos: nenhum.
        """
        from django.db.models import Sum

        from skeleton.access.policies import authorized_queryset

        from .extension import third_party_origins

        rows = authorized_queryset(Charge, user=actor, action="read").filter(
            patient_id=as_uuid(patient_id, field="patient_id"), status__in=("open", "partially_paid")
        )
        rows = rows.exclude(origin_app__in=third_party_origins())
        return int(rows.aggregate(total=Sum(uncollected_sql()))["total"] or 0)

    # ------------------------------------------------------------------ payments

    @service_method(read_only=False, since="0.1.0")
    def register_payment(
        self,
        *,
        actor: Any,
        charge_id: UUID,
        method: str,
        amount: int,
        expected_revision: int,
        idempotency_key: str,
        installments: int = 1,
        authorization_code: str = "",
        issue_receipt: bool = True,
        tendered_amount: int | None = None,
    ) -> PaymentInfo:
        """Receive a payment of a charge in the open session of its desk and settle the title in the ledger.

        ``tendered_amount`` (#214) is the cash the patient handed over, when it is more than the
        amount: the payment, the settlement and the receipt are the amount, and ``PaymentInfo.change``
        the difference given back. Only cash has change.
        Autorização: alteração no caixa da conta.
        Erros: NotFound; Forbidden; InvalidInput para forma, valor acima do saldo, parcelas (mais de
        uma só no crédito), código de autorização inválido, ou valor entregue em forma que não é
        dinheiro ou menor que o valor; Conflict("not_open") para conta em
        rascunho, paga ou cancelada; Conflict("no_open_session"); Conflict("stale_revision") com a
        revisão da conta; Conflict("ledger_rejected").
        Efeitos: grava o pagamento, a baixa no livro, o total pago e a situação da conta; publica
        ``payment_registered`` e, ao quitar, ``charge_paid``; com ``issue_receipt``, emite o recibo
        na mesma transação. A mesma chave devolve o já registrado.
        """
        from skeleton.access.policies import require_parent_action

        from . import ledger_bridge

        key = common.key(idempotency_key)
        if method not in Payment.Method.values:
            raise InvalidInput({"method": [gettext("Forma de pagamento desconhecida.")]})
        value = _amount(amount, positive=True)
        if type(installments) is not int or not 1 <= installments <= 24:
            raise InvalidInput({"installments": [gettext("Use de 1 a 24 parcelas.")]})
        if installments > 1 and method != Payment.Method.CREDIT_CARD:
            raise InvalidInput({"installments": [gettext("Só o cartão de crédito é parcelado.")]})
        if not isinstance(authorization_code, str) or len(authorization_code) > 40:
            raise InvalidInput({"authorization_code": [gettext("Use até 40 caracteres.")]})
        if tendered_amount is not None:
            tendered = _amount(tendered_amount, "tendered_amount", positive=True)
            if method != Payment.Method.CASH:
                raise InvalidInput({"tendered_amount": [gettext("Só o pagamento em dinheiro tem troco.")]})
            if tendered < value:
                raise InvalidInput({"tendered_amount": [gettext("O valor entregue é menor que o valor recebido.")]})
        sysid = common.deterministic_id("payment", actor, key)
        existing = Payment.objects.filter(pk=sysid).first()
        if existing is not None:
            return payment_info(existing)
        charge = _charge(actor, charge_id, write=True, lock=True)
        common.check_revision(charge, expected_revision)
        if charge.status not in (Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID):
            raise Conflict("not_open", gettext("Só uma conta em aberto recebe pagamento."))
        if value > _uncollected(charge):
            raise InvalidInput({"amount": [gettext("O valor passa o saldo da conta.")]})
        session = CashSession.objects.filter(desk_id=charge.desk_id, status="open").select_for_update().first()
        if session is None:
            raise Conflict("no_open_session", gettext("Abra o caixa antes de receber."))
        require_parent_action(Payment, charge, user=actor, action="create")
        payment = Payment(
            sysid=sysid,
            organization_id=charge.organization_id,
            charge=charge,
            session=session,
            method=method,
            amount=value,
            received_at=timezone.now(),
            installments=installments,
            authorization_code=authorization_code.strip(),
            received_by_id=actor.pk,
            tendered_amount=tendered_amount,
        )
        payment.save()
        with _ledger_errors():
            payment.ledger_settlement = ledger_bridge.settle(
                actor,
                title_id=charge.ledger_title,
                desk=charge.desk,
                method=method,
                amount=value,
                on=_today(actor),
                idempotency_key=f"med_finance:payment:{payment.pk}",
            )
        payment.save(update_fields={"ledger_settlement"})
        charge.paid_total += value
        charge.status = _settled_status(charge)
        charge.save(update_fields={"paid_total", "status"})
        _publish_payment(actor, "registered", payment)
        if _uncollected(charge) == 0:
            _publish_charge(actor, "paid", charge)
        if issue_receipt:
            _issue_receipt(actor, payment, key=f"payment-{payment.pk}")
        return payment_info(payment)

    @service_method(read_only=False, since="0.1.0")
    def reverse_payment(
        self, *, actor: Any, payment_id: UUID, reason: str, expected_revision: int, void_receipt: bool = False
    ) -> PaymentInfo:
        """Reverse a payment: the settlement is reversed in the ledger and the charge is open again.

        With ``void_receipt`` (#214), the live receipt of the payment is voided with the same reason in
        the same transaction, so the charge never stays paid with a voided receipt; both records stay.
        Autorização: alteração no caixa da conta.
        Erros: NotFound; Forbidden; InvalidInput sem motivo; Conflict("reversed"),
        Conflict("receipt_not_voided") com recibo vivo e sem ``void_receipt``, Conflict("stale_revision")
        com a revisão do pagamento, Conflict("ledger_rejected"). Recusado, nada muda.
        Efeitos: grava o estorno (e, com ``void_receipt``, a anulação do recibo, publicando
        ``receipt_voided``), estorna a baixa, recalcula a conta e publica ``payment_reversed``.
        Um estorno de sessão já fechada não muda o esperado gravado no fechamento.
        """
        from . import ledger_bridge

        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise InvalidInput({"reason": [gettext("Informe o motivo (até 200 caracteres).")]})
        if type(void_receipt) is not bool:
            raise InvalidInput({"void_receipt": [gettext("Informe verdadeiro ou falso.")]})
        payment = common.row(actor, Payment, payment_id, field="payment_id", write=True, lock=True)
        common.check_revision(payment, expected_revision)
        if payment.status != Payment.Status.REGISTERED:
            raise Conflict("reversed", gettext("O pagamento já foi estornado."))
        if _has_live_receipt(payment):
            if not void_receipt:
                raise Conflict("receipt_not_voided", gettext("Anule o recibo antes de estornar o pagamento."))
            _void(actor, Receipt.objects.select_for_update().get(payment=payment), reason.strip())
        charge = Charge.objects.select_for_update().get(pk=payment.charge_id)
        with _ledger_errors():
            ledger_bridge.reverse_settlement(
                actor,
                title_id=charge.ledger_title,
                settlement_id=payment.ledger_settlement,
                on=_today(actor),
                reason=reason.strip(),
            )
        common.apply_changes(
            payment,
            {"status": Payment.Status.REVERSED, "reversed_at": timezone.now(), "reverse_reason": reason.strip()},
        )
        charge.paid_total -= payment.amount
        charge.status = _settled_status(charge)
        charge.save(update_fields={"paid_total", "status"})
        _publish_payment(actor, "reversed", payment)
        return payment_info(payment)

    @service_method(read_only=False, since="0.22.0", allow_system=True)
    def register_online_payment(
        self,
        *,
        actor: Any,
        origin: str,
        charge_id: UUID,
        method: str,
        amount: int,
        paid_at: datetime,
        idempotency_key: str,
        installments: int = 1,
        authorization_code: str = "",
        fee: int = 0,
    ) -> PaymentInfo:
        """Register a payment an app received online for a charge (#413): no person and no cash session.

        For the job of an app that confirmed the payment with its provider (a Pix, a card on the
        provider's page or terminal). The money is the clinic's balance at the provider: the title is
        settled from the desk's online account (``DeskInfo.online``, ``enable_online_payments``) on
        the clinic's day of ``paid_at``, and the provider's ``fee`` is posted as an expense taken from
        that account. ``origin`` is the label of the calling app, kept on the payment: only it
        reverses the payment (``reverse_online_payment``). No receipt: a person issues it later. The
        cash session reports and its closing leave it out; the daily summary and the receipts report
        count it under its method.
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator; NotFound para conta inexistente ou de outra organização;
        InvalidInput para origem, forma (Pix, crédito ou débito), valor acima do saldo, parcelas, código
        de autorização, tarifa igual ou acima do valor, ou data sem fuso; Conflict("not_open");
        Conflict("online_not_enabled") sem a conta online no caixa; Conflict("ledger_rejected").
        Efeitos: grava o pagamento, a baixa e a tarifa no livro, o total pago e a situação da conta;
        publica ``payment_registered`` e, ao quitar, ``charge_paid``. A mesma chave da mesma origem
        devolve o já registrado.
        """
        from . import ledger_bridge

        _system_only(actor)
        source = _origin(origin)
        key = common.key(idempotency_key)
        if method not in ONLINE_METHODS:
            raise InvalidInput({"method": [gettext("Use Pix, cartão de crédito ou cartão de débito.")]})
        value = _amount(amount, positive=True)
        if type(installments) is not int or not 1 <= installments <= 24:
            raise InvalidInput({"installments": [gettext("Use de 1 a 24 parcelas.")]})
        if installments > 1 and method != Payment.Method.CREDIT_CARD:
            raise InvalidInput({"installments": [gettext("Só o cartão de crédito é parcelado.")]})
        if not isinstance(authorization_code, str) or len(authorization_code) > 40:
            raise InvalidInput({"authorization_code": [gettext("Use até 40 caracteres.")]})
        charged_fee = _amount(fee, "fee")
        if charged_fee and charged_fee >= value:
            raise InvalidInput({"fee": [gettext("A tarifa precisa ser menor que o valor.")]})
        if not isinstance(paid_at, datetime) or timezone.is_naive(paid_at):
            raise InvalidInput({"paid_at": [gettext("Use uma data e hora com fuso.")]})
        sysid = _online_id(source, key)
        existing = Payment.objects.filter(pk=sysid).first()
        if existing is not None:
            return payment_info(existing)
        charge = (
            Charge.objects.select_for_update(of=("self",))
            .select_related("desk")
            .filter(pk=as_uuid(charge_id, field="charge_id"))
            .first()
        )
        if charge is None:
            raise NotFound()
        if charge.status not in (Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID):
            raise Conflict("not_open", gettext("Só uma conta em aberto recebe pagamento."))
        if value > _uncollected(charge):
            raise InvalidInput({"amount": [gettext("O valor passa o saldo da conta.")]})
        if not (charge.desk.payment_accounts or {}).get("online"):
            raise Conflict("online_not_enabled", gettext("O caixa não recebe pagamento online."))
        payment = Payment(
            sysid=sysid,
            organization_id=charge.organization_id,
            charge=charge,
            method=method,
            amount=value,
            received_at=paid_at,
            installments=installments,
            authorization_code=authorization_code.strip(),
            origin=source,
            fee=charged_fee,
        )
        payment.save()
        day = _local_day(paid_at)
        with _ledger_errors():
            payment.ledger_settlement = ledger_bridge.settle(
                None,
                title_id=charge.ledger_title,
                desk=charge.desk,
                method=method,
                amount=value,
                on=day,
                idempotency_key=f"med_finance:payment:{payment.pk}",
                account_key="online",
            )
            if charged_fee:
                payment.ledger_fee_entry = ledger_bridge.post_fee(None, payment=payment, desk=charge.desk, on=day)
        payment.save(update_fields={"ledger_settlement", "ledger_fee_entry"})
        charge.paid_total += value
        charge.status = _settled_status(charge)
        charge.save(update_fields={"paid_total", "status"})
        _publish_payment(None, "registered", payment)
        if _uncollected(charge) == 0:
            _publish_charge(None, "paid", charge)
        return payment_info(payment)

    @service_method(read_only=False, since="0.23.0", allow_system=True)
    def create_charge_by_origin(
        self,
        *,
        actor: Any,
        origin_app: str,
        origin_key: str,
        patient_id: UUID,
        items: tuple[ChargeItemInput, ...],
        appointment_id: UUID | None = None,
        due_date: date | None = None,
        note: str = "",
        payer_name: str = "",
        payer_document: str = "",
    ) -> ChargeInfo:
        """Create, for the job or consumer of an app, a confirmed charge at the default desk (#417).

        ``origin_app`` is a registered charge origin (``register_charge_origin``) and ``origin_key``
        the app's key for it: the same origin returns the same charge, so a consumer that runs
        twice creates one. With ``appointment_id`` the charge is the appointment's (one live charge
        per appointment, #213), for a private appointment of the same patient. The items are priced
        by the desk's price list, as at the desk. ``payer_name`` and ``payer_document`` (#450) say
        who pays when it is not the patient, as in ``create_charge``.
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator; NotFound para paciente, consulta ou caixa padrão inexistente;
        InvalidInput para origem não registrada, chave, itens, valores, pagador, consulta de outro
        paciente, cancelada, com falta ou de convênio; Conflict("appointment_charged") para consulta com
        outra conta viva; Conflict("ledger_rejected").
        Efeitos: grava a conta e os itens, cria o título no livro e publica ``charge_confirmed``.
        """
        from applications.med_patients.service_api import PatientService
        from skeleton.service_api.sequences import SequenceService

        from .extension import charge_origin
        from .registration import CHARGE_SEQUENCE

        _system_only(actor)
        if charge_origin(origin_app) is None:
            raise InvalidInput({"origin_app": [gettext("Origem de conta não registrada.")]})
        if not isinstance(origin_key, str) or not 1 <= len(origin_key) <= 80:
            raise InvalidInput({"origin_key": [gettext("Informe a chave da origem (até 80 caracteres).")]})
        existing = Charge.objects.filter(origin_app=origin_app, origin_key=origin_key).first()
        if existing is not None:
            return charge_info(existing)
        payer, document = _clean_payer(payer_name, payer_document)
        if not isinstance(note, str) or len(note) > 300:
            raise InvalidInput({"note": [gettext("Use até 300 caracteres.")]})
        if due_date is not None and not isinstance(due_date, date):
            raise InvalidInput({"due_date": [gettext("Informe uma data.")]})
        patient = PatientService().summary(actor=None, patient_id=as_uuid(patient_id, field="patient_id"))
        desk = CashDesk.objects.select_for_update().filter(is_default=True).first()
        if desk is None:
            raise NotFound()
        appointment = None
        if appointment_id is not None:
            from applications.med_scheduling.service_api import SchedulingService

            appointment = SchedulingService().appointment_notice(
                actor=None, appointment_id=as_uuid(appointment_id, field="appointment_id")
            )
            if appointment.patient_id != patient.sysid:
                raise InvalidInput({"appointment_id": [gettext("A consulta é de outro paciente.")]})
            if appointment.status in ("cancelled", "no_show"):
                raise InvalidInput({"appointment_id": [gettext("A consulta foi cancelada ou o paciente faltou.")]})
            if appointment.payment_kind != "private":
                raise InvalidInput({"appointment_id": [gettext("Consulta de convênio ou cortesia não gera conta.")]})
            taken = _active_charge(appointment.appointment_id)
            if taken is not None:
                raise Conflict(
                    "appointment_charged",
                    gettext("A consulta %(appointment)s já tem a conta %(charge)s.")
                    % {"appointment": appointment.code, "charge": taken.code},
                )
        number = SequenceService().next_number(actor=None, key=CHARGE_SEQUENCE)
        charge = Charge(
            organization_id=desk.organization_id,
            desk=desk,
            code=number.formatted,
            patient_id=patient.sysid,
            due_date=due_date or _today(None),
            origin_app=origin_app,
            origin_key=origin_key,
            appointment_id=appointment.appointment_id if appointment else None,
            payer_name=payer,
            payer_document=document,
            note=note.strip(),
        )
        charge.save()
        for row in _item_rows(None, charge, desk, items, keyed=True):
            row.save()
        _recalculate(charge)
        _confirm(None, charge)
        return charge_info(charge)

    @service_method(read_only=False, since="0.22.0", allow_system=True)
    def reverse_online_payment(self, *, actor: Any, origin: str, payment_id: UUID, reason: str) -> PaymentInfo:
        """Reverse an online payment its app registered (#413): the provider gave the money back.

        A refund, a Pix returned by the Central Bank's MED or a card chargeback. The settlement and
        the fee are reversed in the ledger on the clinic's day, the live receipt is voided with the
        reason (with no person) and the charge is open again. Reversing it again returns it as it is:
        a provider repeats its notices.
        Autorização: só em ``system_context`` (``actor=None``), pela app que registrou o pagamento.
        Erros: Forbidden com um ator; NotFound para pagamento inexistente, de outra organização, de
        outra app ou do caixa; InvalidInput sem motivo ou com origem inválida;
        Conflict("ledger_rejected").
        Efeitos: grava o estorno e a anulação do recibo (publicando ``receipt_voided``), estorna a
        baixa e a tarifa, recalcula a conta e publica ``payment_reversed``.
        """
        from . import ledger_bridge

        _system_only(actor)
        source = _origin(origin)
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise InvalidInput({"reason": [gettext("Informe o motivo (até 200 caracteres).")]})
        payment = (
            Payment.objects.select_for_update()
            .filter(pk=as_uuid(payment_id, field="payment_id"), origin=source)
            .first()
        )
        if payment is None:
            raise NotFound()
        if payment.status != Payment.Status.REGISTERED:
            return payment_info(payment)
        text = reason.strip()
        if _has_live_receipt(payment):
            _void(None, Receipt.objects.select_for_update().get(payment=payment), text)
        charge = Charge.objects.select_for_update().get(pk=payment.charge_id)
        today = _today(None)
        with _ledger_errors():
            ledger_bridge.reverse_settlement(
                None, title_id=charge.ledger_title, settlement_id=payment.ledger_settlement, on=today, reason=text
            )
            if payment.ledger_fee_entry:
                ledger_bridge.reverse_entry(None, entry_id=payment.ledger_fee_entry, on=today, reason=text)
        common.apply_changes(
            payment, {"status": Payment.Status.REVERSED, "reversed_at": timezone.now(), "reverse_reason": text}
        )
        charge.paid_total -= payment.amount
        charge.status = _settled_status(charge)
        charge.save(update_fields={"paid_total", "status"})
        _publish_payment(None, "reversed", payment)
        return payment_info(payment)

    @service_method(read_only=False, since="0.22.0")
    def enable_online_payments(self, *, actor: Any, desk_id: UUID) -> DeskInfo:
        """Give a desk its online account (#413), for the desks set up before it; idempotent.

        The desks set up from 0.22.0 already have it. Adds to the book, when missing, the account
        "Contas de pagamento online" and the keys of the online account and of the fees ("Tarifas"),
        and keeps the online account on the desk. The app of online payments calls it in its own
        setup step.
        Autorização: alteração do caixa e gestão do livro.
        Erros: NotFound; Forbidden; Conflict("ledger_rejected").
        Efeitos: cria a conta e as chaves que faltam no livro e grava a conta online no caixa.
        """
        return self._enable_account(actor, desk_id, "online")

    @service_method(read_only=True, since="0.2.0")
    def fiscal_data(self, *, actor: Any, payment_id: UUID) -> PaymentFiscalData:
        """What a fiscal document of the payment needs: issuer, professional, payer, beneficiary and items.

        For the apps that issue fiscal documents from ``med_finance.payment_registered``, whose
        payload has only identifiers. The issuer follows the desk's ``fiscal_issuer``.
        The professional comes from the appointment as the actor reads it: who reads the desk but not
        the schedule gets it empty (as on the receipt).
        Autorização: leitura do caixa (e a leitura do cadastro do paciente, do consultório e da consulta).
        Erros: NotFound para pagamento inexistente, de outra organização ou ilegível, ou paciente ilegível.
        Efeitos: nenhum; nada sai em evento.
        """
        from applications.med_patients.service_api import PatientService

        payment = common.row(actor, Payment, payment_id, field="payment_id", write=False)
        charge = payment.charge
        desk = charge.desk
        patient = PatientService().get(actor=actor, patient_id=charge.patient_id)
        practice, professional = _parties(actor, charge)
        if desk.fiscal_issuer == CashDesk.FiscalIssuer.PROFESSIONAL and professional and professional.tax_id:
            issuer = ("professional", professional.display_name, professional.tax_id)
        elif practice is not None:
            issuer = ("practice", practice.legal_name or practice.name, practice.tax_id)
        else:
            issuer = ("practice", "", "")
        if charge.payer_name:
            payer_name, payer_document = charge.payer_name, charge.payer_document
        else:
            payer_name, payer_document = patient.full_name, patient.cpf
        receipt = Receipt.objects.filter(payment=payment).first()
        live = receipt is not None and not ReceiptVoid.objects.filter(receipt=receipt).exists()
        return PaymentFiscalData(
            payment.pk,
            charge.pk,
            charge.code,
            desk.pk,
            charge.appointment_id,
            payment.status,
            payment.amount,
            as_utc(payment.received_at),
            payment.method,
            payment.installments,
            *issuer,
            professional.display_name if professional else "",
            professional.council_label if professional else "",
            professional.tax_id if professional else "",
            payer_name,
            payer_document,
            patient.full_name,
            patient.cpf,
            _description(charge) or gettext("Atendimento"),
            receipt.number if live else "",
        )

    @service_method(read_only=True, since="0.1.0")
    def payments(self, *, actor: Any, charge_id: UUID) -> tuple[PaymentInfo, ...]:
        """The payments of a charge, oldest first.

        Autorização: leitura do caixa.
        Erros: NotFound para conta ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        charge = _charge(actor, charge_id)
        rows = authorized_queryset(Payment, user=actor, action="read").filter(charge=charge)
        return tuple(payment_info(row) for row in rows.order_by("received_at", "sysid"))

    # ------------------------------------------------------------------ write-offs

    @service_method(read_only=False, since="0.31.0")
    def write_off_charge(
        self,
        *,
        actor: Any,
        charge_id: UUID,
        reason: str,
        expected_revision: int,
        idempotency_key: str,
        amount: int | None = None,
    ) -> WriteOffInfo:
        """Write off the balance of a charge that will not be received, or ``amount`` of it, with the reason (#468).

        Nothing was received: there is no payment, cash session or receipt, and the reports of what was
        received never count it. The title is settled in the ledger against a deduction of the revenue
        ("Valores não recebidos"). With no balance left the charge is ``written_off``; with some, it
        stays open with the rest. ``reverse_write_off`` gives the balance back.
        Autorização: alteração no caixa da conta.
        Erros: NotFound; Forbidden; InvalidInput sem motivo ou para valor acima do saldo;
        Conflict("not_open") para conta em rascunho, encerrada ou cancelada;
        Conflict("write_offs_not_enabled") sem a conta de baixas no caixa (``enable_write_offs``);
        Conflict("stale_revision") com a revisão da conta; Conflict("ledger_rejected").
        Efeitos: grava a baixa, com quem e quando, a baixa no livro, o total baixado e a situação da
        conta; publica ``charge_written_off``. A mesma chave devolve a já registrada.
        """
        from skeleton.access.policies import require_parent_action

        from . import ledger_bridge

        key = common.key(idempotency_key)
        text = _write_off_reason(reason)
        value = None if amount is None else _amount(amount, positive=True)
        sysid = common.deterministic_id("write-off", actor, key)
        existing = ChargeWriteOff.objects.filter(pk=sysid).first()
        if existing is not None:
            return write_off_info(existing)
        charge = _charge(actor, charge_id, write=True, lock=True)
        common.check_revision(charge, expected_revision)
        if charge.status not in (Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID):
            raise Conflict("not_open", gettext("Só uma conta em aberto tem saldo a baixar."))
        balance = _uncollected(charge)
        if value is None:
            value = balance
        if value > balance:
            raise InvalidInput({"amount": [gettext("O valor passa o saldo da conta.")]})
        if not (charge.desk.payment_accounts or {}).get("write_offs"):
            raise Conflict("write_offs_not_enabled", gettext("O caixa ainda não tem a conta de baixas no livro."))
        require_parent_action(ChargeWriteOff, charge, user=actor, action="create")
        row = ChargeWriteOff(
            sysid=sysid,
            organization_id=charge.organization_id,
            charge=charge,
            amount=value,
            reason=text,
            written_off_at=timezone.now(),
            written_off_by_id=actor.pk,
        )
        row.save()
        with _ledger_errors():
            row.ledger_settlement = ledger_bridge.write_off(
                actor,
                title_id=charge.ledger_title,
                desk=charge.desk,
                amount=value,
                on=_today(actor),
                idempotency_key=f"med_finance:write_off:{row.pk}",
            )
        row.save(update_fields={"ledger_settlement"})
        charge.written_off_total += value
        charge.status = _settled_status(charge)
        charge.save(update_fields={"written_off_total", "status"})
        _publish_charge(actor, "written_off", charge)
        return write_off_info(row)

    @service_method(read_only=False, since="0.31.0")
    def reverse_write_off(self, *, actor: Any, write_off_id: UUID, reason: str, expected_revision: int) -> WriteOffInfo:
        """Reverse a write-off (#468): the charge has the balance again; the write-off stays, marked.

        Autorização: alteração no caixa da conta.
        Erros: NotFound; Forbidden; InvalidInput sem motivo; Conflict("reversed");
        Conflict("stale_revision") com a revisão da baixa; Conflict("ledger_rejected").
        Efeitos: grava o estorno, com quem e quando, estorna a baixa no livro, recalcula a conta e
        publica ``charge_write_off_reversed``.
        """
        from . import ledger_bridge

        text = _write_off_reason(reason)
        row = common.row(actor, ChargeWriteOff, write_off_id, field="write_off_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if row.status != ChargeWriteOff.Status.REGISTERED:
            raise Conflict("reversed", gettext("A baixa já foi estornada."))
        charge = Charge.objects.select_for_update().get(pk=row.charge_id)
        with _ledger_errors():
            ledger_bridge.reverse_settlement(
                actor,
                title_id=charge.ledger_title,
                settlement_id=row.ledger_settlement,
                on=_today(actor),
                reason=text,
            )
        common.apply_changes(
            row,
            {
                "status": ChargeWriteOff.Status.REVERSED,
                "reversed_at": timezone.now(),
                "reversed_by_id": actor.pk,
                "reverse_reason": text,
            },
        )
        charge.written_off_total -= row.amount
        charge.status = _settled_status(charge)
        charge.save(update_fields={"written_off_total", "status"})
        _publish_charge(actor, "write_off_reversed", charge)
        return write_off_info(row)

    @service_method(read_only=True, since="0.31.0")
    def write_offs(self, *, actor: Any, charge_id: UUID) -> tuple[WriteOffInfo, ...]:
        """The write-offs of a charge, reversed ones included, oldest first (#468).

        Autorização: leitura do caixa.
        Erros: NotFound para conta ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        charge = _charge(actor, charge_id)
        rows = authorized_queryset(ChargeWriteOff, user=actor, action="read").filter(charge=charge)
        return tuple(write_off_info(row) for row in rows.order_by("written_off_at", "sysid"))

    @service_method(read_only=False, since="0.31.0")
    def enable_write_offs(self, *, actor: Any, desk_id: UUID) -> DeskInfo:
        """Give a desk the book account of the write-offs (#468), for the desks set up before it; idempotent.

        The desks set up from 0.31.0 already have it. Adds to the book, when missing, the account
        "Valores não recebidos (baixas)" and its key, and keeps the account on the desk.
        Autorização: alteração do caixa e gestão do livro.
        Erros: NotFound; Forbidden; Conflict("ledger_rejected").
        Efeitos: cria a conta e a chave que faltam no livro e grava a conta de baixas no caixa.
        """
        return self._enable_account(actor, desk_id, "write_offs")

    def _enable_account(self, actor: Any, desk_id: UUID, name: str) -> DeskInfo:
        """Set the book up again (idempotent) and keep on the desk its account ``name``, when missing."""
        from . import ledger_bridge

        desk = _container(actor, CashDesk, desk_id, field="desk_id", write=True)
        if (desk.payment_accounts or {}).get(name):
            return desk_info(desk, writable=True)
        with _ledger_errors():
            _book, accounts = ledger_bridge.setup_book(actor)
        common.apply_changes(desk, {"payment_accounts": {**(desk.payment_accounts or {}), name: accounts[name]}})
        return desk_info(desk, writable=True)

    # ------------------------------------------------------------------ receipts

    @service_method(read_only=False, since="0.1.0")
    def issue_receipt(self, *, actor: Any, payment_id: UUID, idempotency_key: str) -> ReceiptInfo:
        """Issue the receipt of a payment (one per payment), numbered per year without gaps and sealed.

        Fotografa pagador, paciente, emitente (o consultório) e o profissional da consulta. O recibo
        não substitui documento fiscal.
        Autorização: alteração no caixa da conta.
        Erros: NotFound; Forbidden; Conflict("reversed") para pagamento estornado.
        Efeitos: grava o recibo, pede o número depois de validar tudo, sela e publica
        ``receipt_issued`` (sem nome nem documento). Repetir devolve o mesmo recibo.
        """
        key = common.key(idempotency_key)
        payment = common.row(actor, Payment, payment_id, field="payment_id", write=True, lock=True)
        return _receipt_with_void(_issue_receipt(actor, payment, key=key))

    @service_method(read_only=True, since="0.1.0")
    def receipt(self, *, actor: Any, receipt_id: UUID) -> ReceiptInfo:
        """One receipt, marked when voided.

        Autorização: leitura do caixa.
        Erros: NotFound para recibo inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        return _receipt_with_void(common.row(actor, Receipt, receipt_id, field="receipt_id", write=False))

    @service_method(read_only=True, since="0.24.0", allow_system=True)
    def receipt_notice(self, *, actor: Any, receipt_id: UUID) -> ReceiptNotice:
        """For the consumer of ``receipt_issued`` of an app (#428): whose the receipt is, to tell the patient.

        The portal's notice of a new receipt, say. Never the amount, the payer or a name.
        Autorização: só em ``system_context`` (``actor=None``), com o recibo na organização do contexto.
        Erros: Forbidden com um ator; NotFound para recibo inexistente ou de outra organização.
        Efeitos: nenhum.
        """
        _system_only(actor)
        row = Receipt.objects.select_related("charge").filter(pk=as_uuid(receipt_id, field="receipt_id")).first()
        if row is None:
            raise NotFound()
        voided = ReceiptVoid.objects.filter(receipt=row).exists()
        return ReceiptNotice(row.pk, row.charge.patient_id, row.number, as_utc(row.issued_at), voided)

    @service_method(read_only=True, since="0.23.0", allow_external=True)
    def portal_receipts(self, *, actor: Any) -> tuple[ReceiptInfo, ...]:
        """The receipts of the patients the person acts for, newest first, at most 50 (#418).

        The patients are the ones the portal app links to the person (``register_portal_patients``);
        a voided receipt comes marked, as at the desk. For the second copy the patient asks for.
        Autorização: só no portal, pelo vínculo do paciente; nenhuma concessão no caixa.
        Erros: Forbidden fora do portal; NotFound sem acesso externo ativo.
        Efeitos: nenhum.
        """
        patients = _portal_patient_ids(actor)
        if not patients:
            return ()
        rows = Receipt.objects.filter(charge__patient_id__in=patients).order_by("-issued_at", "-sysid")[:50]
        voids = {void.receipt_id: void for void in ReceiptVoid.objects.filter(receipt__in=[row.pk for row in rows])}
        charges = dict(Charge.objects.filter(pk__in=[row.charge_id for row in rows]).values_list("pk", "patient_id"))
        return tuple(receipt_info(row, voids.get(row.pk), patient_id=charges.get(row.charge_id)) for row in rows)

    @service_method(read_only=True, since="0.23.0", allow_external=True)
    def portal_receipt(self, *, actor: Any, receipt_id: UUID) -> ReceiptInfo:
        """One receipt of a patient the person acts for (#418), marked when voided.

        A receipt of another patient answers like a missing one.
        Autorização: só no portal, pelo vínculo do paciente.
        Erros: Forbidden fora do portal; NotFound para recibo inexistente ou de paciente não ligado.
        Efeitos: nenhum.
        """
        patients = _portal_patient_ids(actor)
        row = Receipt.objects.filter(
            pk=as_uuid(receipt_id, field="receipt_id"), charge__patient_id__in=patients
        ).first()
        if row is None:
            raise NotFound()
        return _receipt_with_void(row)

    @service_method(read_only=True, since="0.2.0")
    def charge_panels(self, *, actor: Any, charge_id: UUID) -> tuple[PanelInfo, ...]:
        """The panels other apps add to the charge page, in order; only active apps.

        The contributions to the slot ``med_finance.charge_panels`` (#177; the deprecated
        ``register_charge_panel`` contributes there too, #178), with the core's filter (apps
        effective, gate, ``visible``) and what ``context`` returns, run without the request.
        A panel with ``visible`` shows only when it answers true for the actor and the charge; a
        panel whose ``visible`` or ``context`` fails, or whose ``context`` has nothing to show, is
        left out (logged by code and error type).
        Autorização: leitura do caixa; cada painel lê o que mostra pelo serviço da app dele.
        Erros: NotFound para conta inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        charge = _charge(actor, charge_id)
        return _panels(actor, slots.CHARGE_PANELS, charge_id=charge.pk)

    @service_method(read_only=True, since="0.2.0")
    def receipt_panels(self, *, actor: Any, receipt_id: UUID) -> tuple[PanelInfo, ...]:
        """The panels other apps add to the receipt page, in order; only active apps.

        As ``charge_panels``, for the slot ``med_finance.receipt_panels``, with ``receipt_id`` given
        to ``visible`` and ``context``.
        Autorização: leitura do caixa; cada painel lê o que mostra pelo serviço da app dele.
        Erros: NotFound para recibo inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        receipt = common.row(actor, Receipt, receipt_id, field="receipt_id", write=False)
        return _panels(actor, slots.RECEIPT_PANELS, receipt_id=receipt.pk)

    @service_method(read_only=True, since="0.1.0")
    def receipts(
        self,
        *,
        actor: Any,
        charge_id: UUID | None = None,
        year: int | None = None,
        cursor: str | None = None,
        page_size: int = 50,
        number: str = "",
        patient_ids: tuple[UUID, ...] | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> Page[ReceiptInfo]:
        """Receipts of the desks the actor reads, newest first, by charge, year, number, patients or period (#215).

        ``number`` is the receipt's ("2026/000003"); ``patient_ids`` (up to 200) keeps the receipts of
        those patients' charges; ``start`` and ``end`` bound the local day of issue, both included.
        Autorização: leitura de cada caixa.
        Erros: InvalidInput para ano, número, pacientes, datas, cursor ou tamanho inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(Receipt, user=actor, action="read")
        if charge_id is not None:
            rows = rows.filter(charge_id=as_uuid(charge_id, field="charge_id"))
        if year is not None:
            if type(year) is not int or not 2000 <= year <= 2200:
                raise InvalidInput({"year": [gettext("Informe um ano.")]})
            rows = rows.filter(issued_at__year=year)
        if not isinstance(number, str) or len(number) > 20:
            raise InvalidInput({"number": [gettext("Use até 20 caracteres.")]})
        if number:
            rows = rows.filter(number=number.strip())
        if patient_ids is not None:
            rows = rows.filter(charge__patient_id__in=_patient_ids(patient_ids))
        for value, name, lookup in ((start, "start", "issued_at__date__gte"), (end, "end", "issued_at__date__lte")):
            if value is not None:
                if not isinstance(value, date) or isinstance(value, datetime):
                    raise InvalidInput({name: [gettext("Informe uma data.")]})
                rows = rows.filter(**{lookup: value})
        return paginate(
            rows.order_by("-issued_at", "-sysid"),
            convert=_receipt_with_void,
            cursor=cursor,
            page_size=page_size,
            key=("-issued_at", "-sysid"),
        )

    @service_method(read_only=False, since="0.1.0")
    def void_receipt(self, *, actor: Any, receipt_id: UUID, reason: str, idempotency_key: str) -> ReceiptInfo:
        """Void a receipt: it stays intact, marked as voided; the number is never reused.

        Autorização: alteração no caixa.
        Erros: NotFound; Forbidden; InvalidInput sem motivo.
        Efeitos: grava a anulação e publica ``receipt_voided``. Repetir devolve o mesmo recibo anulado.
        """
        common.key(idempotency_key)
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 300:
            raise InvalidInput({"reason": [gettext("Informe o motivo (até 300 caracteres).")]})
        receipt = common.row(actor, Receipt, receipt_id, field="receipt_id", write=True, lock=True)
        if ReceiptVoid.objects.filter(receipt=receipt).exists():
            return _receipt_with_void(receipt)
        _void(actor, receipt, reason.strip())
        return _receipt_with_void(receipt)

    @service_method(read_only=True, since="0.1.0")
    def verify_receipt(self, *, actor: Any, receipt_id: UUID) -> bool:
        """Whether the stored content of the receipt still matches its seal.

        Autorização: leitura do caixa.
        Erros: NotFound para recibo ilegível.
        Efeitos: nenhum.
        """
        from skeleton.records.sealing import verify_seal

        receipt = common.row(actor, Receipt, receipt_id, field="receipt_id", write=False)
        return verify_seal(receipt, extra=receipt_extra(receipt))

    # ------------------------------------------------------------------ agenda

    @service_method(read_only=False, since="0.1.0")
    def charge_for_appointment(
        self, *, actor: Any, appointment_id: UUID, confirm: bool = True, idempotency_key: str
    ) -> ChargeDetail:
        """The charge of a private appointment, created on first use from its billing code and the desk's price list.

        The appointment's live charge comes back, whatever desk or page created it (#213). The first
        one has the origin ``med_scheduling``; after it is cancelled, a new one is created linked to
        the appointment, without the origin.
        Autorização: leitura da consulta e do paciente; alteração no caixa padrão.
        Erros: NotFound; Forbidden; InvalidInput("not_private") para convênio ou cortesia,
        InvalidInput para consulta cancelada ou sem preço ativo para o código de cobrança.
        Efeitos: os de ``create_charge``.
        """
        from applications.med_scheduling.service_api import SchedulingService

        key = common.key(idempotency_key)
        appointment = (
            SchedulingService()
            .appointment(actor=actor, appointment_id=as_uuid(appointment_id, field="appointment_id"))
            .appointment
        )
        live = _active_charge(appointment.sysid)
        if live is not None:
            return _charge_detail(actor, _charge(actor, live.pk))
        if appointment.payment_kind != "private":
            raise InvalidInput({"appointment_id": [gettext("Consulta de convênio ou cortesia não gera conta.")]})
        if appointment.status in ("cancelled", "no_show"):
            raise InvalidInput({"appointment_id": [gettext("A consulta foi cancelada ou o paciente faltou.")]})
        origin_key = str(appointment.sysid)
        cancelled = Charge.objects.filter(appointment_id=appointment.sysid).order_by("-created_at", "-sysid").first()
        origin_free = not Charge.objects.filter(origin_app="med_scheduling", origin_key=origin_key).exists()
        return self.create_charge(
            actor=actor,
            patient_id=appointment.patient_id,
            items=(ChargeItemInput(code=appointment.billing_code),),
            appointment_id=appointment.sysid,
            origin_app="med_scheduling" if origin_free else "",
            origin_key=origin_key if origin_free else "",
            confirm=confirm,
            # After a cancelled charge the same page key would bring it back: the new one has its own.
            idempotency_key=key if cancelled is None else f"{key}:{cancelled.pk}",
        )

    @service_method(read_only=True, since="0.5.0")
    def appointment_billing(self, *, actor: Any, appointment_id: UUID) -> AppointmentBilling:
        """What "Receber" of the appointment would bill, before billing it (#213).

        The appointment and its professional as the actor reads them, the item of its billing code
        with the price in force today in the default price list, and the live charge it already has.
        Autorização: leitura da consulta (a agenda) e de um caixa.
        Erros: NotFound para consulta ilegível ou para quem não lê caixa nenhum.
        Efeitos: nenhum.
        """
        from applications.med_scheduling.service_api import SchedulingService
        from skeleton.access.policies import authorized_queryset

        if not authorized_queryset(CashDesk, user=actor, action="read").exists():
            raise NotFound()
        appointment = (
            SchedulingService()
            .appointment(actor=actor, appointment_id=as_uuid(appointment_id, field="appointment_id"))
            .appointment
        )
        price = _prices_by_code(actor).get(appointment.billing_code)
        live = _active_charge(appointment.sysid)
        return AppointmentBilling(
            _appointment_of(actor, appointment.sysid),
            appointment.patient_id,
            appointment.payment_kind,
            appointment.billing_code,
            price.description if price else "",
            price.amount if price else None,
            live.pk if live is not None else None,
            live.code if live is not None else "",
        )

    @service_method(read_only=True, since="0.5.0")
    def charge_appointment(self, *, actor: Any, charge_id: UUID) -> ChargeAppointmentInfo | None:
        """The appointment the charge came from, with its date and professional, or ``None`` (#213).

        Read through the scheduling service as the actor reads it: who reads the desk but not the
        schedule gets ``readable`` false and only the sysid.
        Autorização: leitura do caixa (e a da agenda para o que vem dela).
        Erros: NotFound para conta inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        charge = _charge(actor, charge_id)
        if charge.appointment_id is None:
            return None
        return _appointment_of(actor, charge.appointment_id)

    @service_method(read_only=True, since="0.5.0")
    def unbilled_appointments(
        self,
        *,
        actor: Any,
        patient_id: UUID | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 50,
    ) -> tuple[UnbilledAppointment, ...]:
        """The private appointments seen ("Realizada") with no live charge, newest first (#213).

        By patient and by period of the appointment (``start`` and ``end`` with time zone). Cancelled
        appointments, no-shows, health plan and courtesy appointments never show; an appointment
        whose charge was cancelled shows again. Read through the scheduling service: only the
        schedules the actor reads, of the current organization; the agenda off gives nothing.
        Autorização: leitura de um caixa e, de cada consulta, a da agenda dela.
        Erros: NotFound para quem não lê caixa nenhum; InvalidInput para datas sem fuso ou limite fora de 1 a 200.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if type(limit) is not int or not 1 <= limit <= 200:
            raise InvalidInput({"limit": [gettext("Use de 1 a 200.")]})
        if not authorized_queryset(CashDesk, user=actor, action="read").exists():
            raise NotFound()
        seen = [
            item
            for item in seen_appointments(actor, patient_id=patient_id, start=start, end=end)
            if item.payment_kind == "private"
        ]
        if not seen:
            return ()
        charged = set(
            Charge.objects.filter(appointment_id__in=[item.sysid for item in seen])
            .exclude(status=Charge.Status.CANCELLED)
            .values_list("appointment_id", flat=True)
        )
        rows = sorted(
            (item for item in seen if item.sysid not in charged), key=lambda item: item.starts_at, reverse=True
        )
        if not rows:
            return ()
        prices = _prices_by_code(actor)
        professionals = professional_names(actor)
        return tuple(
            UnbilledAppointment(
                item.sysid,
                item.code,
                item.patient_id,
                item.starts_at,
                professionals.get(item.professional_id, ""),
                item.billing_code,
                prices[item.billing_code].description if item.billing_code in prices else "",
                prices[item.billing_code].amount if item.billing_code in prices else None,
            )
            for item in rows[:limit]
        )

    # ------------------------------------------------------------------ reports

    @service_method(read_only=True, since="0.1.0")
    def daily_summary(self, *, actor: Any, date: date, desk_id: UUID | None = None) -> DailySummary:
        """One local day of the desks the actor reads: received by method, reversals, charges created and open.

        ``received`` is the net of the day; ``gross`` adds back the payments of the day reversed since
        (``reversed``), so gross − reversed = received (#216). The cancelled charges of the day are
        apart (``cancelled``, ``cancelled_total``), out of ``charges_created`` and ``charged``.
        Consultas agregadas no banco: o número de consultas não cresce com o de contas.
        Autorização: leitura de cada caixa.
        Erros: InvalidInput para data inválida; NotFound para caixa ilegível.
        Efeitos: nenhum.
        """
        from datetime import datetime as moment
        from datetime import time, timedelta

        from django.db.models import Count, Sum

        from skeleton.access.policies import authorized_queryset

        if not isinstance(date, type(timezone.localdate())):
            raise InvalidInput({"date": [gettext("Informe uma data.")]})
        zone = _zone(actor)  # The clinic's day (#217), in a page or in the REST API.
        start = moment.combine(date, time(0), tzinfo=zone)
        end = start + timedelta(days=1)
        payments = authorized_queryset(Payment, user=actor, action="read").filter(
            received_at__gte=start, received_at__lt=end
        )
        charges = authorized_queryset(Charge, user=actor, action="read")
        if desk_id is not None:
            desk = _container(actor, CashDesk, desk_id, field="desk_id")
            payments = payments.filter(charge__desk=desk)
            charges = charges.filter(desk=desk)
        received = (
            payments.filter(status="registered")
            .values("method")
            .annotate(total=Sum("amount"), count=Count("sysid"))
            .order_by("method")
        )
        reversed_total = payments.filter(status="reversed").aggregate(total=Sum("amount"))["total"] or 0
        created = charges.filter(created_at__gte=start, created_at__lt=end).exclude(status="draft")
        # The cancelled charges go apart (#216): "Contas emitidas" counts only the ones that stand.
        issued = created.exclude(status="cancelled")
        cancelled = created.filter(status="cancelled")
        open_rows = charges.filter(due_date=date, status__in=("open", "partially_paid"))
        by_method = tuple(MethodTotal(row["method"], row["total"] or 0, row["count"]) for row in received)
        net = sum(item.amount for item in by_method)
        return DailySummary(
            date,
            by_method,
            net,
            int(reversed_total),
            issued.count(),
            int(issued.aggregate(total=Sum("total"))["total"] or 0),
            open_rows.count(),
            net + int(reversed_total),
            cancelled.count(),
            int(cancelled.aggregate(total=Sum("total"))["total"] or 0),
            int(open_rows.aggregate(total=Sum(uncollected_sql()))["total"] or 0),
        )

    @service_method(read_only=True, since="0.5.0")
    def receipts_report(self, *, actor: Any, start: date, end: date, desk_id: UUID | None = None) -> ReceiptsReport:
        """The payments received in a period of local days, with gross, reversed and net and their breakdowns (#216).

        The days are the clinic's (the current time zone), both included, up to 366 days. A payment
        counts on the day it was received; one reversed since is in ``gross`` and ``reversed`` (as in
        the daily summary, so a month adds up to its days). The net is broken down by method, by
        professional and by kind of service: the professional comes from the appointment of the
        charge, read by the scheduling service as the actor reads it ("Sem atendimento" without one);
        the kind is the price list item of the charge's lines, a payment split by the lines' totals
        in whole centavos ("Item fora da tabela" for a line typed by hand). No patient data: the
        lines carry the charge's code.
        Autorização: leitura de cada caixa (e da agenda, para o profissional).
        Erros: NotFound para quem não lê caixa nenhum ou caixa ilegível; InvalidInput para data
        inválida, fim antes do início ou período acima de 366 dias.
        Efeitos: nenhum.
        """
        from django.db.models import Sum

        from skeleton.access.policies import authorized_queryset

        low, high = _report_period(actor, start, end)
        if not authorized_queryset(CashDesk, user=actor, action="read").exists():
            raise NotFound()
        payments = authorized_queryset(Payment, user=actor, action="read").filter(
            received_at__gte=low, received_at__lt=high
        )
        charges = authorized_queryset(Charge, user=actor, action="read")
        if desk_id is not None:
            desk = _container(actor, CashDesk, desk_id, field="desk_id")
            payments = payments.filter(charge__desk=desk)
            charges = charges.filter(desk=desk)
        rows = list(
            payments.order_by("received_at", "sysid").values_list(
                "sysid", "received_at", "charge_id", "method", "status", "amount"
            )
        )
        charge_ids = list(dict.fromkeys(row[2] for row in rows))
        heads = {
            pk: (code, appointment)
            for pk, code, appointment in charges.filter(pk__in=charge_ids).values_list(
                "sysid", "code", "appointment_id"
            )
        }
        kinds = _charge_kinds(actor, charge_ids)
        people = _appointment_professionals(actor, {item[1] for item in heads.values() if item[1] is not None})
        nobody = ("", gettext("Sem atendimento"))
        gross = reversed_total = 0
        methods: dict[str, list[int]] = {}
        professionals: dict[str, list[Any]] = {}
        kinds_total: dict[str, list[Any]] = {}
        lines = []
        for sysid, received_at, charge_id, method, status, amount in rows:
            code, appointment = heads.get(charge_id, ("", None))
            key, name = people.get(appointment, nobody) if appointment is not None else nobody
            parts = kinds.get(charge_id) or [("", gettext("Item fora da tabela"), 1)]
            if len(lines) < REPORT_MAX_LINES:
                labels = " + ".join(dict.fromkeys(label for _code, label, _total in parts))
                lines.append(
                    ReportLine(sysid, as_utc(received_at), charge_id, code, method, status, amount, name, labels)
                )
            gross += amount
            if status != Payment.Status.REGISTERED:
                reversed_total += amount
                continue
            by_method = methods.setdefault(method, [0, 0])
            by_method[0] += amount
            by_method[1] += 1
            entry = professionals.setdefault(key, [name, 0, 0])
            entry[1] += amount
            entry[2] += 1
            touched = set()
            for (item_code, label, _total), share in zip(
                parts, _allocate(amount, [total for _code, _label, total in parts]), strict=True
            ):
                entry = kinds_total.setdefault(item_code, [label, 0, 0])
                entry[1] += share
                if item_code not in touched:
                    entry[2] += 1
                    touched.add(item_code)
        period_charges = charges.filter(created_at__gte=low, created_at__lt=high).exclude(status="draft")
        issued = period_charges.exclude(status="cancelled")
        cancelled = period_charges.filter(status="cancelled")

        def totals(found: dict[str, list[Any]]) -> tuple[ReportTotal, ...]:
            ordered = sorted(found.items(), key=lambda item: (-item[1][1], str(item[1][0]), item[0]))
            return tuple(ReportTotal(key, str(label), amount, count) for key, (label, amount, count) in ordered)

        return ReceiptsReport(
            start,
            end,
            gross,
            reversed_total,
            gross - reversed_total,
            tuple(MethodTotal(method, *methods[method]) for method in Payment.Method.values if method in methods),
            totals(professionals),
            totals(kinds_total),
            issued.count(),
            int(issued.aggregate(total=Sum("total"))["total"] or 0),
            cancelled.count(),
            int(cancelled.aggregate(total=Sum("total"))["total"] or 0),
            tuple(lines),
            len(rows) > REPORT_MAX_LINES,
        )

    @service_method(read_only=True, since="0.1.0")
    def receivables(
        self, *, actor: Any, as_of: date | None = None, ranges: tuple[int, ...] = (30, 60, 90)
    ) -> ReceivablesReport:
        """Open balances of the charges by days overdue: to come, 1–30, 31–60, 61–90 and over 90.

        ``ranges`` (#465) are the last days of each bucket, up to 6 and growing: ``(7, 30)`` gives to
        come, 1–7, 8–30 and over 30, named ``"1-7"``, ``"8-30"`` and ``"30+"``. Each bucket says its due
        dates, so a page lists its charges with ``charges(outstanding=True, start, end)``.

        Calculado das contas desta app; o relatório de vencimentos do livro (``aging``) é o da contabilidade.
        Autorização: leitura de cada caixa.
        Erros: InvalidInput para data ou faixas inválidas.
        Efeitos: nenhum.
        """
        from datetime import timedelta

        from django.db.models import Case, CharField, Count, Sum, Value, When

        from skeleton.access.policies import authorized_queryset

        day = as_of or _today(actor)
        if not isinstance(day, type(timezone.localdate())):
            raise InvalidInput({"as_of": [gettext("Informe uma data.")]})
        if (
            not isinstance(ranges, tuple)
            or not 1 <= len(ranges) <= 6
            or not all(type(item) is int and 1 <= item <= 3650 for item in ranges)
            or list(ranges) != sorted(set(ranges))
        ):
            raise InvalidInput({"ranges": [gettext("Informe até 6 faixas de dias, em ordem crescente.")]})
        bounds: list[tuple[str, date | None, date | None]] = [("current", day, None)]
        first = 1
        for last in ranges:
            bounds.append((f"{first}-{last}", day - timedelta(days=last), day - timedelta(days=first)))
            first = last + 1
        bounds.append((f"{ranges[-1]}+", None, day - timedelta(days=first)))
        bucket = Case(
            *(When(due_date__gte=since, then=Value(name)) for name, since, _until in bounds[:-1]),
            default=Value(bounds[-1][0]),
            output_field=CharField(),
        )
        rows = (
            authorized_queryset(Charge, user=actor, action="read")
            .filter(status__in=("open", "partially_paid"))
            .annotate(bucket=bucket)
            .values("bucket")
            .annotate(total=Sum(uncollected_sql()), count=Count("sysid"))
        )
        found = {row["bucket"]: (int(row["total"] or 0), row["count"]) for row in rows}
        buckets = tuple(AgingRow(name, *found.get(name, (0, 0)), first, last) for name, first, last in bounds)
        return ReceivablesReport(day, buckets, sum(item.amount for item in buckets))
