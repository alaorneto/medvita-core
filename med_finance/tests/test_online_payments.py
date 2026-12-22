"""Online payments (#413): an app registers and reverses, in system context, outside the cash session."""

from datetime import UTC, datetime, timedelta

import pytest

from skeleton.contrib.ledger.service_api import LedgerService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..models import CashDesk
from ..service_api import ChargeItemInput, FinanceService
from .helpers import add_price, new_patient, prepare

# Any installed app other than the finance one stands for the app of online payments.
APP = "med_scheduling"
OTHER_APP = "med_patients"


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    return clinic


def charge_of(ready, key="c"):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        return (
            service()
            .create_charge(
                actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key=key
            )
            .charge
        )


def paid_at():
    return datetime.now(UTC) - timedelta(minutes=5)


def online(ready, charge, amount, key, **values):
    values.setdefault("method", "pix")
    values.setdefault("origin", APP)
    with ready.as_system() as actor:
        return service().register_online_payment(
            actor=actor, charge_id=charge.sysid, amount=amount, paid_at=paid_at(), idempotency_key=key, **values
        )


def balance(ready, key):
    with ready.as_user(ready.a.admin) as actor:
        return (
            LedgerService()
            .balance(actor=actor, as_of=(datetime.now(UTC) + timedelta(days=1)).date(), account_key=key)
            .balance
        )


def test_registers_with_the_desk_closed_and_posts_the_fee(ready, monkeypatch):
    charge = charge_of(ready)
    published = []
    from skeleton.service_api.events import EventService

    original = EventService.publish
    monkeypatch.setattr(
        EventService, "publish", lambda self, **kw: published.append(kw["event_type"]) or original(self, **kw)
    )
    payment = online(ready, charge, 25000, "mp-1", fee=248, authorization_code="A1")
    again = online(ready, charge, 25000, "mp-1", fee=248, authorization_code="A1")
    assert again.sysid == payment.sysid
    assert (payment.session_id, payment.received_by_id, payment.origin, payment.fee) == (None, None, APP, 248)
    with ready.as_user(ready.a.reception) as actor:
        detail = service().charge(actor=actor, charge_id=charge.sysid).charge
        (title,) = LedgerService().titles_for_source(
            actor=actor, table_key="med_finance.charge", record_id=charge.sysid
        )
        assert service().desks(actor=actor)[0].online is True
    assert (detail.status, detail.paid_total) == ("paid", 25000)
    assert title.status == "settled"
    assert balance(ready, "med_finance.online") == 25000 - 248
    assert balance(ready, "med_finance.payment_fees") == 248
    assert published.count("med_finance.payment_registered") == 1 and published.count("med_finance.charge_paid") == 1
    today = ready.today()
    with ready.as_user(ready.a.reception) as actor:
        summary = service().daily_summary(actor=actor, date=today)
    assert {(item.method, item.amount) for item in summary.by_method} == {("pix", 25000)}


def test_partial_and_validation(ready, subtests):
    charge = charge_of(ready)
    online(ready, charge, 10000, "p1", method="credit_card", installments=3)
    cases = {
        "above the balance": {"amount": 20000},
        "cash is not online": {"method": "cash"},
        "installments on pix": {"installments": 2},
        "fee equal to the amount": {"amount": 1000, "fee": 1000},
        "the finance app as origin": {"origin": "med_finance"},
        "unknown origin": {"origin": "nope"},
    }
    for name, values in cases.items():
        amount = values.pop("amount", 1000)
        with subtests.test(name), pytest.raises(InvalidInput):
            online(ready, charge, amount, f"bad-{name}", **values)
    with subtests.test("naive date"), ready.as_system() as actor, pytest.raises(InvalidInput):
        service().register_online_payment(
            actor=actor,
            origin=APP,
            charge_id=charge.sysid,
            method="pix",
            amount=1000,
            paid_at=datetime.now(),
            idempotency_key="naive",
        )
    with ready.as_user(ready.a.reception) as actor:
        assert service().charge(actor=actor, charge_id=charge.sysid).charge.status == "partially_paid"


def test_a_person_never_calls_it(ready):
    charge = charge_of(ready)
    with ready.as_user(ready.a.admin) as actor, pytest.raises(Forbidden):
        service().register_online_payment(
            actor=actor,
            origin=APP,
            charge_id=charge.sysid,
            method="pix",
            amount=1000,
            paid_at=paid_at(),
            idempotency_key="person",
        )
    payment = online(ready, charge, 1000, "p1")
    with ready.as_user(ready.a.admin) as actor, pytest.raises(Forbidden):
        service().reverse_online_payment(actor=actor, origin=APP, payment_id=payment.sysid, reason="x")


def test_other_organization_and_cancelled_charge(ready):
    charge = charge_of(ready)
    with ready.as_system(ready.b.organization) as actor, pytest.raises(NotFound):
        service().register_online_payment(
            actor=actor,
            origin=APP,
            charge_id=charge.sysid,
            method="pix",
            amount=1000,
            paid_at=paid_at(),
            idempotency_key="b",
        )
    with ready.as_user(ready.a.reception) as actor:
        service().cancel_charge(
            actor=actor, charge_id=charge.sysid, reason="Desistência", expected_revision=charge.revision
        )
    with pytest.raises(Conflict) as error:
        online(ready, charge, 1000, "after")
    assert error.value.code == "not_open"


def test_reverse_by_its_app_reopens_and_voids_the_receipt(ready):
    charge = charge_of(ready)
    payment = online(ready, charge, 25000, "p1", fee=500)
    with ready.as_user(ready.a.reception) as actor:
        receipt = service().issue_receipt(actor=actor, payment_id=payment.sysid, idempotency_key="r1")
    with ready.as_system() as actor, pytest.raises(NotFound):
        service().reverse_online_payment(actor=actor, origin=OTHER_APP, payment_id=payment.sysid, reason="x")
    with ready.as_system() as actor:
        reversed_payment = service().reverse_online_payment(
            actor=actor, origin=APP, payment_id=payment.sysid, reason="Devolvido pelo MED"
        )
        again = service().reverse_online_payment(actor=actor, origin=APP, payment_id=payment.sysid, reason="x")
    assert reversed_payment.status == again.status == "reversed"
    assert again.reverse_reason == "Devolvido pelo MED"
    with ready.as_user(ready.a.reception) as actor:
        detail = service().charge(actor=actor, charge_id=charge.sysid).charge
        assert service().receipt(actor=actor, receipt_id=receipt.sysid).voided is True
    assert (detail.status, detail.paid_total) == ("open", 0)
    assert balance(ready, "med_finance.online") == 0
    assert balance(ready, "med_finance.payment_fees") == 0


def test_a_desk_payment_is_not_reversed_online(ready):
    charge = charge_of(ready)
    with ready.as_user(ready.a.reception) as actor:
        service().open_session(actor=actor, opening_amount=0, idempotency_key="open")
        current = service().charge(actor=actor, charge_id=charge.sysid).charge
        payment = service().register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method="pix",
            amount=1000,
            expected_revision=current.revision,
            idempotency_key="desk",
            issue_receipt=False,
        )
    with ready.as_system() as actor, pytest.raises(NotFound):
        service().reverse_online_payment(actor=actor, origin=APP, payment_id=payment.sysid, reason="x")


def test_an_older_desk_is_enabled_once(ready):
    charge = charge_of(ready)
    with ready.as_system() as _none:
        desk = CashDesk.objects.get(is_default=True)
        accounts = {name: value for name, value in desk.payment_accounts.items() if name != "online"}
        CashDesk.objects.filter(pk=desk.pk).update(payment_accounts=accounts)
    with pytest.raises(Conflict) as error:
        online(ready, charge, 1000, "before")
    assert error.value.code == "online_not_enabled"
    with ready.as_user(ready.a.reception) as actor, pytest.raises(Forbidden):
        service().enable_online_payments(actor=actor, desk_id=desk.pk)
    with ready.as_user(ready.a.admin) as actor:
        assert service().enable_online_payments(actor=actor, desk_id=desk.pk).online is True
        assert service().enable_online_payments(actor=actor, desk_id=desk.pk).online is True
    assert online(ready, charge, 1000, "after").amount == 1000
