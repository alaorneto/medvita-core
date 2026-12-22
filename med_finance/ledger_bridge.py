"""The only module of the finance app that calls the ledger (skeleton_ledger's LedgerService).

Titles, settlements and rule postings are authorized by the ledger through the source record
(the charge, the payment, the cash movement), so who works at a cash desk needs no access to the
book itself. Setting the book up (chart, keys, accounts) needs who manages the book.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

CHARGE_TABLE = "med_finance.charge"
MOVEMENT_TABLE = "med_finance.cashmovement"
BILL_TABLE = "med_finance.bill"
# Extra accounts the finance app adds to the services chart: (code, name, kind, parent code).
EXTRA_ACCOUNTS = (
    ("1.4", "Pix a compensar", "asset", "1"),
    ("1.5", "Cartões a receber", "asset", "1"),
    # Online payments (#413): the clinic's balance at the payment provider.
    ("1.6", "Contas de pagamento online", "asset", "1"),
    ("3.2", "Aportes e retiradas do titular", "equity", "3"),
    # Write-offs (#468): a deduction of the revenue, so the income statement ends in what was received.
    ("4.9", "Valores não recebidos (baixas)", "revenue", "4"),
    # Accounts payable (#230): the clinic's credit card and the expense categories of the bills.
    ("2.2", "Cartão de crédito da clínica", "liability", "2"),
    ("5.5", "Aluguel e condomínio", "expense", "5"),
    ("5.6", "Pessoal e encargos", "expense", "5"),
    ("5.7", "Materiais e insumos", "expense", "5"),
    ("5.8", "Água, luz, telefone e internet", "expense", "5"),
    ("5.9", "Serviços de terceiros", "expense", "5"),
    ("5.10", "Impostos e taxas", "expense", "5"),
    ("5.11", "Outras despesas", "expense", "5"),
)
# Account key of the finance app -> account code of the chart.
BINDINGS = {
    "med_finance.service_revenue": "4.1",
    "med_finance.cash": "1.1",
    "med_finance.pix": "1.4",
    "med_finance.cards": "1.5",
    "med_finance.bank": "1.2",
    "med_finance.online": "1.6",
    "med_finance.payment_fees": "5.4",
    "med_finance.owner_transfers": "3.2",
    "med_finance.write_offs": "4.9",
    "med_finance.company_card": "2.2",
    "med_finance.expense_rent": "5.5",
    "med_finance.expense_payroll": "5.6",
    "med_finance.expense_supplies": "5.7",
    "med_finance.expense_utilities": "5.8",
    "med_finance.expense_services": "5.9",
    "med_finance.expense_taxes": "5.10",
    "med_finance.expense_other": "5.11",
}
# The book accounts a desk keeps: where each method is received and where a balance is written off (#468).
DESK_ACCOUNTS = ("cash", "pix", "cards", "bank", "online", "write_offs")
# Payment method of a bill payment -> (book account: "wallet:<key>" or "desk:cash", ledger settlement method).
BILL_METHODS = {
    "pix": ("wallet:bank", "pix"),
    "boleto": ("wallet:bank", "boleto"),
    "bank_transfer": ("wallet:bank", "transfer"),
    "debit": ("wallet:bank", "transfer"),
    "company_card": ("wallet:company_card", "card"),
    "cash": ("desk:cash", "cash"),
    "other": ("wallet:bank", "other"),
}
# Payment method of a payment -> (payment account key on the desk, ledger settlement method).
METHODS = {
    "cash": ("cash", "cash"),
    "pix": ("pix", "pix"),
    "debit_card": ("cards", "card"),
    "credit_card": ("cards", "card"),
    "bank_transfer": ("bank", "transfer"),
    "other": ("bank", "other"),
}


def _ledger() -> Any:
    from skeleton.contrib.ledger.service_api import LedgerService

    return LedgerService()


def setup_book(actor: Any) -> tuple[UUID, dict[str, str]]:
    """The default book with the services chart, the finance accounts and keys; returns the book and the desk accounts."""
    ledger = _ledger()
    book = ledger.create_default_book(actor=actor)
    accounts = {item.code: item for item in ledger.accounts(actor=actor, book_id=book.sysid, page_size=100).items}
    if "4.1" not in accounts:
        ledger.apply_chart(actor=actor, book_id=book.sysid)
        accounts = {item.code: item for item in ledger.accounts(actor=actor, book_id=book.sysid, page_size=100).items}
    for code, name, kind, parent in EXTRA_ACCOUNTS:
        if code not in accounts:
            accounts[code] = ledger.create_account(
                actor=actor, code=code, name=name, kind=kind, book_id=book.sysid, parent_id=accounts[parent].sysid
            )
    bound = {item.code: item.account_id for item in ledger.account_keys(actor=actor, book_id=book.sysid)}
    for key, code in BINDINGS.items():
        if bound.get(key) is None:
            ledger.bind_key(actor=actor, key=key, account_id=accounts[code].sysid, book_id=book.sysid)
            bound[key] = accounts[code].sysid
    desk_accounts = {name: str(bound[f"med_finance.{name}"]) for name in DESK_ACCOUNTS}
    return book.sysid, desk_accounts


def setup_payables_book(actor: Any) -> tuple[UUID, dict[str, str]]:
    """The default book prepared as ``setup_book`` (idempotent), with the accounts the bills are paid from."""
    book_id, desk_accounts = setup_book(actor)
    bound = {item.code: item.account_id for item in _ledger().account_keys(actor=actor, book_id=book_id)}
    return book_id, {"bank": desk_accounts["bank"], "company_card": str(bound["med_finance.company_card"])}


def create_payable_title(actor: Any, *, bill: Any, description: str, idempotency_key: str) -> UUID:
    """The payable title of a bill: its source is the bill, the party only the supplier's ``sysid``."""
    title = _ledger().create_title(
        actor=actor,
        direction="payable",
        amount=bill.amount,
        due_date=bill.due_date,
        issue_date=bill.issue_date,
        description=description,
        category_key=bill.category,
        idempotency_key=idempotency_key,
        party_ref=str(bill.supplier_id),
        party_kind="med_finance.supplier",
        source_table=BILL_TABLE,
        source_id=bill.pk,
        book_id=bill.wallet.book_id,
    )
    return title.sysid


def settle_payable(
    actor: Any,
    *,
    bill: Any,
    method: str,
    amount: int,
    interest: int,
    discount: int,
    on: date,
    desk: Any | None,
    idempotency_key: str,
) -> UUID:
    """Settle the title of a bill from the book account of the method (cash: the desk of the session)."""
    from skeleton.service_api import Conflict

    source, ledger_method = BILL_METHODS[method]
    holder, name = source.split(":")
    if holder == "desk":
        if desk is None or desk.book_id != bill.wallet.book_id:
            raise Conflict("ledger_rejected", gettext("O caixa e as contas a pagar usam livros contábeis diferentes."))
        account = (desk.payment_accounts or {}).get(name)
    else:
        account = (bill.wallet.payment_accounts or {}).get(name)
    if not account:
        raise Conflict(
            "ledger_rejected", gettext("As contas a pagar não têm a conta desta forma de pagamento no livro.")
        )
    ledger = _ledger()
    title = ledger.title(actor=actor, title_id=bill.ledger_title)
    settlement = ledger.settle_title(
        actor=actor,
        title_id=bill.ledger_title,
        amount=amount,
        date=on,
        payment_account_id=UUID(account),
        method=ledger_method,
        expected_revision=title.revision,
        idempotency_key=idempotency_key,
        interest=interest,
        discount=discount,
    )
    return settlement.sysid


def create_title(actor: Any, *, charge: Any, desk: Any, description: str, idempotency_key: str) -> UUID:
    title = _ledger().create_title(
        actor=actor,
        direction="receivable",
        amount=charge.total,
        due_date=charge.due_date,
        description=description,
        category_key="med_finance.service_revenue",
        idempotency_key=idempotency_key,
        party_ref=str(charge.patient_id),
        party_kind="med_patients.patient",
        source_table=CHARGE_TABLE,
        source_id=charge.pk,
        book_id=desk.book_id,
    )
    return title.sysid


def cancel_title(actor: Any, *, title_id: UUID, reason: str) -> None:
    ledger = _ledger()
    title = ledger.title(actor=actor, title_id=title_id)
    ledger.cancel_title(actor=actor, title_id=title_id, expected_revision=title.revision, reason=reason)


def settle(
    actor: Any,
    *,
    title_id: UUID,
    desk: Any,
    method: str,
    amount: int,
    on: date,
    idempotency_key: str,
    account_key: str | None = None,
) -> UUID:
    """Settle the title from the desk's account of the method, or of ``account_key`` ("online", #413)."""
    from skeleton.service_api import Conflict

    key, ledger_method = METHODS[method]
    account = (desk.payment_accounts or {}).get(account_key or key)
    if not account:
        raise Conflict("ledger_rejected", gettext("O caixa não tem a conta desta forma de pagamento no livro."))
    ledger = _ledger()
    title = ledger.title(actor=actor, title_id=title_id)
    settlement = ledger.settle_title(
        actor=actor,
        title_id=title_id,
        amount=amount,
        date=on,
        payment_account_id=UUID(account),
        method=ledger_method,
        expected_revision=title.revision,
        idempotency_key=idempotency_key,
    )
    return settlement.sysid


def write_off(actor: Any, *, title_id: UUID, desk: Any, amount: int, on: date, idempotency_key: str) -> UUID:
    """Settle part of the title without money (#468): against the deduction account, never a cash account."""
    return settle(
        actor,
        title_id=title_id,
        desk=desk,
        method="other",
        amount=amount,
        on=on,
        idempotency_key=idempotency_key,
        account_key="write_offs",
    )


def reverse_settlement(actor: Any, *, title_id: UUID, settlement_id: UUID, on: date, reason: str) -> None:
    """Reverse a settlement; the ledger checks the revision of the title."""
    ledger = _ledger()
    title = ledger.title(actor=actor, title_id=title_id)
    ledger.reverse_settlement(
        actor=actor, settlement_id=settlement_id, date=on, expected_revision=title.revision, reason=reason
    )


def post_fee(actor: Any, *, payment: Any, desk: Any, on: date) -> UUID:
    """Post the provider's fee of an online payment (#413): the expense from the online account."""
    entry = _ledger().post(
        actor=actor,
        rule="med_finance.payment_fee",
        amounts={"amount": payment.fee},
        date=on,
        description=f"Tarifa do pagamento da conta {payment.charge.code}"[:200],
        source_id=payment.pk,
        idempotency_key=f"med_finance:payment_fee:{payment.pk}",
        book_id=desk.book_id,
    )
    return entry.sysid


def reverse_entry(actor: Any, *, entry_id: UUID, on: date, reason: str) -> None:
    """Reverse an entry of a rule (the fee of an online payment, #413)."""
    _ledger().reverse(actor=actor, entry_id=entry_id, date=on, reason=reason)


def post_movement(actor: Any, *, movement: Any, desk: Any, on: date, idempotency_key: str) -> UUID:
    """Post a supply or a withdrawal on ``on``, the day of the movement on the clinic's clock (#341)."""
    rule = "med_finance.cash_supply" if movement.kind == "supply" else "med_finance.cash_withdrawal"
    entry = _ledger().post(
        actor=actor,
        rule=rule,
        amounts={"amount": movement.amount},
        date=on,
        description=movement.reason[:200],
        source_id=movement.pk,
        idempotency_key=idempotency_key,
        book_id=desk.book_id,
    )
    return entry.sysid


def book(actor: Any, *, book_id: UUID) -> Any:
    """The book ``book_id`` if the actor reads it; NotFound otherwise (#246).

    ``LedgerService.books`` also checks ``update`` table permission to compute ``writable`` and raises
    ``Forbidden`` for a read-only reader of the book; in that case ``LedgerService.accounts`` checks
    read authorization on ``book_id`` through ``_readable_book``.
    """
    from types import SimpleNamespace

    from skeleton.service_api import Forbidden, NotFound

    ledger = _ledger()
    try:
        books = ledger.books(actor=actor)
    except Forbidden:
        try:
            ledger.accounts(actor=actor, book_id=book_id, page_size=1)
        except (Forbidden, NotFound):
            raise NotFound() from None
        return SimpleNamespace(
            sysid=book_id,
            name=gettext("Livro contábil"),
            currency="BRL",
            basis="cash",
            locked_until=None,
        )
    found = next((item for item in books if item.sysid == book_id), None)
    if found is None:
        raise NotFound()
    return found


def accounts(actor: Any, *, book_id: UUID) -> tuple[Any, ...]:
    """Every account of ``book_id`` by code (up to 1,000 accounts), authorized by the ledger (#246)."""
    ledger = _ledger()
    found: list[Any] = []
    cursor: str | None = None
    for _page in range(10):
        page = ledger.accounts(actor=actor, book_id=book_id, cursor=cursor, page_size=100)
        found.extend(page.items)
        if not page.next_cursor:
            break
        cursor = page.next_cursor
    return tuple(found)


def entries(
    actor: Any,
    *,
    book_id: UUID,
    start: date,
    end: date,
    cursor: str | None = None,
    page_size: int = 50,
) -> Any:
    """Sealed entries of ``book_id`` in ``[start, end]`` (#246)."""
    return _ledger().entries(actor=actor, start=start, end=end, book_id=book_id, cursor=cursor, page_size=page_size)


def entry(actor: Any, *, book_id: UUID, entry_id: UUID) -> Any:
    """One sealed entry of ``book_id`` with its lines; NotFound if from another book (#246)."""
    from skeleton.service_api import NotFound

    found = _ledger().entry(actor=actor, entry_id=entry_id)
    if found.book_id != book_id:
        raise NotFound()
    return found


def trial_balance(actor: Any, *, book_id: UUID, start: date, end: date) -> Any:
    """Trial balance of ``book_id`` in ``[start, end]`` (#246)."""
    return _ledger().trial_balance(actor=actor, start=start, end=end, book_id=book_id)


def income_statement(actor: Any, *, book_id: UUID, start: date, end: date) -> Any:
    """Income statement of ``book_id`` in ``[start, end]`` (#246)."""
    return _ledger().income_statement(actor=actor, start=start, end=end, book_id=book_id)


def cash_flow(actor: Any, *, book_id: UUID, start: date, end: date) -> Any:
    """Cash flow of ``book_id`` in ``[start, end]`` (#246)."""
    return _ledger().cash_flow(actor=actor, start=start, end=end, book_id=book_id)


def account_statement(
    actor: Any,
    *,
    book_id: UUID,
    account_id: UUID,
    start: date,
    end: date,
    cursor: str | None = None,
    page_size: int = 50,
) -> Any:
    """Ledger statement of one account of ``book_id`` in ``[start, end]`` (#246)."""
    return _ledger().account_statement(
        actor=actor,
        account_id=account_id,
        start=start,
        end=end,
        cursor=cursor,
        page_size=page_size,
        book_id=book_id,
    )
