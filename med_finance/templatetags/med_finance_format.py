"""Template filters of the finance app: centavos as reais (``{{ amount|brl }}``) and labels of codes."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from django import template
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext, gettext_lazy, ngettext

from ..models import (
    Bill,
    BillPayment,
    BillRecurrence,
    CashMovement,
    CashSession,
    Charge,
    ChargeNotice,
    ChargeWriteOff,
    Payment,
)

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
    "notice_channel": ChargeNotice.Channel,
}
# Labels of codes that are not model choices: the aging buckets of the receivables report.
LABELS = {
    "aging": {
        "current": gettext_lazy("A vencer"),
        "1-30": gettext_lazy("1–30 dias"),
        "31-60": gettext_lazy("31–60 dias"),
        "61-90": gettext_lazy("61–90 dias"),
        "90+": gettext_lazy("Mais de 90 dias"),
        # The page's own buckets (#465).
        "1-7": gettext_lazy("De 1 a 7 dias"),
        "8-30": gettext_lazy("De 8 a 30 dias"),
        "30+": gettext_lazy("Mais de 30 dias"),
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
    # The bands of "Por vencimento" (#466), with the day itself apart.
    "schedule": {
        "overdue": gettext_lazy("Vencidas"),
        "today": gettext_lazy("Vence hoje"),
        "next_7": gettext_lazy("Próximos 7 dias"),
        "8-30": gettext_lazy("De 8 a 30 dias"),
        "31+": gettext_lazy("Depois de 30 dias"),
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


@register.simple_tag
def charge_state(charge: Any, today: date) -> tuple[str, str]:
    """The state of a charge as a person reads it (#465): how late it is while there is something to receive.

    The core state code of the tone and the label ("Vencida há 12 dias", "Vence hoje", "Em aberto"), for the
    core's badge: ``{% charge_state charge today as state %}{{ state.0|status_badge:state.1 }}``.
    """
    # Only an open charge has a balance (``ChargeInfo``): a draft or a cancelled one is never late.
    late = _due_state(charge.due_date, today) if charge.balance else None
    return late or (finance_state(charge.status, "charge_status"), finance_label(charge.status, "charge_status"))


@register.simple_tag
def bill_state(bill: Any, today: date) -> tuple[str, str]:
    """The state of a bill to pay as a person reads it (#466): the same words as a charge's, while it is owed."""
    late = _due_state(bill.due_date, today) if bill.status in ("open", "partially_paid") else None
    return late or (finance_state(bill.status, "bill_status"), finance_label(bill.status, "bill_status"))


def _due_state(due_date: date, today: date) -> tuple[str, str] | None:
    """How late something owed is, or that it falls due today; ``None`` before that."""
    if due_date < today:
        days = (today - due_date).days
        label = ngettext("Vencida há %(days)s dia", "Vencida há %(days)s dias", days) % {"days": days}
        return STATE_TONE_CODE["danger"], label
    if due_date == today:
        return STATE_TONE_CODE["warning"], gettext("Vence hoje")
    return None


@register.filter
def recurrence_rule(recurrence: Any) -> str:
    """How often a bill repeats: "Todo mês, dia 10" or "A cada 3 meses, dia 10" (#466)."""
    if recurrence.interval_months == 1:
        return gettext("Todo mês, dia %(day)s") % {"day": recurrence.day_of_month}
    return gettext("A cada %(months)s meses, dia %(day)s") % {
        "months": recurrence.interval_months,
        "day": recurrence.day_of_month,
    }


@register.filter
def difference_state(difference: object) -> tuple[str, str]:
    """What the count of a method said (#465), as the state and the label of the core's badge.

    "Bateu", "Faltaram R$ 50,00", "Sobraram R$ 5,00" or "Não conferido".
    """
    if difference is None:
        return STATE_TONE_CODE["neutral"], gettext("Não conferido")
    amount = int(difference)
    if not amount:
        return STATE_TONE_CODE["success"], gettext("Bateu")
    text = gettext("Faltaram %(amount)s") if amount < 0 else gettext("Sobraram %(amount)s")
    return STATE_TONE_CODE["warning"], text % {"amount": brl(abs(amount))}


@register.filter
def session_day(moment: datetime) -> str:
    """The day of a cash session as the desk says it: "sexta, 18/12"."""
    local = timezone.localtime(moment)
    return f"{date_format(local, 'l').lower().removesuffix('-feira')}, {local:%d/%m}"


@register.simple_tag(takes_context=True)
def finance_tabs(context: template.Context) -> list[dict[str, Any]]:
    """The tabs other apps add to the finance after "Contas a pagar" (slot ``med_finance.tabs``, #465)."""
    from skeleton.web.slots import resolve_slot

    from ..slots import TABS

    request, organization_id = context.get("request"), context.get("organization_id")
    if request is None or organization_id is None or not getattr(request.user, "is_authenticated", False):
        return []
    return [
        {"label": item.contribution.label, "url": item.url, "current": request.path.startswith(item.url)}
        for item in resolve_slot(request, TABS, organization_id=organization_id)
        if item.enabled and item.url
    ]


@register.simple_tag(takes_context=True)
def patient_finance_views(context: template.Context) -> list[dict[str, Any]]:
    """The views of the patient's tab "Financeiro" (slot ``med_finance.patient_views``, #466), "Contas" first.

    Empty while no app fills the slot: a single view needs no second level. "Contas" is there only for who
    reads a cash desk, as its page.
    """
    from django.urls import reverse

    from skeleton.web.slots import resolve_slot

    from ..slots import PATIENT_VIEWS

    request, organization_id = context.get("request"), context.get("organization_id")
    patient = context.get("patient_header")
    if request is None or organization_id is None or patient is None:
        return []
    found = [
        {"label": item.contribution.label, "url": item.url}
        for item in resolve_slot(request, PATIENT_VIEWS, patient_id=patient.sysid)
        if item.enabled and item.url
    ]
    if found and reads_desk(context):
        url = reverse("med_finance:patient_section", args=(organization_id, patient.sysid))
        found.insert(0, {"label": gettext("Contas"), "url": url})
    return [{**view, "current": request.path == view["url"]} for view in found]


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
def reads_desk(context: template.Context) -> bool:
    """Whether the person reads a cash desk: the tabs that only a desk opens show only then (#465)."""
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return False
    memo = getattr(request, "_med_finance_reads_desk", None)
    if memo is None:
        from skeleton.service_api import Forbidden, Unavailable

        from ..service_api import FinanceService

        try:
            memo = bool(FinanceService().desks(actor=user))
        except (Forbidden, Unavailable):
            memo = False
        request._med_finance_reads_desk = memo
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
