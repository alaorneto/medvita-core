"""Tables of the finance app (docs/spec.md, "Modelo de dados").

Two containers decide access: ``PriceList`` (a price table) and ``CashDesk`` (a point of
payment, bound to a ledger book). Every other table is derived from one of them. Money is always
an integer of the minor unit (``skeleton.common.money``), never a float.
"""

from __future__ import annotations

from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy

from skeleton.common.models import OrganizationRecord, SealableMixin, SecuredRecord


class PriceList(SecuredRecord):
    """A price table; its item codes are the ``billing_code`` of the appointment types."""

    name = models.CharField(max_length=120)
    currency = models.CharField(max_length=3, default="BRL")
    is_default = models.BooleanField(default=False)
    immutable_fields = ("currency",)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_finance_one_default_price_list",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


class PriceItem(OrganizationRecord):
    price_list = models.ForeignKey(PriceList, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=40)
    description = models.CharField(max_length=200)
    amount = models.PositiveBigIntegerField()
    is_active = models.BooleanField(default=True)
    immutable_fields = ("price_list_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("price_list", "code"),
                condition=Q(deleted_at__isnull=True),
                name="med_finance_price_code",
                violation_error_code="unique",
            ),
        ]
        ordering = ("code", "sysid")


class PriceChange(OrganizationRecord):
    """The amount of a price item from a date on (#212): the history of its prices, never changed.

    The amount of an item on a day is the one of the latest change whose ``valid_from`` is that day
    or before (the newest recorded wins on the same day). ``PriceItem.amount`` keeps the amount the
    item was created with; a charge takes the amount in force on its day and keeps it.
    """

    price_list = models.ForeignKey(PriceList, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(PriceItem, on_delete=models.PROTECT, related_name="+")
    amount = models.PositiveBigIntegerField()
    valid_from = models.DateField()
    changed_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    immutable_fields = ("price_list_id", "item_id", "amount", "valid_from", "changed_by_id")

    class Meta(OrganizationRecord.Meta):
        indexes = [models.Index(fields=("item", "valid_from"), name="med_finance_price_change_item")]
        ordering = ("valid_from", "created_at", "sysid")


class CashDesk(SecuredRecord):
    """A point of payment; it posts to one ledger book and keeps the book accounts of each method.

    ``fiscal_issuer`` says who issues the fiscal document of a payment received here: the practice
    (the default) or, for a professional who receives directly inside a clinic, the professional of
    the appointment. It is configuration only: this app issues no fiscal document.
    """

    class FiscalIssuer(models.TextChoices):
        PRACTICE = "practice", gettext_lazy("Consultório")
        PROFESSIONAL = "professional", gettext_lazy("Profissional da consulta")

    name = models.CharField(max_length=120)
    book = models.ForeignKey("skeleton_ledger.Book", on_delete=models.PROTECT, related_name="+")
    price_list = models.ForeignKey(PriceList, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # Book accounts by payment key ("cash", "pix", "cards", "bank"), resolved at setup by who manages the book.
    payment_accounts = models.JSONField(default=dict, blank=True)
    is_default = models.BooleanField(default=False)
    fiscal_issuer = models.CharField(max_length=12, choices=FiscalIssuer.choices, default=FiscalIssuer.PRACTICE)
    immutable_fields = ("book_id",)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_finance_one_default_desk",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(fiscal_issuer__in=("practice", "professional")), name="med_finance_desk_fiscal_issuer"
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


class CashSession(OrganizationRecord):
    """One opening of a cash desk, from opening to closing; payments belong to an open session."""

    class Status(models.TextChoices):
        OPEN = "open", gettext_lazy("Aberto")
        CLOSED = "closed", gettext_lazy("Fechado")

    desk = models.ForeignKey(CashDesk, on_delete=models.PROTECT, related_name="+")
    opened_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    opened_at = models.DateTimeField()
    opening_amount = models.PositiveBigIntegerField(default=0)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    closed_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True)
    counted_amount = models.PositiveBigIntegerField(null=True, blank=True)
    expected_amount = models.BigIntegerField(null=True, blank=True)
    difference = models.BigIntegerField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    # The check of the other methods at closing (#214), by method code: what the session received
    # (``expected_by_method``) and what the statement or the card machine said (``counted_by_method``,
    # only the methods informed). Cash keeps its columns; a session closed before 0.5.0 has neither.
    expected_by_method = models.JSONField(default=dict, blank=True)
    counted_by_method = models.JSONField(default=dict, blank=True)
    immutable_fields = ("desk_id", "opened_by_id", "opened_at", "opening_amount")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("desk",),
                condition=Q(status="open", deleted_at__isnull=True),
                name="med_finance_one_open_session",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-opened_at", "sysid")


class CashMovement(OrganizationRecord):
    """A supply (cash put in) or a withdrawal (cash taken out) of an open session; posted to the ledger."""

    class Kind(models.TextChoices):
        SUPPLY = "supply", gettext_lazy("Suprimento")
        WITHDRAWAL = "withdrawal", gettext_lazy("Sangria")

    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=200)
    at = models.DateTimeField()
    ledger_entry = models.UUIDField(null=True, blank=True)
    immutable_fields = ("session_id", "kind", "amount", "reason", "at")

    class Meta(OrganizationRecord.Meta):
        ordering = ("at", "sysid")


class Charge(OrganizationRecord):
    """The patient's bill at a desk: a draft until confirmed, when it becomes a receivable title in the ledger."""

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        OPEN = "open", gettext_lazy("Em aberto")
        PARTIALLY_PAID = "partially_paid", gettext_lazy("Parcialmente paga")
        PAID = "paid", gettext_lazy("Paga")
        # Nothing left to receive, part of it written off (#468): never "Paga".
        WRITTEN_OFF = "written_off", gettext_lazy("Encerrada com baixa")
        CANCELLED = "cancelled", gettext_lazy("Cancelada")

    desk = models.ForeignKey(CashDesk, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="med_finance_charges")
    payer_name = models.CharField(max_length=200, blank=True)
    payer_document = models.CharField(max_length=14, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    total = models.PositiveBigIntegerField(default=0)
    paid_total = models.PositiveBigIntegerField(default=0)
    # What will not be received (#468), the sum of the registered write-offs; never part of ``paid_total``.
    written_off_total = models.PositiveBigIntegerField(default=0)
    due_date = models.DateField()
    origin_app = models.CharField(max_length=40, blank=True)
    origin_key = models.CharField(max_length=80, blank=True)
    appointment = models.ForeignKey(
        "med_scheduling.Appointment", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    ledger_title = models.UUIDField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    # Who cancelled it (#214); empty on a charge cancelled before 0.5.0.
    cancelled_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    immutable_fields = ("desk_id", "code", "patient_id", "origin_app", "origin_key", "appointment_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_finance_charge_code"),
            models.UniqueConstraint(
                fields=("organization", "origin_app", "origin_key"),
                condition=~Q(origin_key=""),
                name="med_finance_one_charge_per_origin",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(payer_document__regex=r"^([0-9]{11}|[0-9]{14})?$"), name="med_finance_payer_document"
            ),
        ]
        indexes = [models.Index(fields=("organization", "patient", "status"), name="med_finance_charge_patient")]
        ordering = ("-created_at", "sysid")


class ChargeItem(OrganizationRecord):
    """A line of a charge; changes only while the charge is a draft."""

    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="+")
    price_item = models.ForeignKey(PriceItem, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField(max_length=40, blank=True)
    description = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    unit_amount = models.PositiveBigIntegerField()
    discount_amount = models.PositiveBigIntegerField(default=0)
    total = models.PositiveBigIntegerField(default=0)
    immutable_fields = ("charge_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="med_finance_item_quantity"),
        ]
        ordering = ("created_at", "sysid")


class Payment(OrganizationRecord):
    """A payment of a charge: received in an open cash session, or online by an app (#413); a settlement in the ledger.

    An online payment has no session and no person: ``origin`` is the label of the app that
    registered it, settled from the desk's online account, and ``fee`` the provider's fee, posted as
    an expense (``ledger_fee_entry``).
    """

    class Method(models.TextChoices):
        CASH = "cash", gettext_lazy("Dinheiro")
        PIX = "pix", gettext_lazy("Pix")
        DEBIT_CARD = "debit_card", gettext_lazy("Cartão de débito")
        CREDIT_CARD = "credit_card", gettext_lazy("Cartão de crédito")
        BANK_TRANSFER = "bank_transfer", gettext_lazy("Transferência")
        OTHER = "other", gettext_lazy("Outro")

    class Status(models.TextChoices):
        REGISTERED = "registered", gettext_lazy("Registrado")
        REVERSED = "reversed", gettext_lazy("Estornado")

    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="+")
    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    method = models.CharField(max_length=16, choices=Method.choices)
    amount = models.PositiveBigIntegerField()
    received_at = models.DateTimeField()
    installments = models.PositiveSmallIntegerField(default=1)
    authorization_code = models.CharField(max_length=40, blank=True)
    received_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REGISTERED)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reverse_reason = models.CharField(max_length=200, blank=True)
    ledger_settlement = models.UUIDField(null=True, blank=True)
    # The cash the patient handed over (#214), when more than the amount: the change is the rest.
    # Only cash has it; the payment, the settlement and the receipt are the amount.
    tendered_amount = models.PositiveBigIntegerField(null=True, blank=True)
    # Online (#413): the app that registered it, the provider's fee and its expense entry.
    origin = models.CharField(max_length=64, blank=True)
    fee = models.PositiveBigIntegerField(default=0)
    ledger_fee_entry = models.UUIDField(null=True, blank=True)
    immutable_fields = (
        "charge_id",
        "session_id",
        "method",
        "amount",
        "received_at",
        "installments",
        "received_by_id",
        "tendered_amount",
        "origin",
        "fee",
    )

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(amount__gte=1), name="med_finance_payment_amount"),
            models.CheckConstraint(
                condition=Q(installments__gte=1, installments__lte=24), name="med_finance_payment_installments"
            ),
            # At the desk: a session and a person; online (#413): an app, neither of them.
            models.CheckConstraint(
                condition=Q(origin="", session__isnull=False, received_by__isnull=False)
                | (~Q(origin="") & Q(session__isnull=True, received_by__isnull=True)),
                name="med_finance_payment_origin",
            ),
            models.CheckConstraint(condition=Q(fee__lt=F("amount")) | Q(fee=0), name="med_finance_payment_fee"),
        ]
        ordering = ("received_at", "sysid")


class ChargeWriteOff(OrganizationRecord):
    """Part of a charge's balance the clinic will not receive (#468): a settlement without money in the ledger.

    It is not a payment: it has no method, session or receipt and is never counted as received. A
    wrong one is reversed, never edited, and the charge has the balance again.
    """

    class Status(models.TextChoices):
        REGISTERED = "registered", gettext_lazy("Registrada")
        REVERSED = "reversed", gettext_lazy("Estornada")

    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="+")
    amount = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=200)
    written_off_at = models.DateTimeField()
    written_off_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REGISTERED)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reverse_reason = models.CharField(max_length=200, blank=True)
    ledger_settlement = models.UUIDField(null=True, blank=True)
    immutable_fields = ("charge_id", "amount", "reason", "written_off_at", "written_off_by_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(amount__gte=1), name="med_finance_write_off_amount"),
        ]
        ordering = ("written_off_at", "sysid")


class Receipt(SealableMixin, OrganizationRecord):
    """The receipt of one payment: numbered without gaps per year and sealed at issue; it never changes.

    A voided receipt stays, marked by a ``ReceiptVoid``; its number is never reused.
    """

    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="+")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=20)
    issued_at = models.DateTimeField()
    amount = models.PositiveBigIntegerField()
    method = models.CharField(max_length=16)
    payer_name = models.CharField(max_length=200)
    payer_document = models.CharField(max_length=14, blank=True)
    patient_name = models.CharField(max_length=200)
    description = models.CharField(max_length=500)
    issuer_name = models.CharField(max_length=200)
    issuer_document = models.CharField(max_length=14, blank=True)
    professional_name = models.CharField(max_length=200, blank=True)
    professional_council = models.CharField(max_length=60, blank=True)
    professional_tax_id = models.CharField(max_length=11, blank=True)
    # What else the receipt photographs (#215): the clinic's address and phone, the charge's number,
    # total and balance after the payment, the installments and the appointment's code and date.
    # Outside ``seal_fields`` so the receipts sealed before keep their digest: the extra covers it.
    details = models.JSONField(default=dict, blank=True)
    # The references are immutable from creation; the seal digest covers them through the extra.
    seal_fields = (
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
    )
    immutable_fields = ("charge_id", "payment_id", "details")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "number"), name="med_finance_receipt_number"),
            models.UniqueConstraint(fields=("payment",), name="med_finance_one_receipt_per_payment"),
        ]
        ordering = ("-issued_at", "sysid")


class ReceiptVoid(OrganizationRecord):
    """The voiding of a receipt: the receipt stays intact and is shown as voided."""

    receipt = models.OneToOneField(Receipt, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=300)
    voided_at = models.DateTimeField()
    # Empty when the online payment was reversed by its app (#413), with no person.
    voided_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    immutable_fields = ("receipt_id", "reason", "voided_at", "voided_by_id")

    class Meta(OrganizationRecord.Meta):
        ordering = ("voided_at", "sysid")


class ChargeNotice(OrganizationRecord):
    """That a notice about a charge left to the patient (#465): the reminder of it or its receipt.

    When, by whom and on which channel; never the text, the contact or anything the patient answered.
    """

    class Kind(models.TextChoices):
        REMINDER = "reminder", gettext_lazy("Cobrança")
        RECEIPT = "receipt", gettext_lazy("Recibo")

    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp", gettext_lazy("WhatsApp")
        EMAIL = "email", gettext_lazy("e-mail")
        PHONE = "phone", gettext_lazy("telefone")

    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    receipt = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    channel = models.CharField(max_length=12, choices=Channel.choices)
    sent_at = models.DateTimeField()
    sent_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    immutable_fields = ("charge_id", "kind", "receipt_id", "channel", "sent_at", "sent_by_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(kind="receipt", receipt__isnull=False) | Q(kind="reminder", receipt__isnull=True),
                name="med_finance_charge_notice_kind",
            ),
        ]
        indexes = [models.Index(fields=("charge", "sent_at"), name="med_finance_charge_notice")]
        ordering = ("-sent_at", "sysid")


# ------------------------------------------------------------------------------ accounts payable


class PayableWallet(SecuredRecord):
    """The clinic's accounts payable (ADR-006): a container of its own, apart from the cash desk.

    Who reads the wallet reads its suppliers, bills and payments; the reception, who works at the
    desk, does not see the clinic's expenses. ``payment_accounts`` keeps the book accounts the bills
    are paid from ("bank", "company_card"), resolved at setup by who manages the book; cash comes
    from the desk of the open session.
    """

    name = models.CharField(max_length=120)
    book = models.ForeignKey("skeleton_ledger.Book", on_delete=models.PROTECT, related_name="+")
    payment_accounts = models.JSONField(default=dict, blank=True)
    is_default = models.BooleanField(default=False)
    immutable_fields = ("book_id",)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_finance_one_default_wallet",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


class Supplier(OrganizationRecord):
    """Who the clinic pays: a company or a person; never deleted, deactivated instead."""

    wallet = models.ForeignKey(PayableWallet, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    document = models.CharField(max_length=14, blank=True)
    pix_key = models.CharField(max_length=140, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.CharField(max_length=200, blank=True)
    note = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("wallet_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("wallet", "document"),
                condition=Q(deleted_at__isnull=True) & ~Q(document=""),
                name="med_finance_supplier_document",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(document__regex=r"^([0-9]{11}|[0-9]{14})?$"), name="med_finance_supplier_document_digits"
            ),
        ]
        ordering = ("name", "sysid")


class BillRecurrence(OrganizationRecord):
    """A bill that repeats every ``interval_months`` (rent, internet, salaries); generated by an actor."""

    class Status(models.TextChoices):
        ACTIVE = "active", gettext_lazy("Ativa")
        PAUSED = "paused", gettext_lazy("Pausada")
        ENDED = "ended", gettext_lazy("Encerrada")

    wallet = models.ForeignKey(PayableWallet, on_delete=models.PROTECT, related_name="+")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=200)
    category = models.CharField(max_length=60)
    amount = models.PositiveBigIntegerField()
    day_of_month = models.PositiveSmallIntegerField()
    interval_months = models.PositiveSmallIntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    max_occurrences = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    generated_until = models.DateField(null=True, blank=True)
    immutable_fields = ("wallet_id", "start_date")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(day_of_month__gte=1, day_of_month__lte=31), name="med_finance_recurrence_day"
            ),
            models.CheckConstraint(
                condition=Q(interval_months__gte=1, interval_months__lte=12), name="med_finance_recurrence_interval"
            ),
        ]
        ordering = ("description", "sysid")


class Bill(OrganizationRecord):
    """A bill the clinic pays: a payable title in the ledger from the moment it is created.

    The amount, the category, the supplier and the dates are the title's and never change: a wrong
    bill is cancelled and created again. Installments of one purchase share ``series``.
    """

    class Status(models.TextChoices):
        OPEN = "open", gettext_lazy("Em aberto")
        PARTIALLY_PAID = "partially_paid", gettext_lazy("Parcialmente paga")
        PAID = "paid", gettext_lazy("Paga")
        CANCELLED = "cancelled", gettext_lazy("Cancelada")

    wallet = models.ForeignKey(PayableWallet, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=200)
    category = models.CharField(max_length=60)
    amount = models.PositiveBigIntegerField()
    paid_total = models.PositiveBigIntegerField(default=0)
    issue_date = models.DateField()
    due_date = models.DateField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    document_number = models.CharField(max_length=60, blank=True)
    barcode = models.CharField(max_length=60, blank=True)
    series = models.UUIDField(null=True, blank=True)
    installment_number = models.PositiveSmallIntegerField(default=1)
    installment_count = models.PositiveSmallIntegerField(default=1)
    recurrence = models.ForeignKey(BillRecurrence, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    origin_app = models.CharField(max_length=40, blank=True)
    origin_key = models.CharField(max_length=80, blank=True)
    ledger_title = models.UUIDField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    cancelled_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    immutable_fields = (
        "wallet_id",
        "code",
        "supplier_id",
        "category",
        "amount",
        "issue_date",
        "due_date",
        "series",
        "installment_number",
        "installment_count",
        "recurrence_id",
        "origin_app",
        "origin_key",
    )

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_finance_bill_code"),
            models.UniqueConstraint(
                fields=("organization", "origin_app", "origin_key"),
                condition=~Q(origin_key=""),
                name="med_finance_one_bill_per_origin",
                violation_error_code="unique",
            ),
            models.UniqueConstraint(
                fields=("recurrence", "due_date"),
                condition=Q(recurrence__isnull=False),
                name="med_finance_one_bill_per_occurrence",
                violation_error_code="unique",
            ),
            models.CheckConstraint(condition=Q(amount__gte=1), name="med_finance_bill_amount"),
        ]
        indexes = [models.Index(fields=("organization", "status", "due_date"), name="med_finance_bill_due")]
        ordering = ("due_date", "code", "sysid")


class BillPayment(OrganizationRecord):
    """A payment of a bill: a settlement of its title; cash comes out of an open cash session."""

    class Method(models.TextChoices):
        PIX = "pix", gettext_lazy("Pix")
        BOLETO = "boleto", gettext_lazy("Boleto")
        BANK_TRANSFER = "bank_transfer", gettext_lazy("Transferência")
        DEBIT = "debit", gettext_lazy("Débito em conta")
        COMPANY_CARD = "company_card", gettext_lazy("Cartão de crédito da clínica")
        CASH = "cash", gettext_lazy("Dinheiro do caixa")
        OTHER = "other", gettext_lazy("Outro")

    class Status(models.TextChoices):
        REGISTERED = "registered", gettext_lazy("Registrado")
        REVERSED = "reversed", gettext_lazy("Estornado")

    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name="+")
    method = models.CharField(max_length=16, choices=Method.choices)
    amount = models.PositiveBigIntegerField()
    interest_amount = models.PositiveBigIntegerField(default=0)
    discount_amount = models.PositiveBigIntegerField(default=0)
    paid_on = models.DateField()
    paid_at = models.DateTimeField()
    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    paid_by = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REGISTERED)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reverse_reason = models.CharField(max_length=200, blank=True)
    ledger_settlement = models.UUIDField(null=True, blank=True)
    immutable_fields = (
        "bill_id",
        "method",
        "amount",
        "interest_amount",
        "discount_amount",
        "paid_on",
        "paid_at",
        "session_id",
        "paid_by_id",
    )

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(amount__gte=1), name="med_finance_bill_payment_amount"),
            models.CheckConstraint(
                condition=Q(method="cash", session__isnull=False) | (~Q(method="cash") & Q(session__isnull=True)),
                name="med_finance_bill_payment_session",
            ),
        ]
        ordering = ("paid_at", "sysid")
