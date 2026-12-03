"""The desk checked by method, the change of a cash payment, the reversal in one step and the cancelled charge (#214)."""

from __future__ import annotations

import html as markup

import pytest
from django.utils import timezone

from skeleton.contrib.ledger.service_api import LedgerService
from skeleton.service_api import Conflict, InvalidInput

from ..service_api import ChargeItemInput, FinanceService
from ..templatetags.med_finance_format import brl
from .helpers import new_patient
from .test_views import assert_safe, client_for, ready, url

__all__ = ["ready"]


def service():
    return FinanceService()


def text(response):
    return markup.unescape(response.content.decode()).replace(" ", " ")


def charge_of(ready, key, amount=35000, *, patient=None):
    patient = patient or new_patient(ready, full_name="Maria Conferência")
    with ready.as_user(ready.a.reception) as actor:
        return (
            service()
            .create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(description="Consulta", unit_amount=amount),),
                idempotency_key=key,
            )
            .charge
        )


def open_desk(ready, amount=15000):
    with ready.as_user(ready.a.reception) as actor:
        return service().open_session(actor=actor, opening_amount=amount, idempotency_key="open")


def pay(ready, charge, method, amount, key, **values):
    with ready.as_user(ready.a.reception) as actor:
        current = service().charge(actor=actor, charge_id=charge.sysid).charge
        return service().register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method=method,
            amount=amount,
            expected_revision=current.revision,
            idempotency_key=key,
            **values,
        )


# ------------------------------------------------------------------------------------ the check by method


def test_the_closing_records_expected_informed_and_difference_of_each_method(ready):
    session = open_desk(ready)
    pay(ready, charge_of(ready, "a"), "cash", 10000, "a1", issue_receipt=False)
    pay(ready, charge_of(ready, "b"), "pix", 20000, "b1", issue_receipt=False)
    pay(ready, charge_of(ready, "c"), "credit_card", 15000, "c1", issue_receipt=False)
    reversed_pix = pay(ready, charge_of(ready, "d"), "pix", 5000, "d1", issue_receipt=False)
    with ready.as_user(ready.a.reception) as actor:
        service().reverse_payment(
            actor=actor, payment_id=reversed_pix.sysid, reason="Pix devolvido", expected_revision=reversed_pix.revision
        )
        check = service().closing_check(
            actor=actor, session_id=session.sysid, counted_amount=24500, counted_by_method=(("pix", 20000),)
        )
        assert {(row.method, row.expected, row.counted, row.difference) for row in check.conference} == {
            ("cash", 25000, 24500, -500),
            ("pix", 20000, 20000, 0),
            ("credit_card", 15000, None, None),
        }
        assert service().current_session(actor=actor).status == "open"  # The check closes nothing.
        closed = service().close_session(
            actor=actor,
            session_id=session.sysid,
            counted_amount=24500,
            counted_by_method=(("pix", 20000), ("credit_card", 14000)),
            expected_revision=session.revision,
        )
    assert [(row.method, row.expected, row.counted, row.difference) for row in closed.conference] == [
        ("cash", 25000, 24500, -500),
        ("pix", 20000, 20000, 0),
        ("credit_card", 15000, 14000, -1000),
    ]
    assert (closed.expected_amount, closed.counted_amount, closed.difference) == (25000, 24500, -500)


def test_a_wrong_amount_by_method_is_refused_and_nothing_closes(ready, subtests):
    session = open_desk(ready)
    cases = {
        "cash among the others": (("cash", 100),),
        "unknown method": (("barter", 100),),
        "repeated": (("pix", 100), ("pix", 200)),
        "negative": (("pix", -1),),
        "not an integer": (("pix", "100"),),
        "not pairs": ("pix",),
    }
    with ready.as_user(ready.a.reception) as actor:
        for name, counted in cases.items():
            with subtests.test(name), pytest.raises(InvalidInput):
                service().close_session(
                    actor=actor,
                    session_id=session.sysid,
                    counted_amount=15000,
                    counted_by_method=counted,
                    expected_revision=session.revision,
                )
        assert service().current_session(actor=actor).status == "open"


def test_the_close_page_checks_each_method_warns_of_open_charges_and_repeats_the_note(ready):
    from django.urls import reverse

    session = open_desk(ready)
    pay(ready, charge_of(ready, "cash", 10000), "cash", 10000, "p-cash", issue_receipt=False)
    pay(ready, charge_of(ready, "pix", 20000), "pix", 20000, "p-pix", issue_receipt=False)
    charge_of(ready, "open-1")
    charge_of(ready, "open-2")
    client = client_for(ready.a.finance)
    desk = assert_safe(client.get(url(ready, "desk")))
    assert "Fundo de troco" in desk and "Dinheiro na gaveta" not in desk
    # #239: the closing is a page of its own, opened from the desk.
    closing = assert_safe(client.get(url(ready, "session_close", session.sysid)))
    for label in ("Pix informado", "Cartão de débito informado", "Cartão de crédito informado"):
        assert label in closing and label not in desk
    sent = {
        "counted_amount": "245,00",
        "counted_pix": "190,00",
        "counted_debit_card": "",
        "counted_credit_card": "",
        "note": "Faltou troco de cinco",
        "revision": session.revision,
    }
    asked = client.post(url(ready, "session_close", session.sysid), sent)
    page = text(asked)
    assert asked.status_code == 200 and "Conferência por forma de pagamento" in page
    cash_row = page.split("Dinheiro</th>", 1)[1].split("</tr>", 1)[0]
    assert all(value in cash_row for value in ("R$ 250,00", "R$ 245,00", "-R$ 5,00"))
    pix_row = page.split("Pix</th>", 1)[1].split("</tr>", 1)[0]
    assert all(value in pix_row for value in ("R$ 200,00", "R$ 190,00", "-R$ 10,00"))
    assert "Há 2 contas deste caixa em aberto até hoje." in page and "Faltou troco de cinco" in page
    # #214: "Fechar o caixa" and a way back that is not a second "Cancelar".
    assert ">Voltar ao caixa</a>" in page and ">Cancelar</a>" not in page
    with ready.as_user(ready.a.finance) as finance:
        assert service().current_session(actor=finance).status == "open"
    closed = client.post(url(ready, "session_close", session.sysid), {**sent, "confirmed": "1"})
    assert closed.status_code == 302
    report = text(client.get(reverse("med_finance:session", args=(ready.org_a.pk, session.sysid))))
    assert "Conferência do fechamento" in report and "Não conferido" not in report.split("Pix</th>", 1)[1][:200]
    with ready.as_user(ready.a.finance) as finance:
        (current,) = service().sessions(actor=finance).items
    assert [(row.method, row.counted) for row in current.conference] == [("cash", 24500), ("pix", 19000)]


def test_a_session_closed_before_the_check_still_reads(ready):
    """A session closed without the methods (as before 0.5.0) shows its cash line and nothing else."""
    from ..models import CashSession

    session = open_desk(ready)
    with ready.as_user(ready.a.reception) as actor:
        service().close_session(
            actor=actor, session_id=session.sysid, counted_amount=15000, expected_revision=session.revision
        )
        row = CashSession.objects.get(pk=session.sysid)
        assert (row.expected_by_method, row.counted_by_method) == ({}, {})
        (closed,) = service().sessions(actor=actor).items
    assert [(item.method, item.expected, item.counted) for item in closed.conference] == [("cash", 15000, 15000)]
    page = assert_safe(client_for(ready.a.reception).get(url(ready, "session", session.sysid)))
    assert "Conferência do fechamento" in page


# ------------------------------------------------------------------------------------ the change


def test_cash_handed_over_above_the_bill_records_the_bill_and_gives_the_change(ready):
    session = open_desk(ready, amount=0)
    charge = charge_of(ready, "change")
    payment = pay(ready, charge, "cash", 35000, "c1", tendered_amount=40000)
    assert (payment.amount, payment.tendered_amount, payment.change) == (35000, 40000, 5000)
    with ready.as_user(ready.a.reception) as actor:
        detail = service().charge(actor=actor, charge_id=charge.sysid).charge
        (receipt,) = service().receipts(actor=actor, charge_id=charge.sysid).items
        report = service().session_report(actor=actor, session_id=session.sysid)
        (title,) = LedgerService().titles_for_source(
            actor=actor, table_key="med_finance.charge", record_id=charge.sysid
        )
        (settlement,) = LedgerService().settlements(actor=actor, title_id=title.sysid)
    assert (detail.status, detail.paid_total) == ("paid", 35000)
    assert receipt.amount == 35000 and settlement.amount == 35000 and report.expected_cash == 35000


def test_change_outside_cash_or_below_the_amount_is_refused(ready, subtests):
    open_desk(ready)
    charge = charge_of(ready, "refused")
    cases = {
        "pix": ("pix", 35000, 40000),
        "credit card": ("credit_card", 35000, 40000),
        "less than the amount": ("cash", 35000, 30000),
        "zero": ("cash", 35000, 0),
    }
    for name, (method, amount, tendered) in cases.items():
        with subtests.test(name), pytest.raises(InvalidInput) as error:
            pay(ready, charge, method, amount, f"bad-{name}", tendered_amount=tendered)
        assert "tendered_amount" in error.value.errors
    with ready.as_user(ready.a.reception) as actor:
        assert service().payments(actor=actor, charge_id=charge.sysid) == ()


def test_the_page_receives_the_bill_and_says_the_change(ready):
    open_desk(ready)
    charge = charge_of(ready, "page-change")
    client = client_for(ready.a.reception)
    data = {
        "method": "cash",
        "amount": "350,00",
        "tendered_amount": "400,00",
        "revision": charge.revision,
        "idempotency_key": "page-change",
    }
    done = client.post(url(ready, "charge_action", charge.sysid, "pay"), data, follow=True)
    page = text(done)
    assert done.status_code == 200 and "Entregue R$ 400,00: troco de R$ 50,00." in page
    charge_page = text(client.get(url(ready, "charge", charge.sysid)))
    assert "entregue R$ 400,00, troco R$ 50,00" in charge_page
    refused = client.post(
        url(ready, "charge_action", charge_of(ready, "page-pix").sysid, "pay"),
        {**data, "method": "pix", "idempotency_key": "page-pix", "revision": 1},
    )
    assert refused.status_code == 400 and "Só o pagamento em dinheiro tem troco." in text(refused)


# ------------------------------------------------------------------------------------ the reversal in one step


def test_the_reversal_voids_the_receipt_and_reverses_in_one_step(ready, monkeypatch):
    from skeleton.service_api.events import EventService

    open_desk(ready)
    charge = charge_of(ready, "one-step")
    payment = pay(ready, charge, "pix", 35000, "p1")
    published = []
    original = EventService.publish
    monkeypatch.setattr(
        EventService, "publish", lambda self, **kw: published.append(kw["event_type"]) or original(self, **kw)
    )
    with ready.as_user(ready.a.reception) as actor:
        done = service().reverse_payment(
            actor=actor,
            payment_id=payment.sysid,
            reason="Cobrado em duplicidade",
            expected_revision=payment.revision,
            void_receipt=True,
        )
        (receipt,) = service().receipts(actor=actor, charge_id=charge.sysid).items
        detail = service().charge(actor=actor, charge_id=charge.sysid).charge
        assert service().verify_receipt(actor=actor, receipt_id=receipt.sysid)
    assert (done.status, done.reverse_reason) == ("reversed", "Cobrado em duplicidade")
    assert (receipt.voided, receipt.void_reason) == (True, "Cobrado em duplicidade")
    assert (detail.status, detail.paid_total) == ("open", 0)
    assert published == ["med_finance.receipt_voided", "med_finance.payment_reversed"]


def test_a_reversal_without_a_reason_changes_nothing(ready):
    open_desk(ready)
    charge = charge_of(ready, "no-reason")
    payment = pay(ready, charge, "pix", 35000, "p1")
    with ready.as_user(ready.a.reception) as actor:
        for reason in ("", "   "):
            with pytest.raises(InvalidInput):
                service().reverse_payment(
                    actor=actor,
                    payment_id=payment.sysid,
                    reason=reason,
                    expected_revision=payment.revision,
                    void_receipt=True,
                )
        with pytest.raises(Conflict) as error:  # Without voiding, the live receipt still holds it back.
            service().reverse_payment(
                actor=actor, payment_id=payment.sysid, reason="x", expected_revision=payment.revision
            )
        assert error.value.code == "receipt_not_voided"
        (receipt,) = service().receipts(actor=actor, charge_id=charge.sysid).items
        (current,) = service().payments(actor=actor, charge_id=charge.sysid)
        detail = service().charge(actor=actor, charge_id=charge.sysid).charge
    assert not receipt.voided and current.status == "registered" and detail.status == "paid"


def test_the_charge_page_reverses_from_the_payment_line(ready):
    open_desk(ready)
    charge = charge_of(ready, "page-reverse")
    payment = pay(ready, charge, "pix", 35000, "p1")
    client = client_for(ready.a.reception)
    charge_page = text(client.get(url(ready, "charge", charge.sysid)))
    reverse_url = url(ready, "payment_reverse", payment.sysid) + f"?charge={charge.sysid}"
    assert reverse_url in charge_page and "anule antes o recibo" not in charge_page
    asked = text(client.get(reverse_url))
    with ready.as_user(ready.a.reception) as actor:
        (receipt,) = service().receipts(actor=actor, charge_id=charge.sysid).items
    assert f"O recibo {receipt.number} é anulado" in asked and charge.code in asked and "Maria Conferência" in asked
    assert ">Voltar</a>" in asked and ">Cancelar</a>" not in asked
    target = url(ready, "payment_reverse", payment.sysid)
    refused = client.post(target, {"reason": "", "revision": payment.revision, "charge": charge.sysid})
    assert refused.status_code == 400
    with ready.as_user(ready.a.reception) as actor:
        assert service().charge(actor=actor, charge_id=charge.sysid).charge.status == "paid"
    done = client.post(target, {"reason": "Pix em duplicidade", "revision": payment.revision, "charge": charge.sysid})
    assert done.status_code == 302 and done["Location"] == url(ready, "charge", charge.sysid)
    with ready.as_user(ready.a.reception) as actor:
        detail = service().charge(actor=actor, charge_id=charge.sysid).charge
        (receipt,) = service().receipts(actor=actor, charge_id=charge.sysid).items
    assert detail.status == "open" and receipt.voided


# ------------------------------------------------------------------------------------ the cancelled charge


def test_the_cancelled_charge_says_why_who_and_when(ready):
    charge = charge_of(ready, "cancel")
    client = client_for(ready.a.finance)
    cancel = url(ready, "charge_action", charge.sysid, "cancel")
    asked = text(client.get(cancel))
    assert ">Cancelar a conta</button>" in asked and ">Voltar</a>" in asked and ">Cancelar</a>" not in asked
    done = client.post(cancel, {"reason": "Conta em duplicidade", "revision": charge.revision})
    assert done.status_code == 302
    with ready.as_user(ready.a.finance) as actor:
        detail = service().charge(actor=actor, charge_id=charge.sysid).charge
    assert (detail.status, detail.cancelled_by_id, detail.cancel_reason) == (
        "cancelled",
        ready.a.finance.pk,
        "Conta em duplicidade",
    )
    page = text(client.get(url(ready, "charge", charge.sysid)))
    block = page.split('id="charge-cancelled"', 1)[1].split("</dl>", 1)[0]
    when = timezone.localtime(detail.cancelled_at, ready.zone()).strftime("%d/%m/%Y")  # The clinic's day (#217).
    assert "Conta em duplicidade" in block and when in block and str(ready.a.finance.pk) in block
    assert brl(35000).replace(" ", " ") in page
