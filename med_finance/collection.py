"""Charging the patient and what the desk shows around it (#465), mixed into ``FinanceService``.

The counts of the receivables, the reminder of a charge and the receipt sent to the patient, what a
reversal does before it is confirmed, and the health plan appointments that never become a charge.
A notice goes through the patients app (``PatientService.send_notice``): it rechecks consent and
contact on every call and uses the channel the patient prefers. This app keeps only that a notice
left (``ChargeNotice``), never its text or the contact.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from django.utils import timezone
from django.utils.translation import gettext

from skeleton.service_api import (
    Conflict,
    Forbidden,
    InvalidInput,
    NotFound,
    as_utc,
    as_uuid,
    request_memo,
    service_method,
)

from . import common, extension
from .models import CashDesk, Charge, ChargeNotice, Payment, Receipt, ReceiptVoid

OUTSTANDING = (Charge.Status.OPEN, Charge.Status.PARTIALLY_PAID)
# The consent of the notices about the patient's own care and bills.
NOTICE_PURPOSE = "med_patients.contact"
# "Vencem em 7 dias" of the receivables.
SOON_DAYS = 7
# The private appointments read to find the ones without a charge.
SEEN_SCAN = 1000


# --------------------------------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class ChargeAppointmentInfo:
    """The appointment a charge came from, read through the scheduling service as the actor reads it (#213).

    The charge keeps only the appointment's ``sysid``. ``readable`` false: the actor does not read
    the schedule (or the agenda is off), and the rest is empty.
    """

    appointment_id: UUID
    readable: bool
    code: str = ""
    starts_at: datetime | None = None
    status: str = ""
    professional_id: UUID | None = None
    professional_name: str = ""
    professional_council: str = ""


@dataclass(frozen=True, slots=True)
class ChargesOverview:
    """The receivables of the desks the actor reads on ``date``: overdue, due in seven days and received this month.

    ``oldest_due`` is the due date of the oldest overdue charge; ``due_today`` counts the ones due on
    ``date``, among ``soon_count``. ``received`` is the net of the month (payments not reversed).
    """

    date: date
    overdue_total: int
    overdue_count: int
    oldest_due: date | None
    soon_total: int
    soon_count: int
    due_today: int
    received: int
    received_count: int


@dataclass(frozen=True, slots=True)
class ChargeNoticeInfo:
    """A notice sent to the patient about a charge, by a person here or by another app on its own.

    ``kind`` is ``reminder``, ``receipt`` or ``external`` (then ``label`` says what the app sent and
    ``sent_by_id`` is ``None``). Never the text nor the contact.
    """

    charge_id: UUID
    kind: str
    channel: str
    sent_at: datetime
    sent_by_id: UUID | None = None
    label: str = ""
    receipt_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class NoticeDraft:
    """What the patient would receive, and whether it can go: ``reason`` is empty or one of ``NOTICE_REASONS``.

    ``channel`` is the one the patient prefers; ``phone`` comes only when it is a call, which the
    person makes. ``text`` is written here, with nothing about health, and is never stored.
    """

    allowed: bool
    reason: str
    channel: str
    phone: str
    text: str


@dataclass(frozen=True, slots=True)
class ReversalCheck:
    """What reversing the payment does (#465), before it is confirmed; only what applies to this payment.

    ``receipt_number`` is the live receipt that would be voided; ``session_closed_on`` the day of the
    cash session that already closed and stays as it was. ``effects`` and ``follow_ups`` come from
    the apps that keep something of the payment (the invoice, the health receipt).
    """

    payment_id: UUID
    charge_id: UUID
    charge_code: str
    amount: int
    method: str
    received_at: datetime
    receipt_number: str
    session_closed_on: date | None
    effects: tuple[str, ...] = ()
    follow_ups: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class InsuredAppointment:
    """A completed appointment paid by a health plan: billed to the operator, never a charge here."""

    appointment_id: UUID
    code: str
    starts_at: datetime
    insurer_name: str
    plan_name: str
    professional_name: str
    billing_code: str


def _notice_info(row: ChargeNotice) -> ChargeNoticeInfo:
    return ChargeNoticeInfo(
        row.charge_id, row.kind, row.channel, as_utc(row.sent_at), row.sent_by_id, "", row.receipt_id
    )


def seen_appointments(
    actor: Any, *, patient_id: UUID | None = None, start: datetime | None = None, end: datetime | None = None
) -> tuple[Any, ...]:
    """The completed appointments of the schedules the actor reads, once per request; none with the agenda off."""
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.service_api import Unavailable

    def load() -> tuple[Any, ...]:
        found: list[Any] = []
        cursor = None
        try:
            while sum(item.payment_kind == "private" for item in found) < SEEN_SCAN:
                page = SchedulingService().appointments(
                    actor=actor,
                    patient_id=patient_id,
                    start=start,
                    end=end,
                    status="completed",
                    cursor=cursor,
                    page_size=100,
                )
                found += page.items
                cursor = page.next_cursor
                if not cursor:
                    break
        except Unavailable:
            return ()
        return tuple(found)

    key = (getattr(actor, "pk", None), patient_id, start, end)
    return request_memo("med_finance.seen_appointments", key, load)


def professional_names(actor: Any) -> dict[UUID, str]:
    """The names of the clinic's professionals, by id; none for who does not read them."""
    from applications.med_scheduling.service_api import SchedulingService

    try:
        found = SchedulingService().professionals(actor=actor, active_only=False)
    except (NotFound, Forbidden):
        return {}
    return {item.sysid: item.display_name for item in found}


def _reads_a_desk(actor: Any) -> None:
    from skeleton.access.policies import authorized_queryset

    if not authorized_queryset(CashDesk, user=actor, action="read").exists():
        raise NotFound()


def _clinic_name(actor: Any) -> str:
    from applications.med_scheduling.service_api import SchedulingService

    try:
        return SchedulingService().practice(actor=actor).name
    except (NotFound, Forbidden):
        return ""


def _greeting(actor: Any, contact: Any) -> str:
    name, clinic = contact.first_name, _clinic_name(actor)
    if name and clinic:
        return gettext("Olá, %(name)s. Esta mensagem é de %(clinic)s.") % {"name": name, "clinic": clinic}
    if clinic:
        return gettext("Olá. Esta mensagem é de %(clinic)s.") % {"clinic": clinic}
    return gettext("Olá, %(name)s.") % {"name": name} if name else gettext("Olá.")


def _reais(amount: int) -> str:
    from .templatetags.med_finance_format import brl

    return brl(amount).replace("\u00a0", " ")


def _short_day(day: date) -> str:
    return f"{day:%d/%m/%Y}"


def _contact(actor: Any, patient_id: UUID) -> Any:
    from applications.med_patients.service_api import PatientService

    return PatientService().contact_for(actor=actor, patient_id=patient_id, purpose=NOTICE_PURPOSE)


def _notice_draft(contact: Any, text: str) -> NoticeDraft:
    call = contact.allowed and contact.channel == "phone"
    return NoticeDraft(
        contact.allowed and not call,
        "phone" if call else contact.reason,
        contact.channel,
        contact.phone if call else "",
        text,
    )


def _live_link(actor: Any, charge: Charge) -> extension.PaymentLink | None:
    """The first live payment link an app gives of the charge, only an ``https://`` address."""
    for link in extension.provided("link", actor=actor, charge_id=charge.pk):
        if isinstance(link, extension.PaymentLink) and str(link.url).startswith("https://"):
            if link.expires_at is None or link.expires_at > timezone.now():
                return link
    return None


def _reminder_text(actor: Any, charge: Charge, contact: Any) -> str:
    from .service_api import _today, _uncollected, _zone

    values = {
        "code": charge.code,
        "amount": _reais(_uncollected(charge)),
        "day": _short_day(charge.due_date),
    }
    today = _today(actor)
    if charge.due_date < today:
        body = gettext("Falta pagar %(amount)s da conta %(code)s, que venceu em %(day)s.") % values
    elif charge.due_date == today:
        body = gettext("Falta pagar %(amount)s da conta %(code)s, que vence hoje.") % values
    else:
        body = gettext("Falta pagar %(amount)s da conta %(code)s, que vence em %(day)s.") % values
    parts = [_greeting(actor, contact), body]
    link = _live_link(actor, charge)
    if link is not None:
        if link.expires_at is not None:
            until = timezone.localtime(link.expires_at, _zone(actor))
            parts.append(
                gettext("Pague por este link, que vale até %(until)s: %(url)s")
                % {"until": f"{until:%d/%m %H:%M}", "url": link.url}
            )
        else:
            parts.append(gettext("Pague por este link: %(url)s") % {"url": link.url})
    parts.append(gettext("Se você já pagou, desconsidere este aviso."))
    return "\n\n".join(parts)


def _receipt_text(actor: Any, receipt: Receipt, contact: Any) -> str:
    from .service_api import _zone
    from .templatetags.med_finance_format import finance_label

    issued = timezone.localtime(receipt.issued_at, _zone(actor))
    body = gettext(
        "Recebemos %(amount)s em %(day)s (%(method)s). Recibo %(number)s, código de verificação %(digest)s."
    ) % {
        "amount": _reais(receipt.amount),
        "day": _short_day(issued.date()),
        "method": finance_label(receipt.method, "method"),
        "number": receipt.number,
        "digest": receipt.seal_digest[:16],
    }
    return "\n\n".join((_greeting(actor, contact), body, gettext("Este recibo não substitui a nota fiscal.")))


def _send(actor: Any, charge: Charge, *, sysid: UUID, kind: str, text: str, receipt: Receipt | None = None) -> Any:
    """Queue the notice with the patients app and record that it left, both or neither."""
    from applications.med_patients.service_api import PatientService
    from skeleton.access.policies import require_parent_action

    contact = _contact(actor, charge.patient_id)
    if contact.allowed and contact.channel == "phone":
        raise Conflict("cannot_notify", "phone")
    require_parent_action(ChargeNotice, charge, user=actor, action="create")
    sent = PatientService().send_notice(
        actor=actor,
        patient_id=charge.patient_id,
        purpose=NOTICE_PURPOSE,
        text=text,
        idempotency_key=f"med_finance:{kind}:{sysid}",
    )
    if not sent.queued:
        raise Conflict("cannot_notify", sent.reason)
    row = ChargeNotice(
        sysid=sysid,
        organization_id=charge.organization_id,
        charge=charge,
        kind=kind,
        receipt=receipt,
        channel=contact.channel,
        sent_at=timezone.now(),
        sent_by_id=actor.pk,
    )
    row.save()
    return row


class CollectionService:
    """The methods of ``FinanceService`` about charging the patient (docs/service-api.md)."""

    @service_method(read_only=True, since="0.32.0")
    def charges_overview(self, *, actor: Any) -> ChargesOverview:
        """What is overdue, what falls due in seven days and what came in this month (#465).

        Of the desks the actor reads, on the clinic's day; two aggregated queries, however many charges.
        Autorização: leitura de cada caixa.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from django.db.models import Count, Min, Q, Sum

        from skeleton.access.policies import authorized_queryset

        from .service_api import _today, _zone, uncollected_sql

        day = _today(actor)
        overdue, soon = Q(due_date__lt=day), Q(due_date__gte=day, due_date__lte=day + timedelta(days=SOON_DAYS))
        balance = uncollected_sql()
        found = (
            authorized_queryset(Charge, user=actor, action="read")
            .filter(status__in=OUTSTANDING)
            .aggregate(
                overdue_total=Sum(balance, filter=overdue),
                overdue_count=Count("sysid", filter=overdue),
                oldest=Min("due_date", filter=overdue),
                soon_total=Sum(balance, filter=soon),
                soon_count=Count("sysid", filter=soon),
                today=Count("sysid", filter=Q(due_date=day)),
            )
        )
        month = datetime.combine(day.replace(day=1), time(0), tzinfo=_zone(actor))
        received = (
            authorized_queryset(Payment, user=actor, action="read")
            .filter(status=Payment.Status.REGISTERED, received_at__gte=month)
            .aggregate(total=Sum("amount"), count=Count("sysid"))
        )
        return ChargesOverview(
            day,
            int(found["overdue_total"] or 0),
            found["overdue_count"],
            found["oldest"],
            int(found["soon_total"] or 0),
            found["soon_count"],
            found["today"],
            int(received["total"] or 0),
            received["count"],
        )

    @service_method(read_only=True, since="0.32.0")
    def charge_notices(self, *, actor: Any, charge_ids: tuple[UUID, ...]) -> tuple[ChargeNoticeInfo, ...]:
        """The notices already sent about up to 50 charges, newest first (#465).

        The ones sent here and the ones other apps say they sent on their own
        (``register_charge_notices``). A charge the actor does not read is left out.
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
        rows = authorized_queryset(ChargeNotice, user=actor, action="read").filter(charge_id__in=wanted)
        notices = [_notice_info(row) for row in rows.order_by("-sent_at", "-sysid")[:500]]
        if extension.has_providers("notices"):
            readable = frozenset(
                authorized_queryset(Charge, user=actor, action="read")
                .filter(pk__in=wanted)
                .values_list("pk", flat=True)
            )
            for answer in extension.provided("notices", actor=actor, charge_ids=tuple(sorted(readable))):
                notices += [
                    ChargeNoticeInfo(
                        item.charge_id, "external", item.channel, as_utc(item.sent_at), None, str(item.label)
                    )
                    for item in answer
                    if isinstance(item, extension.SentNotice) and item.charge_id in readable
                ]
        return tuple(sorted(notices, key=lambda item: item.sent_at, reverse=True))

    @service_method(read_only=True, since="0.32.0")
    def reminder_draft(self, *, actor: Any, charge_id: UUID) -> NoticeDraft:
        """What "Cobrar" would send the patient of an open charge, and whether it can go (#465).

        The text has the amount, the charge's number, the due date and the live payment link an app
        gives (``register_payment_link``); never the item, the appointment or anything about health.
        Autorização: alteração no caixa da conta e leitura do cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("not_open") sem saldo a receber; Conflict("third_party")
        para conta que outra pessoa deve (a operadora de um convênio).
        Efeitos: nenhum.
        """
        charge = self._remindable(actor, charge_id)
        contact = _contact(actor, charge.patient_id)
        return _notice_draft(contact, _reminder_text(actor, charge, contact))

    @service_method(read_only=False, since="0.32.0")
    def send_reminder(
        self, *, actor: Any, charge_id: UUID, expected_revision: int, idempotency_key: str
    ) -> ChargeNoticeInfo:
        """Send the reminder of ``reminder_draft`` on the channel the patient prefers (#465).

        Autorização: alteração no caixa da conta e leitura do cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("not_open"), Conflict("third_party"),
        Conflict("stale_revision") com a revisão da conta; Conflict("cannot_notify"), com o motivo em
        ``detail`` (``NOTICE_REASONS`` ou ``phone``, quando o paciente prefere ligação); Unavailable
        quando o envio falha.
        Efeitos: enfileira o aviso e grava que ele saiu, sem o texto nem o contato. A mesma chave
        devolve o já enviado, sem enviar de novo.
        """
        sysid = common.deterministic_id("reminder", actor, common.key(idempotency_key))
        existing = ChargeNotice.objects.filter(pk=sysid).first()
        if existing is not None:
            return _notice_info(existing)
        charge = self._remindable(actor, charge_id, lock=True)
        existing = ChargeNotice.objects.filter(pk=sysid).first()  # The other click, which held the lock.
        if existing is not None:
            return _notice_info(existing)
        common.check_revision(charge, expected_revision)
        text = _reminder_text(actor, charge, _contact(actor, charge.patient_id))
        return _notice_info(_send(actor, charge, sysid=sysid, kind=ChargeNotice.Kind.REMINDER, text=text))

    @staticmethod
    def _remindable(actor: Any, charge_id: object, *, lock: bool = False) -> Charge:
        charge = common.row(actor, Charge, charge_id, field="charge_id", write=True, lock=lock)
        if charge.status not in OUTSTANDING:
            raise Conflict("not_open", gettext("Só uma conta em aberto é cobrada."))
        if charge.origin_app in extension.third_party_origins():
            raise Conflict("third_party", gettext("Esta conta não é do paciente: ela é cobrada na operadora."))
        return charge

    @service_method(read_only=True, since="0.32.0")
    def receipt_draft(self, *, actor: Any, receipt_id: UUID) -> NoticeDraft:
        """What "Enviar o recibo" would send the patient, and whether it can go (#465).

        Autorização: alteração no caixa do recibo e leitura do cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("receipt_voided") para recibo anulado.
        Efeitos: nenhum.
        """
        receipt, charge = self._sendable(actor, receipt_id)
        contact = _contact(actor, charge.patient_id)
        return _notice_draft(contact, _receipt_text(actor, receipt, contact))

    @service_method(read_only=False, since="0.32.0")
    def send_receipt(self, *, actor: Any, receipt_id: UUID, idempotency_key: str) -> ChargeNoticeInfo:
        """Send the receipt's number, amount and verification code on the channel the patient prefers (#465).

        Autorização: alteração no caixa do recibo e leitura do cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("receipt_voided"); Conflict("cannot_notify"), com o motivo
        em ``detail``; Unavailable quando o envio falha.
        Efeitos: enfileira o aviso e grava que ele saiu, sem o texto nem o contato. A mesma chave
        devolve o já enviado.
        """
        sysid = common.deterministic_id("receipt-notice", actor, common.key(idempotency_key))
        receipt, charge = self._sendable(actor, receipt_id, lock=True)
        existing = ChargeNotice.objects.filter(pk=sysid).first()
        if existing is not None:
            return _notice_info(existing)
        text = _receipt_text(actor, receipt, _contact(actor, charge.patient_id))
        return _notice_info(
            _send(actor, charge, sysid=sysid, kind=ChargeNotice.Kind.RECEIPT, text=text, receipt=receipt)
        )

    @staticmethod
    def _sendable(actor: Any, receipt_id: object, *, lock: bool = False) -> tuple[Receipt, Charge]:
        receipt = common.row(actor, Receipt, receipt_id, field="receipt_id", write=False)
        charge = common.row(actor, Charge, receipt.charge_id, field="receipt_id", write=True, lock=lock)
        if ReceiptVoid.objects.filter(receipt=receipt).exists():
            raise Conflict("receipt_voided", gettext("O recibo foi anulado: não há o que enviar."))
        return receipt, charge

    @service_method(read_only=True, since="0.32.0")
    def reversal_check(self, *, actor: Any, payment_id: UUID) -> ReversalCheck:
        """What reversing this payment does, before ``reverse_payment`` (#465): only what applies to it.

        The live receipt that is voided with it, the day of its cash session when it already closed,
        and what the apps that keep something of the payment say (``register_payment_consequence``).
        Autorização: alteração no caixa da conta.
        Erros: NotFound; Forbidden; Conflict("reversed") para pagamento já estornado.
        Efeitos: nenhum.
        """
        from .service_api import _zone

        payment = common.row(actor, Payment, payment_id, field="payment_id", write=True)
        if payment.status != Payment.Status.REGISTERED:
            raise Conflict("reversed", gettext("O pagamento já foi estornado."))
        receipt = Receipt.objects.filter(payment=payment).first()
        live = receipt is not None and not ReceiptVoid.objects.filter(receipt=receipt).exists()
        session = payment.session
        closed_on = None
        if session is not None and session.closed_at is not None:
            closed_on = timezone.localtime(session.opened_at, _zone(actor)).date()
        effects: list[str] = []
        follow_ups: list[str] = []
        for answer in extension.provided("consequence", actor=actor, payment_id=payment.pk):
            if isinstance(answer, extension.PaymentConsequence):
                effects += [str(item) for item in answer.effects]
                follow_ups += [str(item) for item in answer.follow_ups]
        return ReversalCheck(
            payment.pk,
            payment.charge_id,
            payment.charge.code,
            payment.amount,
            payment.method,
            as_utc(payment.received_at),
            receipt.number if live else "",
            closed_on,
            tuple(effects),
            tuple(follow_ups),
        )

    @service_method(read_only=True, since="0.32.0")
    def day_appointments(self, *, actor: Any, date: date) -> tuple[ChargeAppointmentInfo, ...]:
        """The day's appointments as the origin of a charge says them, in one read (#465).

        For the list of who pays today: the time and the professional of each charge, without a read
        per charge. Up to 200, of the schedules the actor reads; the agenda off gives none.
        Autorização: leitura de um caixa e, de cada consulta, a da agenda dela.
        Erros: NotFound para quem não lê caixa nenhum.
        Efeitos: nenhum.
        """
        from applications.med_scheduling.service_api import SchedulingService
        from skeleton.service_api import Unavailable

        from .service_api import _zone

        _reads_a_desk(actor)
        start = datetime.combine(date, time(0), tzinfo=_zone(actor))
        found: list[Any] = []
        cursor = None
        try:
            while len(found) < 200:
                page = SchedulingService().appointments(
                    actor=actor, start=start, end=start + timedelta(days=1), cursor=cursor, page_size=100
                )
                found += page.items
                cursor = page.next_cursor
                if not cursor:
                    break
        except Unavailable:
            return ()
        names = professional_names(actor) if found else {}
        return tuple(
            ChargeAppointmentInfo(
                item.sysid,
                True,
                item.code,
                item.starts_at,
                item.status,
                item.professional_id,
                names.get(item.professional_id, ""),
            )
            for item in found
        )

    @service_method(read_only=True, since="0.32.0")
    def insured_appointments(
        self, *, actor: Any, patient_id: UUID | None = None, start: datetime, end: datetime | None = None
    ) -> tuple[InsuredAppointment, ...]:
        """The completed health plan appointments of a period, by operator and time (#465).

        They never become a charge here: they are billed to the operator. Read through the scheduling
        service (only the schedules the actor reads) and the patients app (the operator of the card).
        Never the patient nor the card number: the appointment's code finds it in the agenda.
        Autorização: leitura de um caixa e, de cada consulta, a da agenda dela.
        Erros: NotFound para quem não lê caixa nenhum; InvalidInput para datas sem fuso.
        Efeitos: nenhum.
        """
        from applications.med_patients.service_api import PatientService

        _reads_a_desk(actor)
        rows = self._insured(actor, patient_id=patient_id, start=start, end=end)
        cards = tuple(dict.fromkeys(item.coverage_id for item in rows if item.coverage_id is not None))
        operators: dict[UUID, Any] = {}
        for index in range(0, len(cards), 200):
            for item in PatientService().coverage_names(actor=actor, coverage_ids=cards[index : index + 200]):
                operators[item.sysid] = item
        names = professional_names(actor) if rows else {}
        found = []
        for item in rows:
            operator = operators.get(item.coverage_id)
            found.append(
                InsuredAppointment(
                    item.sysid,
                    item.code,
                    item.starts_at,
                    operator.insurer_name if operator else "",
                    operator.plan_name if operator else "",
                    names.get(item.professional_id, ""),
                    item.billing_code,
                )
            )
        return tuple(sorted(found, key=lambda item: (item.insurer_name.casefold(), item.starts_at, item.code)))

    @service_method(read_only=True, since="0.32.0")
    def insured_count(
        self, *, actor: Any, patient_id: UUID | None = None, start: datetime, end: datetime | None = None
    ) -> int:
        """How many appointments ``insured_appointments`` gives, without reading the operators (#465).

        Autorização: leitura de um caixa e, de cada consulta, a da agenda dela.
        Erros: os de ``insured_appointments``.
        Efeitos: nenhum.
        """
        _reads_a_desk(actor)
        return len(self._insured(actor, patient_id=patient_id, start=start, end=end))

    @staticmethod
    def _insured(actor: Any, *, patient_id: UUID | None, start: datetime, end: datetime | None) -> list[Any]:
        return [
            item
            for item in seen_appointments(actor, patient_id=patient_id, start=start, end=end)
            if item.payment_kind == "insurance"
        ]
