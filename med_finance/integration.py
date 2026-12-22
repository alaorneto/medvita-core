"""Contributions of the finance app to the agenda and the patient page.

The "Receber" action on an appointment (the slot ``med_scheduling.appointment_actions``, #177, from
the arrival until the appointment is over), the "Financeiro" tab and the balance panel of the "Resumo"
tab (only for who reads a cash desk), timeline items without amounts, the data subject report
lines and the retention guard of the fiscal records (five years).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy, ngettext

# Fiscal records are kept five years (CTN, art. 173); confirm the term with the accountant.
RETENTION_YEARS = 5


# The states in which "Receber" fits: from the arrival on, until the appointment is over.
COLLECT_STATUSES = ("arrived", "in_progress", "completed")


def collect_fits(*, actor: Any, appointment_id: UUID) -> bool:
    """``visible`` of "Receber": who receives at a desk (#218), on an appointment in the right state.

    The state is read by the scheduling service (NotFound hides it); receiving is changing a cash
    desk, which the professionals do not (docs/access-model.md). Only presentation: the charge
    keeps authorizing the desk, so a direct post of who does not receive is refused.
    """
    from applications.med_scheduling.service_api import SchedulingService

    from .service_api import FinanceService

    detail = SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
    if detail.appointment.status not in COLLECT_STATUSES:
        return False
    return any(desk.writable for desk in FinanceService().desks(actor=actor))


def receivable_today(*, actor: Any, practice_id: UUID, request: Any = None) -> Any:
    """ "A receber hoje" among the reception's counts (#319): the balance of the charges due today.

    Read by the finance service on the desks the actor reads (a reception without a readable desk
    has no card: ``visible`` hides it). Only the sum and the number of charges, never a patient.
    """
    from applications.med_patients.service_api import clinic_today
    from skeleton.system.slots import Highlight

    from .service_api import FinanceService

    summary = FinanceService().daily_summary(actor=actor, date=clinic_today(actor=actor))
    if not summary.open_due:
        return None
    return Highlight(
        label=gettext("A receber hoje"),
        value=_reais(summary.open_due_total),
        detail=ngettext("%(count)d conta em aberto", "%(count)d contas em aberto", summary.open_due)
        % {"count": summary.open_due},
        href_name="med_finance:desk",
    )


def payment_marks(*, actor: Any, ids: tuple[UUID, ...]) -> dict[UUID, Any]:
    """ "Falta pagar" on the rows of the reception (#462): the balance the patient left with, by appointment.

    A completed private appointment with no live charge shows what its item costs in the price list, when it
    has one. What someone other than the patient owes (#450) stays out, and nothing says it to who does not
    receive at a desk. Three reads, whatever the number of rows.
    """
    from django.db.models import F, Sum

    from applications.med_scheduling.service_api import RowMark, SchedulingService

    from .extension import third_party_origins
    from .models import Charge
    from .service_api import BILLABLE_STATUS, FinanceService, _prices_by_code

    if not any(desk.writable for desk in FinanceService().desks(actor=actor)):
        return {}
    live = _readable(actor, Charge).filter(appointment_id__in=ids).exclude(status=Charge.Status.CANCELLED)
    owed = dict(
        live.filter(status__in=(Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID))
        .exclude(origin_app__in=third_party_origins())
        .values_list("appointment_id")
        .annotate(balance=Sum(F("total") - F("paid_total")))
        .order_by()
    )
    charged = set(
        Charge.objects.filter(appointment_id__in=ids)
        .exclude(status=Charge.Status.CANCELLED)
        .values_list("appointment_id", flat=True)
    )
    scheduling = SchedulingService()
    unbilled = [
        row
        for first in range(0, len(ids), 50)
        for row in scheduling.appointments_by_id(actor=actor, appointment_ids=ids[first : first + 50])
        if row.sysid not in charged and row.status == BILLABLE_STATUS and row.payment_kind == "private"
    ]
    prices = _prices_by_code(actor) if unbilled else {}
    for row in unbilled:
        price = prices.get(row.billing_code)
        owed[row.sysid] = price.amount if price is not None else 0
    return {key: RowMark("payment", gettext("Falta pagar"), "danger", _reais(amount)) for key, amount in owed.items()}


def _reais(amount: int) -> str:
    from decimal import Decimal

    from django.utils.formats import number_format

    from skeleton.common.money import format_amount

    if not amount:
        return ""
    return f"R$ {number_format(Decimal(format_amount(amount, 'BRL')), 2, force_grouping=True)}"


def reads_any_desk(*, actor: Any, practice_id: UUID) -> bool:
    from .service_api import FinanceService

    return bool(FinanceService().desks(actor=actor))


def reads_a_desk(*, actor: Any, patient_id: UUID) -> bool:
    from .service_api import FinanceService

    return bool(FinanceService().desks(actor=actor))


def summary_context(*, actor: Any, patient_id: UUID, request: Any = None) -> dict[str, Any]:
    """What the patient still owes on the desks the actor reads, and the charges it is in (#136, #461).

    The three open charges the patient owes, newest first; with none, the last one settled, so the desk sees
    what was paid. A charge owed by a third party (a health plan) is not the patient's (#450) and stays out.
    """
    from applications.med_patients.service_api import PatientService

    from .extension import third_party_origins
    from .service_api import FinanceService

    # The panel loads in a request of its own (#311): the patient is read first, so one the actor does
    # not read answers NotFound, as one that does not exist (the core answers 404 for both).
    PatientService().summary(actor=actor, patient_id=patient_id)
    service = FinanceService()
    apart = third_party_origins()

    def charges(**filters: Any) -> list[Any]:
        rows = service.charges(actor=actor, patient_id=patient_id, page_size=20, **filters).items
        return [row for row in rows if row.origin_app not in apart]

    open_charges = charges(outstanding=True)
    return {
        "patient_id": patient_id,
        "balance": service.patient_balance(actor=actor, patient_id=patient_id),
        "charges": open_charges[:3] or charges(status="paid")[:1],
        "can_charge": any(desk.writable for desk in service.desks(actor=actor)),
    }


def _readable(actor: Any, model: type) -> Any:
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import authorized_queryset

    try:
        return authorized_queryset(model, user=actor, action="read")
    except PermissionDenied:
        return model.objects.none()


def timeline_provider(*, actor: Any, patient_id: UUID, before: datetime | None, limit: int) -> tuple[Any, ...]:
    from applications.med_patients.service_api import TimelineEntry

    from .models import Charge, Payment

    size = max(0, int(limit))
    charges = _readable(actor, Charge).filter(patient_id=patient_id, confirmed_at__isnull=False)
    payments = _readable(actor, Payment).filter(charge__patient_id=patient_id, status="registered")
    if before is not None:
        charges = charges.filter(confirmed_at__lte=before)
        payments = payments.filter(received_at__lte=before)
    entries = [
        TimelineEntry(
            at=row.confirmed_at,
            source="med_finance.finance",
            kind="charge",
            title=gettext("Conta emitida"),
            url_name="med_finance:charge",
            url_args=(str(row.pk),),
        )
        for row in charges.order_by("-confirmed_at", "-sysid").only("sysid", "confirmed_at")[:size]
    ] + [
        TimelineEntry(
            at=row.received_at,
            source="med_finance.finance",
            kind="payment",
            title=gettext("Pagamento recebido"),
            url_name="med_finance:charge",
            url_args=(str(row.charge_id),),
        )
        for row in payments.order_by("-received_at", "-sysid").only("sysid", "received_at", "charge_id")[:size]
    ]
    return tuple(sorted(entries, key=lambda entry: entry.at, reverse=True)[:size])


def data_provider(*, actor: Any, patient_id: UUID) -> tuple[tuple[str, str], ...]:
    """Code, date, total and status of each charge, and number and amount of each receipt the actor reads."""
    from skeleton.common.money import format_amount

    from .models import Charge, Receipt

    lines = []
    for row in _readable(actor, Charge).filter(patient_id=patient_id).order_by("created_at", "sysid")[:500]:
        lines.append(
            (
                gettext("Conta %(code)s") % {"code": row.code},
                f"{row.due_date:%Y-%m-%d} · {format_amount(row.total, 'BRL')} · {row.get_status_display()}",
            )
        )
    for row in _readable(actor, Receipt).filter(charge__patient_id=patient_id).order_by("issued_at", "sysid")[:500]:
        lines.append((gettext("Recibo %(number)s") % {"number": row.number}, format_amount(row.amount, "BRL")))
    return tuple(lines)


def retention_guard(*, patient_id: UUID) -> Any:
    """Veto deleting or anonymizing a patient with a charge or receipt from the last five years, and until when (#461)."""
    from applications.med_patients.service_api import RetentionHold

    from .models import Charge

    kept = timedelta(days=365 * RETENTION_YEARS + 2)
    newest = (
        Charge.objects.filter(patient_id=patient_id, created_at__gte=timezone.now() - kept)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if newest is None:
        return None
    return RetentionHold(
        gettext(
            "O paciente tem conta ou recibo dos últimos 5 anos: a guarda fiscal impede excluir ou anonimizar "
            "o cadastro."
        ),
        until=timezone.localtime(newest + kept).date() + timedelta(days=1),
    )


def type_prices(*, actor: Any) -> Any:
    """The active items of the default price list for the kinds of the agenda (#463); ``None`` with none readable."""
    from applications.med_scheduling.service_api import TypePrice, TypePrices

    from .service_api import FinanceService

    service = FinanceService()
    lists = service.price_lists(actor=actor)
    if not lists or not lists[0].is_default:
        return None
    items = service.price_items(actor=actor, active_only=False)
    return TypePrices(
        items=tuple(
            TypePrice(item.code, item.description, item.amount, item.revision, item.next_valid_from is not None)
            for item in items
            if item.is_active
        ),
        writable=lists[0].writable,
        taken=tuple(item.code for item in items),
    )


def save_type_price(
    *, actor: Any, code: str, label: str, amount: int, expected_revision: int | None, idempotency_key: str
) -> None:
    """Create the price item of a kind of the agenda, or give it a new price from today (#463).

    The finance service authorizes: who does not change the price list is refused there.
    """
    from skeleton.service_api import Conflict, InvalidInput

    from .service_api import FinanceService

    service = FinanceService()
    if expected_revision is None:
        service.add_price_item(
            actor=actor, code=code, description=label, amount=amount, idempotency_key=idempotency_key
        )
        return
    item = service.price_for(actor=actor, code=code)
    if item is None:
        raise Conflict("stale_revision")
    if item.next_valid_from is not None:
        raise InvalidInput(
            {
                "amount": [
                    gettext(
                        "Este preço já muda em %(day)s. Para mudar antes ou desfazer, use Financeiro, Tabela de preços."
                    )
                    % {"day": item.next_valid_from.strftime("%d/%m/%Y")}
                ]
            }
        )
    service.update_price_item(
        actor=actor, item_id=item.sysid, changes=(("amount", amount),), expected_revision=expected_revision
    )


def register() -> None:
    from applications.med_patients.service_api import (
        register_patient_data_provider,
        register_retention_guard,
        register_timeline_provider,
    )
    from applications.med_scheduling.service_api import TypePricing, register_row_marks, register_type_pricing
    from skeleton.system.slots import SlotContribution, contribute

    from .extension import ChargeOrigin, register_charge_origin

    # The price of a kind of the agenda, typed on the page of the kind (#463).
    register_type_pricing(TypePricing(code="med_finance.price_list", read=type_prices, save=save_type_price))

    register_charge_origin(ChargeOrigin("med_scheduling", gettext_lazy("Agenda")))
    # "Receber" on the appointment page and the reception board (slot of med_scheduling, #177): a POST
    # with CSRF to the finance app, which reauthorizes; the same order and label as before.
    contribute(
        SlotContribution(
            slot="med_scheduling.appointment_actions",
            name="med_finance.collect",
            owner_app="med_finance",
            label=gettext_lazy("Receber"),
            order=20,
            visible=collect_fits,
            url_name="med_finance:collect",
            method="post",
        )
    )
    # The tab and the "Resumo" panel of the patient page (slots of med_patients, #175), only for who reads a desk.
    contribute(
        SlotContribution(
            slot="med_patients.tabs",
            name="med_finance.account",
            owner_app="med_finance",
            label=gettext_lazy("Financeiro"),
            order=40,
            visible=reads_a_desk,
            url_name="med_finance:patient_section",
        )
    )
    contribute(
        SlotContribution(
            slot="med_patients.summary",
            name="med_finance.balance",
            owner_app="med_finance",
            label=gettext_lazy("Financeiro"),
            order=30,
            visible=reads_a_desk,
            context=summary_context,
            template="med_finance/_summary_panel.html",
            # Drawn after the page, in a request of its own (#311): the patient opens at once.
            deferred=True,
        )
    )
    # "A receber hoje" among the reception's counts (slot of med_scheduling, #319).
    contribute(
        SlotContribution(
            slot="med_scheduling.reception_highlights",
            name="med_finance.receivable_today",
            owner_app="med_finance",
            label=gettext_lazy("A receber hoje"),
            order=10,
            visible=reads_any_desk,
            context=receivable_today,
        )
    )
    # "Falta pagar" on who left without paying, in the reception's list (#462).
    register_row_marks("med_finance.payment", payment_marks)
    register_timeline_provider("med_finance.finance", timeline_provider)
    register_patient_data_provider("med_finance.finance", data_provider)
    register_retention_guard("med_finance.retention", retention_guard)


def unpriced_codes(*, actor: Any) -> tuple[tuple[str, str], ...]:
    """The billing codes of the agenda's active private appointment types still without a price (#242).

    Pairs (billing code, name of the type), one per code, in the agenda's order. The types are read
    by the scheduling service (no practice readable: no code); the prices by the default price
    list (none readable: every code is pending). It feeds the step "Preços" of the clinic setup.
    """
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.service_api import Forbidden, NotFound

    from .service_api import priced_codes

    try:
        kinds = SchedulingService().appointment_types(actor=actor)
    except (NotFound, Forbidden):
        return ()
    codes: dict[str, str] = {}
    for kind in kinds:
        if kind.payment_kind == "private" and kind.billing_code and kind.billing_code not in codes:
            codes[kind.billing_code] = kind.name
    priced = priced_codes(actor, tuple(codes)) if codes else frozenset()
    return tuple((code, name) for code, name in codes.items() if code not in priced)
