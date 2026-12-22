"""Tables, account keys, sequences, events and contributions of the finance app, registered in ``ready()``."""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

APP_LABEL = "med_finance"


def _name_update(record, *, user, values):
    """Generic gateway update of a container: only its name."""
    for name, value in values.items():
        setattr(record, name, value)
    record.save(update_fields=set(values))


def register_price_and_desk_tables() -> None:
    from skeleton.system.record_operations import RecordOperations, register_record_operations
    from skeleton.system.registry import TableSpec, register

    from .models import CashDesk, PriceChange, PriceItem, PriceList

    register(
        TableSpec(
            model=PriceList,
            description=_("Tabelas de preços do consultório."),
            label=_("Tabelas de preços"),
            scope="organization",
            read_fields=("name", "currency", "is_default", "owner", "visibility"),
            write_fields=("name",),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    register_record_operations("med_finance.pricelist", RecordOperations(update=_name_update))
    register(
        TableSpec(
            model=PriceItem,
            description=_("Itens de uma tabela de preços; o código é o código de cobrança da agenda."),
            label=_("Itens de preço"),
            scope="organization",
            read_fields=("price_list", "code", "description", "amount", "is_active"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="price_list",
        )
    )
    register(
        TableSpec(
            model=PriceChange,
            description=_("Histórico de preços de um item: o valor e a data a partir da qual vale."),
            label=_("Vigências de preço"),
            scope="organization",
            read_fields=("price_list", "item", "amount", "valid_from", "changed_by"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="price_list",
        )
    )
    register(
        TableSpec(
            model=CashDesk,
            description=_("Caixas: pontos de recebimento ligados a um livro contábil."),
            label=_("Caixas"),
            scope="organization",
            read_fields=("name", "book", "price_list", "is_default", "fiscal_issuer", "owner", "visibility"),
            write_fields=("name",),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    register_record_operations("med_finance.cashdesk", RecordOperations(update=_name_update))


ACCOUNT_KEYS = (
    ("service_revenue", "Receita de atendimentos", "revenue"),
    ("cash", "Dinheiro em caixa", "asset"),
    ("pix", "Pix a compensar", "asset"),
    ("cards", "Cartões a receber", "asset"),
    ("bank", "Banco", "asset"),
    ("owner_transfers", "Aportes e retiradas do titular", "equity"),
    ("write_offs", "Valores não recebidos (baixas)", "revenue"),
    ("company_card", "Cartão de crédito da clínica", "liability"),
    # Online payments (#413): the balance at the provider and its fees.
    ("online", "Contas de pagamento online", "asset"),
    ("payment_fees", "Tarifas de pagamento online", "expense"),
)
# Expense categories of the bills (#230): account key name, label, account code in the services chart.
EXPENSE_CATEGORIES = (
    ("expense_rent", "Aluguel e condomínio", "5.5"),
    ("expense_payroll", "Pessoal e encargos", "5.6"),
    ("expense_supplies", "Materiais e insumos", "5.7"),
    ("expense_utilities", "Água, luz, telefone e internet", "5.8"),
    ("expense_services", "Serviços de terceiros", "5.9"),
    ("expense_taxes", "Impostos e taxas", "5.10"),
    ("expense_other", "Outras despesas", "5.11"),
)


def register_account_keys() -> None:
    from skeleton.contrib.ledger.service_api import AccountKey, register_account_key

    for name, label, kind in ACCOUNT_KEYS:
        register_account_key(AccountKey(code=f"{APP_LABEL}.{name}", label=label, kind=kind))
    for name, label, _code in EXPENSE_CATEGORIES:
        register_account_key(AccountKey(code=f"{APP_LABEL}.{name}", label=label, kind="expense"))


def register_contributions() -> None:
    from applications.med_patients.service_api import SetupStep, register_setup_step

    register_setup_step(SetupStep("med_finance.desk", _("Caixa"), "med_finance:setup", _has_desk, order=40))
    register_setup_step(SetupStep("med_finance.prices", _("Preços"), "med_finance:setup_prices", _has_prices, order=42))
    register_setup_step(
        SetupStep("med_finance.payables", _("Contas a pagar"), "med_finance:payables_setup", _has_wallet, order=45)
    )


def _has_desk(*, actor) -> bool:
    from .service_api import FinanceService

    return bool(FinanceService().desks(actor=actor))


def _has_prices(*, actor) -> bool:
    """Done once the desk exists and every private appointment type of the agenda has its price (#242)."""
    from .integration import unpriced_codes

    return _has_desk(actor=actor) and not unpriced_codes(actor=actor)


def _has_wallet(*, actor) -> bool:
    from .service_api import FinanceService

    return bool(FinanceService().wallets(actor=actor))


def register_cash_tables() -> None:
    from skeleton.contrib.ledger.service_api import Key, PostingRule, RuleLine, register_posting_rule
    from skeleton.system.registry import TableSpec, register

    from .models import CashMovement, CashSession

    register(
        TableSpec(
            model=CashSession,
            description=_("Sessões de caixa: abertura, fechamento e a diferença contada."),
            label=_("Sessões de caixa"),
            scope="organization",
            read_fields=(
                "desk",
                "opened_by",
                "opened_at",
                "opening_amount",
                "status",
                "closed_by",
                "closed_at",
                "counted_amount",
                "expected_amount",
                "difference",
                "note",
                "expected_by_method",
                "counted_by_method",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="desk",
        )
    )
    register(
        TableSpec(
            model=CashMovement,
            description=_("Suprimentos e sangrias de uma sessão de caixa, lançados no livro."),
            label=_("Movimentos de caixa"),
            scope="organization",
            read_fields=("session", "kind", "amount", "reason", "at", "ledger_entry"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="session",
        )
    )
    for code, label, debit, credit in (
        ("cash_supply", "Suprimento de caixa", "med_finance.cash", "med_finance.owner_transfers"),
        ("cash_withdrawal", "Sangria de caixa", "med_finance.owner_transfers", "med_finance.cash"),
    ):
        register_posting_rule(
            PostingRule(
                code=f"{APP_LABEL}.{code}",
                label=label,
                source_table_key="med_finance.cashmovement",
                source_action="update",
                lines=(RuleLine("debit", Key(debit), "amount"), RuleLine("credit", Key(credit), "amount")),
            )
        )


CHARGE_SEQUENCE = "med_finance.charge"
CHARGE_EVENTS = ("confirmed", "paid", "cancelled", "written_off", "write_off_reversed")


def register_charges() -> None:
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import TableSpec, register

    from .models import Charge, ChargeItem, ChargeWriteOff

    register(
        TableSpec(
            model=Charge,
            description=_("Contas a receber do paciente no caixa; confirmadas viram títulos a receber no livro."),
            label=_("Contas a receber"),
            scope="organization",
            read_fields=(
                "desk",
                "code",
                "patient",
                "payer_name",
                "payer_document",
                "status",
                "total",
                "paid_total",
                "written_off_total",
                "due_date",
                "origin_app",
                "origin_key",
                "appointment",
                "ledger_title",
                "note",
                "confirmed_at",
                "cancelled_at",
                "cancel_reason",
                "cancelled_by",
            ),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=("payer_name", "payer_document"),
            expose_api=False,
            access_parent="desk",
        )
    )
    register(
        TableSpec(
            model=ChargeItem,
            description=_("Itens de uma conta."),
            label=_("Itens de conta"),
            scope="organization",
            read_fields=(
                "charge",
                "price_item",
                "code",
                "description",
                "quantity",
                "unit_amount",
                "discount_amount",
                "total",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="charge",
        )
    )
    register(
        TableSpec(
            model=ChargeWriteOff,
            description=_("Baixas do saldo de uma conta que não será recebido, com o motivo."),
            label=_("Baixas de saldo"),
            scope="organization",
            read_fields=(
                "charge",
                "amount",
                "reason",
                "written_off_at",
                "written_off_by",
                "status",
                "reversed_at",
                "reversed_by",
                "reverse_reason",
                "ledger_settlement",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="charge",
        )
    )
    register_sequence(SequenceSpec(key=CHARGE_SEQUENCE, period="none", template="C{number:08d}", owner_app=APP_LABEL))
    for name in CHARGE_EVENTS:
        register_event_type(
            EventType(
                code=f"{APP_LABEL}.charge_{name}",
                table_key="med_finance.charge",
                payload_fields=("code", "desk", "patient", "status", "total", "origin_app", "origin_key"),
                owner_app=APP_LABEL,
            )
        )


def register_payments() -> None:
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.system.registry import TableSpec, register

    from .models import Payment

    register(
        TableSpec(
            model=Payment,
            description=_(
                "Pagamentos das contas, recebidos numa sessão de caixa ou online por uma app e baixados no livro."
            ),
            label=_("Pagamentos"),
            scope="organization",
            read_fields=(
                "charge",
                "session",
                "method",
                "amount",
                "received_at",
                "installments",
                "authorization_code",
                "received_by",
                "status",
                "reversed_at",
                "reverse_reason",
                "ledger_settlement",
                "tendered_amount",
                "origin",
                "fee",
                "ledger_fee_entry",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="charge",
        )
    )
    for name in ("registered", "reversed"):
        register_event_type(
            EventType(
                code=f"{APP_LABEL}.payment_{name}",
                table_key="med_finance.payment",
                payload_fields=("charge", "method", "amount", "status"),
                owner_app=APP_LABEL,
            )
        )
    # The provider's fee of an online payment (#413): an expense taken from the online account.
    from skeleton.contrib.ledger.service_api import Key, PostingRule, RuleLine, register_posting_rule

    register_posting_rule(
        PostingRule(
            code=f"{APP_LABEL}.payment_fee",
            label="Tarifa de pagamento online",
            source_table_key="med_finance.payment",
            source_action="update",
            lines=(
                RuleLine("debit", Key("med_finance.payment_fees"), "amount"),
                RuleLine("credit", Key("med_finance.online"), "amount"),
            ),
        )
    )


RECEIPT_SEQUENCE = "med_finance.receipt"


def register_receipts() -> None:
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import SealPolicy, TableSpec, register

    from .models import Receipt, ReceiptVoid

    register(
        TableSpec(
            model=Receipt,
            description=_("Recibos numerados por ano e selados na emissão; não substituem documento fiscal."),
            label=_("Recibos"),
            scope="organization",
            read_fields=(
                "charge",
                "payment",
                "number",
                "issued_at",
                "amount",
                "method",
                "payer_name",
                "payer_document",
                "patient_name",
                "description",
                "issuer_name",
                "issuer_document",
                "professional_name",
                "professional_council",
                "professional_tax_id",
                "details",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=(
                "payer_name",
                "payer_document",
                "patient_name",
                "issuer_document",
                "professional_name",
                "professional_tax_id",
            ),
            expose_api=False,
            access_parent="charge",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
        )
    )
    register(
        TableSpec(
            model=ReceiptVoid,
            description=_("Anulações de recibos; o recibo continua íntegro e o número não volta."),
            label=_("Anulações de recibo"),
            scope="organization",
            read_fields=("receipt", "reason", "voided_at", "voided_by"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="receipt",
        )
    )
    register_sequence(
        SequenceSpec(key=RECEIPT_SEQUENCE, period="year", template="{year}/{number:06d}", owner_app=APP_LABEL)
    )
    for name in ("issued", "voided"):
        register_event_type(
            EventType(
                code=f"{APP_LABEL}.receipt_{name}",
                table_key="med_finance.receipt",
                payload_fields=("number", "charge", "amount", "seal_digest"),
                owner_app=APP_LABEL,
            )
        )


def register_charge_notices() -> None:
    """That a reminder or a receipt left to the patient (#465): derived from the charge, never exposed."""
    from skeleton.system.registry import TableSpec, register

    from .models import ChargeNotice

    register(
        TableSpec(
            model=ChargeNotice,
            description=_("Avisos enviados ao paciente sobre uma conta: quando, por quem e o canal, sem o texto."),
            label=_("Avisos de conta"),
            scope="organization",
            read_fields=("charge", "kind", "receipt", "channel", "sent_at", "sent_by"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="charge",
        )
    )


def register_token_scopes() -> None:
    """Named scopes of the REST API (#61); a broad OIDC token carries them too, the role still decides."""
    from skeleton.integrations.tokens.scopes import register_token_scope

    from .api_support import SCOPE_READ, SCOPE_WRITE

    register_token_scope(SCOPE_READ, _("Ler preços, contas a receber e a pagar, pagamentos e recibos pela API"))
    register_token_scope(
        SCOPE_WRITE, _("Abrir contas a receber e a pagar e registrar recebimentos e pagamentos pela API")
    )


def register_slots() -> None:
    """The slots of the finance screens (#177, #465, #466): panels, tabs and the views of the patient's tab."""
    from .slots import declare_slots

    declare_slots()


RECURRING_BILLS_JOB = "med_finance.generate_recurring_bills"
BILL_SEQUENCE = "med_finance.bill"
BILL_EVENTS = ("created", "paid", "cancelled")
# The boleto and the invoice of a bill (#233): checked by content by the core's files.
BILL_ATTACHMENT_TYPES = ("application/pdf", "image/png", "image/jpeg")
BILL_ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024


def register_payables() -> None:
    """The accounts payable (#230, #231): the wallet, suppliers, bills, payments and recurrences."""
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.record_operations import RecordOperations, register_record_operations
    from skeleton.system.registry import AttachmentPolicy, TableSpec, register

    from .models import Bill, BillPayment, BillRecurrence, PayableWallet, Supplier

    register(
        TableSpec(
            model=PayableWallet,
            description=_("Contas a pagar da clínica: fornecedores, contas e pagamentos, ligados a um livro contábil."),
            label=_("Carteiras de contas a pagar"),
            scope="organization",
            read_fields=("name", "book", "is_default", "owner", "visibility"),
            write_fields=("name",),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    register_record_operations("med_finance.payablewallet", RecordOperations(update=_name_update))
    register(
        TableSpec(
            model=Supplier,
            description=_("Fornecedores e favorecidos das contas a pagar."),
            label=_("Fornecedores"),
            scope="organization",
            read_fields=("wallet", "name", "document", "pix_key", "phone", "email", "note", "is_active"),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=("name", "document", "pix_key", "phone", "email"),
            expose_api=False,
            access_parent="wallet",
        )
    )
    register(
        TableSpec(
            model=BillRecurrence,
            description=_("Contas a pagar que se repetem todo mês ou a cada alguns meses."),
            label=_("Contas a pagar recorrentes"),
            scope="organization",
            read_fields=(
                "wallet",
                "supplier",
                "description",
                "category",
                "amount",
                "day_of_month",
                "interval_months",
                "start_date",
                "end_date",
                "max_occurrences",
                "status",
                "generated_until",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="wallet",
        )
    )
    register(
        TableSpec(
            model=Bill,
            description=_("Contas a pagar da clínica; cada uma é um título a pagar no livro."),
            label=_("Contas a pagar"),
            scope="organization",
            read_fields=(
                "wallet",
                "code",
                "supplier",
                "description",
                "category",
                "amount",
                "paid_total",
                "issue_date",
                "due_date",
                "status",
                "document_number",
                "barcode",
                "series",
                "installment_number",
                "installment_count",
                "recurrence",
                "origin_app",
                "origin_key",
                "ledger_title",
                "note",
                "cancelled_at",
                "cancel_reason",
                "cancelled_by",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="wallet",
            attachments=AttachmentPolicy(max_bytes=BILL_ATTACHMENT_MAX_BYTES, types=BILL_ATTACHMENT_TYPES),
        )
    )
    register(
        TableSpec(
            model=BillPayment,
            description=_("Pagamentos das contas a pagar, baixados no livro."),
            label=_("Pagamentos de contas a pagar"),
            scope="organization",
            read_fields=(
                "bill",
                "method",
                "amount",
                "interest_amount",
                "discount_amount",
                "paid_on",
                "paid_at",
                "session",
                "paid_by",
                "status",
                "reversed_at",
                "reversed_by",
                "reverse_reason",
                "ledger_settlement",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="bill",
        )
    )
    register_sequence(SequenceSpec(key=BILL_SEQUENCE, period="none", template="P{number:08d}", owner_app=APP_LABEL))
    for name in BILL_EVENTS:
        register_event_type(
            EventType(
                code=f"{APP_LABEL}.bill_{name}",
                table_key="med_finance.bill",
                payload_fields=("code", "wallet", "supplier", "status", "amount", "origin_app", "origin_key"),
                owner_app=APP_LABEL,
            )
        )
    for name in ("registered", "reversed"):
        register_event_type(
            EventType(
                code=f"{APP_LABEL}.bill_payment_{name}",
                table_key="med_finance.billpayment",
                payload_fields=("bill", "method", "amount", "status"),
                owner_app=APP_LABEL,
            )
        )


def register_jobs() -> None:
    """The bills that repeat are created every day (ADR-009), 30 days before they fall due."""
    from datetime import time

    from skeleton.jobs.periodic import register_periodic
    from skeleton.jobs.registry import JobType, register_job_type

    from . import jobs

    register_job_type(
        JobType(code=RECURRING_BILLS_JOB, handler=jobs.generate_recurring_bills, run_as="system", owner_app=APP_LABEL)
    )
    register_periodic(RECURRING_BILLS_JOB, RECURRING_BILLS_JOB, daily_at=time(6, 37))
