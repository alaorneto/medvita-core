"""Template filters of the finance app: centavos as reais (``{{ amount|brl }}``) and labels of codes."""

from django import template
from django.utils.translation import gettext_lazy

from ..models import Bill, BillPayment, BillRecurrence, CashMovement, CashSession, Charge, ChargeWriteOff, Payment

register = template.Library()

CHOICES = {
    "charge_status": Charge.Status,
    "method": Payment.Method,
    "movement": CashMovement.Kind,
    "payment_status": Payment.Status,
    "write_off_status": ChargeWriteOff.Status,
    "session_status": CashSession.Status,
    "bill_status": Bill.Status,
    "bill_method": BillPayment.Method,
    "bill_payment_status": BillPayment.Status,
    "recurrence_status": BillRecurrence.Status,
}
# Labels of codes that are not model choices: the aging buckets of the receivables report.
LABELS = {
    "aging": {
        "current": gettext_lazy("A vencer"),
        "1-30": gettext_lazy("1–30 dias"),
        "31-60": gettext_lazy("31–60 dias"),
        "61-90": gettext_lazy("61–90 dias"),
        "90+": gettext_lazy("Mais de 90 dias"),
    },
    # The buckets of the bills to pay (#234): overdue by age, then what falls due.
    "due": {
        "90+": gettext_lazy("Vencidas há mais de 90 dias"),
        "61-90": gettext_lazy("Vencidas há 61–90 dias"),
        "31-60": gettext_lazy("Vencidas há 31–60 dias"),
        "1-30": gettext_lazy("Vencidas há 1–30 dias"),
        "next_7": gettext_lazy("Vencem em até 7 dias"),
        "later": gettext_lazy("Vencem depois"),
    },
    # Accounting consultation labels (#246).
    "account_kind": {
        "asset": gettext_lazy("Ativo"),
        "liability": gettext_lazy("Passivo"),
        "equity": gettext_lazy("Patrimônio líquido"),
        "revenue": gettext_lazy("Receita"),
        "expense": gettext_lazy("Despesa"),
    },
    "entry_kind": {
        "manual": gettext_lazy("Manual"),
        "rule": gettext_lazy("Por regra"),
        "accrual": gettext_lazy("Reconhecimento"),
        "settlement": gettext_lazy("Baixa"),
        "reversal": gettext_lazy("Estorno"),
        "opening": gettext_lazy("Abertura"),
    },
    "entry_source": {
        "med_finance.charge": gettext_lazy("Conta a receber"),
        "med_finance.bill": gettext_lazy("Conta a pagar"),
        "med_finance.cashmovement": gettext_lazy("Movimento de caixa"),
    },
    "book_basis": {
        "cash": gettext_lazy("Regime de caixa"),
        "accrual": gettext_lazy("Regime de competência"),
    },
}

# The core's status_badge and marker read fixed maps (#121): a state or marker of this app is shown with a core code
# of the same tone and this app's own label. Tones: success concluído; brand em andamento; warning pede atenção;
# danger falhou ou é irreversível; neutral inativo, encerrado ou rascunho.
STATE_TONE_CODE = {
    "success": "completed",
    "brand": "running",
    "warning": "pending",
    "danger": "failed",
    "neutral": "withdrawn",
}
MARKER_TONE_CODE = {"brand": "primary", "warning": "locked", "neutral": "private"}
TONES = {
    ("charge_status", "draft"): "neutral",
    ("charge_status", "open"): "warning",
    ("charge_status", "partially_paid"): "warning",
    ("charge_status", "paid"): "success",
    ("charge_status", "written_off"): "neutral",
    ("charge_status", "cancelled"): "neutral",
    ("write_off_status", "registered"): "neutral",
    ("write_off_status", "reversed"): "neutral",
    ("session_status", "open"): "brand",
    ("session_status", "closed"): "neutral",
    ("payment_status", "registered"): "success",
    ("payment_status", "reversed"): "neutral",
    ("price_status", "active"): "success",
    ("price_status", "inactive"): "neutral",
    ("receipt_status", "issued"): "success",
    ("receipt_status", "voided"): "neutral",
    ("bill_status", "open"): "warning",
    ("bill_status", "partially_paid"): "warning",
    ("bill_status", "paid"): "success",
    ("bill_status", "cancelled"): "neutral",
    ("bill_payment_status", "registered"): "success",
    ("bill_payment_status", "reversed"): "neutral",
    ("recurrence_status", "active"): "brand",
    ("recurrence_status", "paused"): "warning",
    ("recurrence_status", "ended"): "neutral",
    ("supplier_status", "active"): "success",
    ("supplier_status", "inactive"): "neutral",
}


@register.filter
def brl(value: object) -> str:
    """``123456`` → ``R$ 1.234,56``, with a non-breaking space after the sign of the currency."""
    if value in (None, ""):
        return "—"
    amount = int(value)
    sign = "-" if amount < 0 else ""
    reais, cents = divmod(abs(amount), 100)
    return f"{sign}R$ {reais:,}".replace(",", ".") + f",{cents:02d}"


@register.filter
def finance_label(value: object, kind: str) -> str:
    """The translated label of a code of this app (``{{ charge.status|finance_label:"charge_status" }}``)."""
    choices = CHOICES.get(kind)
    labels = dict(choices.choices) if choices is not None else LABELS.get(kind)
    if labels is None:
        return str(value)
    return str(labels.get(value, value))


@register.filter
def finance_state(value: object, kind: str) -> str:
    """The core state code with this app's tone: ``{{ code|finance_state:"charge_status"|status_badge:label }}``."""
    return STATE_TONE_CODE[TONES.get((kind, str(value)), "neutral")]


@register.filter
def finance_marker(tone: object) -> str:
    """The core marker code of a tone: ``{{ "warning"|finance_marker|marker:label }}``."""
    return MARKER_TONE_CODE.get(str(tone), "private")


@register.filter
def tax_id(value: object) -> str:
    """``12345678909`` → ``123.456.789-09`` and a CNPJ with its dots, bar and dash; anything else as it came (#215)."""
    digits = "".join(char for char in str(value or "") if char.isdigit())
    if len(digits) == 11:
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"
    if len(digits) == 14:
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    return str(value or "")


@register.filter
def phone(value: object) -> str:
    """``1133334444`` → ``(11) 3333-4444`` and a mobile with nine digits; anything else as it came (#215)."""
    digits = "".join(char for char in str(value or "") if char.isdigit())
    if len(digits) in (10, 11):
        return f"({digits[:2]}) {digits[2:-4]}-{digits[-4:]}"
    return str(value or "")


@register.filter
def in_words(value: object) -> str:
    from ..money_words import amount_words

    return amount_words(int(value)) if value not in (None, "") else ""


@register.filter
def expense_category(value: object) -> str:
    """The label of an expense category of the bills (its account key): ``{{ bill.category|expense_category }}``."""
    from ..payables import category_label

    return category_label(str(value))


@register.filter
def month_label(value: object) -> str:
    """Format a ``date`` representing a month as ``MM/AAAA`` (#246)."""
    if hasattr(value, "strftime"):
        return value.strftime("%m/%Y")
    return str(value or "")


@register.simple_tag(takes_context=True)
def reads_ledger(context: template.Context) -> bool:
    """Whether the person reads the clinic's default ledger book: the Contabilidade section shows only then (#246)."""
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return False
    memo = getattr(request, "_med_finance_reads_ledger", None)
    if memo is None:
        from skeleton.service_api import Forbidden, NotFound, Unavailable

        from ..service_api import FinanceService

        try:
            FinanceService().ledger_book(actor=user)
            memo = True
        except (NotFound, Forbidden, Unavailable):
            memo = False
        request._med_finance_reads_ledger = memo
    return memo


@register.simple_tag(takes_context=True)
def reads_payables(context: template.Context) -> bool:
    """Whether the person reads a payables wallet: the tab "Contas a pagar" shows only then (#230)."""
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return False
    memo = getattr(request, "_med_finance_reads_payables", None)
    if memo is None:
        from skeleton.service_api import Forbidden, Unavailable

        from ..service_api import FinanceService

        try:
            memo = bool(FinanceService().wallets(actor=user))
        except (Forbidden, Unavailable):
            memo = False
        request._med_finance_reads_payables = memo
    return memo
