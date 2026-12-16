"""Accounts payable (#230-#234): the wallet, suppliers, bills, payments, installments, recurrences and reports."""

from datetime import UTC, date, datetime, time, timedelta
from unittest import mock

import pytest
from django.utils import timezone

from skeleton.contrib.ledger.service_api import LedgerService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..payables import add_months, split_installments
from ..service_api import FinanceService
from .helpers import prepare

CNPJ = "11222333000181"
RENT = "med_finance.expense_rent"
SUPPLIES = "med_finance.expense_supplies"


def service():
    return FinanceService()


def setup_payables(clinic, side):
    """The wallet written by the Financeiro only, as the setup step marks by default."""
    with clinic.as_user(side.admin, side.organization) as admin:
        return service().setup_payables(
            actor=admin, writer_group_ids=(side.groups["finance"],), idempotency_key="payables"
        )


def new_supplier(clinic, side=None, key="supplier", **values):
    side = side or clinic.a
    values.setdefault("name", "Imobiliária Central Ltda")
    with clinic.as_user(side.finance, side.organization) as actor:
        return service().add_supplier(actor=actor, idempotency_key=key, **values)


def new_bill(clinic, supplier, key="bill", side=None, **values):
    side = side or clinic.a
    values.setdefault("description", "Aluguel")
    values.setdefault("category", RENT)
    values.setdefault("amount", 300000)
    values.setdefault("due_date", timezone.localdate() + timedelta(days=5))
    with clinic.as_user(side.finance, side.organization) as actor:
        return service().create_bill(actor=actor, supplier_id=supplier.sysid, idempotency_key=key, **values)


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    for side in (clinic.a, clinic.b):
        setup_payables(clinic, side)
    return clinic


def test_helpers_split_and_move_months():
    assert split_installments(100000, 3) == [33333, 33333, 33334]
    assert sum(split_installments(99999, 7)) == 99999
    assert add_months(date(2026, 1, 31), 1, 31) == date(2026, 2, 28)
    assert add_months(date(2028, 1, 31), 1, 31) == date(2028, 2, 29)
    assert add_months(date(2026, 11, 30), 3, 31) == date(2027, 2, 28)


def test_setup_is_idempotent_and_only_the_finance_sees_the_wallet(ready):
    again = setup_payables(ready, ready.a)
    with ready.as_user(ready.a.admin) as admin:
        (wallet,) = service().wallets(actor=admin)
        assert again.sysid == wallet.sysid
        with pytest.raises(Conflict):
            service().setup_payables(actor=admin, idempotency_key="other")
        keys = {
            item.code: item.account_id for item in LedgerService().account_keys(actor=admin, book_id=wallet.book_id)
        }
    assert keys["med_finance.company_card"] and keys[RENT] and keys["med_finance.expense_other"]
    with ready.as_user(ready.a.finance) as actor:
        (seen,) = service().wallets(actor=actor)
        assert seen.sysid == wallet.sysid and seen.writable
    for person in (ready.a.reception, ready.a.doctor):
        with ready.as_user(person) as actor:
            assert service().wallets(actor=actor) == ()
    with ready.as_user(ready.b.finance, ready.org_b) as actor:
        (other,) = service().wallets(actor=actor)
        assert other.sysid != wallet.sysid


def test_setup_needs_an_access_manager(ready):
    with ready.as_user(ready.a.finance) as actor, pytest.raises(Forbidden):
        service().setup_payables(actor=actor, idempotency_key="payables")


def test_suppliers_validate_the_document_and_are_never_deleted(ready):
    supplier = new_supplier(ready, document="11.222.333/0001-81", phone="11 99999-0000")
    assert supplier.document == CNPJ and supplier.is_active
    assert new_supplier(ready, document=CNPJ).sysid == supplier.sysid
    with pytest.raises(InvalidInput) as wrong:
        new_supplier(ready, key="wrong", name="Outro", document="11222333000182")
    assert "document" in wrong.value.errors
    with pytest.raises(InvalidInput) as twice:
        new_supplier(ready, key="twice", name="Outro", document=CNPJ)
    assert "document" in twice.value.errors
    person = new_supplier(ready, key="person", name="Maria Diarista", document="529.982.247-25")
    with ready.as_user(ready.a.finance) as actor:
        off = service().update_supplier(
            actor=actor, supplier_id=person.sysid, changes=(("is_active", False),), expected_revision=person.revision
        )
        assert not off.is_active
        assert [item.sysid for item in service().suppliers(actor=actor, query="maria")] == [person.sysid]
        assert service().suppliers(actor=actor, active=True) == (supplier,)
        with pytest.raises(Conflict):
            service().update_supplier(
                actor=actor, supplier_id=person.sysid, changes=(("name", "X"),), expected_revision=person.revision
            )
    with pytest.raises(InvalidInput):
        new_bill(ready, off)
    with ready.as_user(ready.a.reception) as actor, pytest.raises((NotFound, Forbidden)):
        service().supplier(actor=actor, supplier_id=supplier.sysid)
    with ready.as_user(ready.b.finance, ready.org_b) as actor, pytest.raises((NotFound, Forbidden)):
        service().supplier(actor=actor, supplier_id=supplier.sysid)


def test_a_bill_is_a_payable_title_without_the_suppliers_name(ready):
    supplier = new_supplier(ready, document=CNPJ)
    (bill,) = new_bill(ready, supplier, barcode="23793381286000000012345678901234567890123456")
    assert bill.code == "P00000001" and bill.status == "open" and bill.balance == 300000
    assert new_bill(ready, supplier) == (bill,)
    with ready.as_user(ready.a.finance) as actor:
        (title,) = LedgerService().titles_for_source(actor=actor, table_key="med_finance.bill", record_id=bill.sysid)
    assert title.sysid == bill.ledger_title and title.direction == "payable" and title.amount == 300000
    assert title.party_ref == str(supplier.sysid) and title.party_kind == "med_finance.supplier"
    assert title.counterparty_name == "" and "Imobiliária" not in repr(title) and CNPJ not in repr(title)
    with ready.as_user(ready.a.reception) as actor, pytest.raises((NotFound, Forbidden)):
        service().bill(actor=actor, bill_id=bill.sysid)


def test_installments_split_the_total_month_by_month(ready):
    supplier = new_supplier(ready)
    due = date(2026, 1, 31)
    bills = new_bill(
        ready, supplier, description="Autoclave", category=SUPPLIES, amount=100000, due_date=due, installments=3
    )
    assert [item.amount for item in bills] == [33333, 33333, 33334]
    assert [item.due_date for item in bills] == [due, date(2026, 2, 28), date(2026, 3, 31)]
    assert [item.description for item in bills] == ["Autoclave (1/3)", "Autoclave (2/3)", "Autoclave (3/3)"]
    assert len({item.series for item in bills}) == 1 and bills[0].series is not None
    assert [(item.installment_number, item.installment_count) for item in bills] == [(1, 3), (2, 3), (3, 3)]
    with ready.as_user(ready.a.finance) as actor:
        page = service().bills(actor=actor, series=bills[0].series)
    assert [item.sysid for item in page.items] == [item.sysid for item in bills]
    with pytest.raises(InvalidInput):
        new_bill(ready, supplier, key="many", installments=121)


def test_pay_by_bank_with_interest_reverse_and_cancel(ready):
    supplier = new_supplier(ready)
    (bill,) = new_bill(ready, supplier, amount=100000)
    with ready.as_user(ready.a.finance) as actor:
        first = service().pay_bill(
            actor=actor,
            bill_id=bill.sysid,
            method="pix",
            amount=40000,
            interest_amount=1500,
            expected_revision=bill.revision,
            idempotency_key="pay-1",
        )
        assert first.outflow == 41500
        partial = service().bill(actor=actor, bill_id=bill.sysid).bill
        assert (partial.status, partial.paid_total, partial.balance) == ("partially_paid", 40000, 60000)
        with pytest.raises(InvalidInput):
            service().pay_bill(
                actor=actor,
                bill_id=bill.sysid,
                method="pix",
                amount=60001,
                expected_revision=partial.revision,
                idempotency_key="too-much",
            )
        with pytest.raises(Conflict):
            service().pay_bill(
                actor=actor, bill_id=bill.sysid, method="pix", amount=1, expected_revision=1, idempotency_key="stale"
            )
        with pytest.raises(Conflict) as paid:
            service().cancel_bill(actor=actor, bill_id=bill.sysid, reason="Erro", expected_revision=partial.revision)
        assert paid.value.code == "has_payments"
        settlement = LedgerService().settlements(actor=actor, title_id=bill.ledger_title)
        assert [(item.amount, item.interest) for item in settlement] == [(40000, 1500)]
        reversed_payment = service().reverse_bill_payment(
            actor=actor, payment_id=first.sysid, reason="Pix devolvido", expected_revision=first.revision
        )
        assert reversed_payment.status == "reversed"
        reopened = service().bill(actor=actor, bill_id=bill.sysid).bill
        assert (reopened.status, reopened.paid_total) == ("open", 0)
        cancelled = service().cancel_bill(
            actor=actor, bill_id=bill.sysid, reason="Lançada em dobro", expected_revision=reopened.revision
        )
        assert cancelled.bill.status == "cancelled" and cancelled.bill.cancel_reason == "Lançada em dobro"
        (title,) = LedgerService().titles_for_source(actor=actor, table_key="med_finance.bill", record_id=bill.sysid)
        assert title.status == "cancelled"


def test_paying_in_cash_comes_out_of_the_open_desk(ready):
    supplier = new_supplier(ready, name="Padaria")
    (bill,) = new_bill(ready, supplier, description="Lanche da equipe", category=SUPPLIES, amount=8000)
    with ready.as_user(ready.a.finance) as actor:
        with pytest.raises(Conflict) as closed:
            service().pay_bill(
                actor=actor,
                bill_id=bill.sysid,
                method="cash",
                amount=8000,
                expected_revision=bill.revision,
                idempotency_key="cash-closed",
            )
        assert closed.value.code == "no_open_session"
        session = service().open_session(actor=actor, opening_amount=5000, idempotency_key="open")
        with pytest.raises(Conflict) as short:
            service().pay_bill(
                actor=actor,
                bill_id=bill.sysid,
                method="cash",
                amount=8000,
                expected_revision=bill.revision,
                idempotency_key="cash-short",
            )
        assert short.value.code == "insufficient_cash"
        service().add_movement(
            actor=actor, session_id=session.sysid, kind="supply", amount=5000, reason="Troco", idempotency_key="supply"
        )
        payment = service().pay_bill(
            actor=actor,
            bill_id=bill.sysid,
            method="cash",
            amount=8000,
            discount_amount=500,
            expected_revision=bill.revision,
            idempotency_key="cash",
        )
        assert payment.session_id == session.sysid and payment.outflow == 7500
        report = service().session_report(actor=actor, session_id=session.sysid)
        assert report.bills_paid_cash == 7500 and report.expected_cash == 10000 - 7500
        assert service().bill(actor=actor, bill_id=bill.sysid).bill.status == "paid"
        service().reverse_bill_payment(
            actor=actor, payment_id=payment.sysid, reason="Devolvido", expected_revision=payment.revision
        )
        again = service().session_report(actor=actor, session_id=session.sysid)
        assert again.bills_paid_cash == 0 and again.expected_cash == 10000


def test_the_reception_pays_nothing(ready):
    supplier = new_supplier(ready)
    (bill,) = new_bill(ready, supplier)
    with ready.as_user(ready.a.reception) as actor, pytest.raises((NotFound, Forbidden)):
        service().pay_bill(
            actor=actor,
            bill_id=bill.sysid,
            method="pix",
            amount=1,
            expected_revision=bill.revision,
            idempotency_key="r",
        )
    with ready.as_user(ready.b.finance, ready.org_b) as actor, pytest.raises((NotFound, Forbidden)):
        service().pay_bill(
            actor=actor,
            bill_id=bill.sysid,
            method="pix",
            amount=1,
            expected_revision=bill.revision,
            idempotency_key="b",
        )


def test_events_carry_no_personal_data(ready, monkeypatch):
    from skeleton.service_api.events import EventService

    published = []
    original = EventService.publish

    def spy(self, *args, **kwargs):
        published.append(kwargs)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(EventService, "publish", spy)
    supplier = new_supplier(ready, name="Fornecedor Secreto", document=CNPJ)
    (bill,) = new_bill(ready, supplier)
    with ready.as_user(ready.a.finance) as actor:
        service().pay_bill(
            actor=actor,
            bill_id=bill.sysid,
            method="boleto",
            amount=bill.amount,
            expected_revision=bill.revision,
            idempotency_key="pay",
        )
    types = [item.get("event_type") for item in published]
    assert {"med_finance.bill_created", "med_finance.bill_payment_registered", "med_finance.bill_paid"} <= set(types)
    assert "Secreto" not in repr(published) and CNPJ not in repr(published)


def test_recurring_bills_are_issued_on_the_clinic_s_day_late_in_the_evening(ready):
    """At 22:30 on the clinic's clock the instance's date (UTC) is already tomorrow: a recurring bill due
    ahead is issued today on the clinic's day, also when the service is called outside a page (#217, #399)."""
    zone = ready.zone()
    day = datetime.now(zone).date()
    late = datetime.combine(day, time(22, 30), tzinfo=zone)
    first = day + timedelta(days=1)
    supplier = new_supplier(ready)
    with mock.patch("django.utils.timezone.now", return_value=late):
        assert ready.today() == day and late.astimezone(UTC).date() == first  # The hours of #399.
        with ready.as_user(ready.a.finance) as actor:
            recurrence = service().create_recurrence(
                actor=actor,
                supplier_id=supplier.sysid,
                description="Internet",
                category="med_finance.expense_utilities",
                amount=12990,
                day_of_month=first.day,
                start_date=first,
                idempotency_key="internet",
            )
            created = service().generate_recurring_bills(actor=actor, until=day + timedelta(days=70))
            bills = service().bills(actor=actor, recurrence_id=recurrence.sysid).items
    assert created and bills and min(bill.due_date for bill in bills) == first
    assert {bill.issue_date for bill in bills} == {day}


def test_recurrences_generate_once_and_pause(ready):
    supplier = new_supplier(ready)
    today = timezone.localdate()
    with ready.as_user(ready.a.finance) as actor:
        recurrence = service().create_recurrence(
            actor=actor,
            supplier_id=supplier.sysid,
            description="Internet",
            category="med_finance.expense_utilities",
            amount=12990,
            day_of_month=today.day,
            start_date=today,
            idempotency_key="internet",
        )
        generated = service().bills(actor=actor, recurrence_id=recurrence.sysid).items
        assert recurrence.generated == len(generated) >= 1
        assert generated[0].due_date == today and generated[0].amount == 12990
        assert service().pending_recurring_bills(actor=actor) == 0
        assert service().generate_recurring_bills(actor=actor) == ()
        later = today + timedelta(days=70)
        created = service().generate_recurring_bills(actor=actor, until=later)
        assert len(created) >= 1 and all(item.due_date <= later for item in created)
        assert service().generate_recurring_bills(actor=actor, until=later) == ()
        current = service().recurrence(actor=actor, recurrence_id=recurrence.sysid)
        paused = service().update_recurrence(
            actor=actor,
            recurrence_id=recurrence.sysid,
            changes=(("status", "paused"),),
            expected_revision=current.revision,
        )
        assert paused.status == "paused"
        assert service().generate_recurring_bills(actor=actor, until=today + timedelta(days=120)) == ()
        ended = service().update_recurrence(
            actor=actor,
            recurrence_id=recurrence.sysid,
            changes=(("status", "ended"),),
            expected_revision=paused.revision,
        )
        with pytest.raises(Conflict):
            service().update_recurrence(
                actor=actor,
                recurrence_id=recurrence.sysid,
                changes=(("status", "active"),),
                expected_revision=ended.revision,
            )


def test_attachments_of_a_bill(ready, tmp_path, settings):
    import io

    settings.MEDIA_ROOT = str(tmp_path)
    supplier = new_supplier(ready)
    (bill,) = new_bill(ready, supplier)
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    with ready.as_user(ready.a.finance) as actor:
        attached = service().attach_to_bill(
            actor=actor, bill_id=bill.sysid, filename="conta-P00000001.pdf", stream=io.BytesIO(pdf)
        )
        assert [item.sysid for item in service().bill_attachments(actor=actor, bill_id=bill.sysid)] == [attached.sysid]
        with pytest.raises(InvalidInput):
            service().attach_to_bill(
                actor=actor, bill_id=bill.sysid, filename="conta.exe", stream=io.BytesIO(b"MZ\x90\x00" * 10)
            )
    with ready.as_user(ready.a.reception) as actor, pytest.raises((NotFound, Forbidden)):
        service().bill_attachments(actor=actor, bill_id=bill.sysid)


def test_reports_by_due_date_and_by_payment(ready):
    supplier = new_supplier(ready)
    today = timezone.localdate()
    (late,) = new_bill(ready, supplier, key="late", amount=10000, due_date=today - timedelta(days=40))
    new_bill(ready, supplier, key="soon", amount=20000, due_date=today + timedelta(days=3))
    new_bill(ready, supplier, key="later", amount=30000, due_date=today + timedelta(days=30))
    with ready.as_user(ready.a.finance) as actor:
        report = service().payables(actor=actor)
        buckets = {item.name: (item.count, item.amount) for item in report.buckets}
        assert buckets["31-60"] == (1, 10000) and buckets["next_7"] == (1, 20000) and buckets["later"] == (1, 30000)
        assert report.total == 60000
        bucket = next(item for item in report.buckets if item.name == "31-60")
        listed = service().bills(actor=actor, outstanding=True, start=bucket.due_from, end=bucket.due_to)
        assert [item.sysid for item in listed.items] == [late.sysid]
        service().pay_bill(
            actor=actor,
            bill_id=late.sysid,
            method="company_card",
            amount=10000,
            interest_amount=200,
            expected_revision=late.revision,
            idempotency_key="card",
        )
        paid = service().bill_payments_report(actor=actor, start=today - timedelta(days=1), end=today)
    assert (paid.paid, paid.interest, paid.outflow, paid.net) == (10000, 200, 10200, 10200)
    assert [(item.label, item.amount) for item in paid.by_method] == [("Cartão de crédito da clínica", 10200)]
    assert [item.amount for item in paid.by_category] == [10200] and paid.lines[0].bill_code == late.code
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises((NotFound, Forbidden)):
            service().bill_payments_report(actor=actor, start=today, end=today)


def test_bill_origin_deduplicates_and_negative_inputs_are_refused(ready):
    from ..extension import BillOrigin, _bill_origins, register_bill_origin

    supplier = new_supplier(ready)
    saved = dict(_bill_origins)
    try:
        register_bill_origin(BillOrigin("med_payouts", "Repasses"))
        with ready.as_user(ready.a.finance) as actor:
            first = service().create_bill(
                actor=actor,
                supplier_id=supplier.sysid,
                description="Repasse 01",
                category=RENT,
                amount=50000,
                due_date=timezone.localdate(),
                origin_app="med_payouts",
                origin_key="payout-1",
                idempotency_key="orig-1",
            )
            again = service().create_bill(
                actor=actor,
                supplier_id=supplier.sysid,
                description="Repasse 01",
                category=RENT,
                amount=50000,
                due_date=timezone.localdate(),
                origin_app="med_payouts",
                origin_key="payout-1",
                idempotency_key="orig-2",
            )
            assert again == first
            assert service().bills_for_origin(actor=actor, origin_app="med_payouts", origin_key="payout-1") == first
            for bad_amount in (0, -100):
                with pytest.raises(InvalidInput):
                    service().create_bill(
                        actor=actor,
                        supplier_id=supplier.sysid,
                        description="Errada",
                        category=RENT,
                        amount=bad_amount,
                        due_date=timezone.localdate(),
                        idempotency_key=f"bad-{bad_amount}",
                    )
            with pytest.raises(InvalidInput):
                service().pay_bill(
                    actor=actor,
                    bill_id=first[0].sysid,
                    method="crypto",
                    amount=100,
                    expected_revision=first[0].revision,
                    idempotency_key="bad-method",
                )
    finally:
        _bill_origins.clear()
        _bill_origins.update(saved)


def test_recurrence_lifecycle_methods_and_validation(ready):
    supplier = new_supplier(ready)
    today = timezone.localdate()
    with ready.as_user(ready.a.finance) as actor:
        for field, bad in (("day_of_month", 0), ("day_of_month", 32), ("interval_months", 0), ("interval_months", 13)):
            kwargs = {
                "supplier_id": supplier.sysid,
                "description": "Inválida",
                "category": RENT,
                "amount": 1000,
                "day_of_month": 10,
                "interval_months": 1,
                "start_date": today,
                "idempotency_key": f"bad-{field}-{bad}",
                field: bad,
            }
            with pytest.raises(InvalidInput):
                service().create_recurrence(actor=actor, **kwargs)
        rec = service().create_recurrence(
            actor=actor,
            supplier_id=supplier.sysid,
            description="Seguro",
            category=RENT,
            amount=20000,
            day_of_month=today.day,
            start_date=today,
            max_occurrences=2,
            idempotency_key="seguro",
        )
        paused = service().pause_recurrence(actor=actor, recurrence_id=rec.sysid, expected_revision=rec.revision)
        assert paused.status == "paused"
        resumed = service().resume_recurrence(actor=actor, recurrence_id=rec.sysid, expected_revision=paused.revision)
        assert resumed.status == "active"
        # Generating 180 days ahead stops at max_occurrences=2.
        service().generate_recurring_bills(actor=actor, until=today + timedelta(days=180))
        assert len(service().bills(actor=actor, recurrence_id=rec.sysid).items) == 2
        current = service().recurrence(actor=actor, recurrence_id=rec.sysid)
        ended = service().end_recurrence(actor=actor, recurrence_id=rec.sysid, expected_revision=current.revision)
        assert ended.status == "ended"
        with pytest.raises(Conflict):
            service().resume_recurrence(actor=actor, recurrence_id=rec.sysid, expected_revision=ended.revision)
