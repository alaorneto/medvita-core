"""Payables of #466: the plan before posting, several bills paid at once, the search, the bands and the daily job."""

from datetime import date, timedelta

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.tenancy.context import system_context

from ..models import Bill, BillPayment
from ..service_api import BillPaymentInput, FinanceService
from .helpers import prepare
from .test_payables import new_bill, new_supplier, setup_payables


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    for side in (clinic.a, clinic.b):
        setup_payables(clinic, side)
    return clinic


def two_bills(clinic):
    """Two bills of two suppliers, the second due first."""
    today = clinic.today()
    rent = new_supplier(clinic, document="11222333000181")
    power = new_supplier(clinic, key="power", name="Energia do Vale")
    (first,) = new_bill(clinic, rent, amount=100000, due_date=today + timedelta(days=2))
    (second,) = new_bill(clinic, power, key="power", description="Energia", amount=25050, due_date=today)
    return first, second


def asked(*bills, **values):
    return tuple(
        BillPaymentInput(bill_id=bill.sysid, amount=bill.amount, expected_revision=bill.revision) for bill in bills
    )


def pay(actor, payments, key="together", method="pix", **values):
    return service().pay_bills(actor=actor, payments=payments, method=method, idempotency_key=key, **values)


def new_recurrence(actor, supplier, start, key="net", **values):
    values = {
        "description": "Internet",
        "category": "med_finance.expense_utilities",
        "amount": 12990,
        "day_of_month": start.day,
        **values,
    }
    return service().create_recurrence(
        actor=actor, supplier_id=supplier.sysid, start_date=start, idempotency_key=key, **values
    )


def change(actor, recurrence, **values):
    return service().update_recurrence(
        actor=actor,
        recurrence_id=recurrence.sysid,
        changes=tuple(values.items()),
        expected_revision=service().recurrence(actor=actor, recurrence_id=recurrence.sysid).revision,
    )


def test_the_plans_say_what_would_be_posted_and_post_nothing(ready):
    supplier = new_supplier(ready)
    with ready.as_user(ready.a.finance) as actor:
        plan = service().plan_installments(actor=actor, amount=100000, due_date=date(2027, 1, 31), installments=3)
        assert [(item.number, item.due_date, item.amount) for item in plan] == [
            (1, date(2027, 1, 31), 33333),
            (2, date(2027, 2, 28), 33333),
            (3, date(2027, 3, 31), 33334),
        ]
        months = service().plan_recurrence(
            actor=actor, amount=5000, day_of_month=31, start_date=date(2027, 1, 10), end_date=date(2027, 3, 30)
        )
        assert [item.due_date for item in months] == [date(2027, 1, 31), date(2027, 2, 28)]
        every_two = service().plan_recurrence(
            actor=actor, amount=5000, day_of_month=5, start_date=date(2027, 1, 10), interval_months=2, count=2
        )
        assert [item.due_date for item in every_two] == [date(2027, 3, 5), date(2027, 5, 5)]
        for call, values in (
            (service().plan_installments, {"amount": 0, "due_date": date(2027, 1, 1), "installments": 2}),
            (service().plan_installments, {"amount": 100, "due_date": date(2027, 1, 1), "installments": 121}),
            (service().plan_installments, {"amount": 2, "due_date": date(2027, 1, 1), "installments": 3}),
            (service().plan_recurrence, {"amount": 100, "day_of_month": 32, "start_date": date(2027, 1, 1)}),
            (service().plan_recurrence, {"amount": 100, "day_of_month": 1, "start_date": date(2027, 1, 1), "count": 0}),
        ):
            with pytest.raises(InvalidInput):
                call(actor=actor, **values)
        assert not service().bills(actor=actor).items
        # The plan is what create_bill posts.
        posted = service().create_bill(
            actor=actor,
            supplier_id=supplier.sysid,
            description="Cadeiras",
            category="med_finance.expense_other",
            amount=100000,
            due_date=date(2027, 1, 31),
            installments=3,
            idempotency_key="chairs",
        )
        assert [(item.due_date, item.amount) for item in posted] == [(item.due_date, item.amount) for item in plan]


def test_several_bills_are_paid_together_once(ready):
    first, second = two_bills(ready)
    with ready.as_user(ready.a.finance) as actor:
        paid = pay(actor, asked(first, second))
        assert [(item.bill_id, item.amount, item.method) for item in paid] == [
            (first.sysid, 100000, "pix"),
            (second.sysid, 25050, "pix"),
        ]
        assert [item.sysid for item in pay(actor, asked(first, second))] == [item.sysid for item in paid]
        assert BillPayment.objects.count() == 2
        assert {service().bill(actor=actor, bill_id=item.sysid).bill.status for item in (first, second)} == {"paid"}
        # Each is a payment of its own: one is reversed, the other stays.
        service().reverse_bill_payment(
            actor=actor, payment_id=paid[0].sysid, reason="Valor errado", expected_revision=paid[0].revision
        )
        assert service().bill(actor=actor, bill_id=first.sysid).bill.status == "open"
        assert service().bill(actor=actor, bill_id=second.sysid).bill.status == "paid"


def test_one_refused_bill_pays_none(ready, subtests):
    first, second = two_bills(ready)
    good, other = asked(first, second)
    stale = BillPaymentInput(second.sysid, second.amount, second.revision + 1)
    much = BillPaymentInput(second.sysid, second.amount + 1, second.revision)
    with ready.as_user(ready.a.finance) as actor:
        with subtests.test("a stale revision names the bill"), pytest.raises(Conflict) as refused:
            pay(actor, (good, stale), key="stale")
        assert refused.value.code == "stale_revision" and second.code in str(refused.value.detail)
        with subtests.test("an amount past the balance names the bill"), pytest.raises(InvalidInput) as wrong:
            pay(actor, (good, much), key="much")
        assert second.code in str(wrong.value.errors)
        for name, payments in (
            ("none", ()),
            ("twice", (good, good)),
            ("a list", [good]),
            ("too many", (good,) * 51),
        ):
            with subtests.test(name), pytest.raises(InvalidInput):
                pay(actor, payments, key=name)
        with subtests.test("the method is of all of them"), pytest.raises(InvalidInput) as method:
            pay(actor, (good, other), key="method", method="barter")
        assert set(method.value.errors) == {"method"} and first.code not in str(method.value.errors)
        assert not BillPayment.objects.exists()
        assert {service().bill(actor=actor, bill_id=item.sysid).bill.status for item in (first, second)} == {"open"}


def test_who_does_not_write_the_wallet_or_is_of_another_clinic_pays_nothing(ready):
    first, second = two_bills(ready)
    for person in (ready.a.reception, ready.a.doctor):
        with ready.as_user(person) as actor, pytest.raises((NotFound, Forbidden)):
            pay(actor, asked(first, second))
    with ready.as_user(ready.b.finance, ready.org_b) as actor:
        with pytest.raises((NotFound, Forbidden)):
            pay(actor, asked(first, second))
        assert not service().bills(actor=actor, bill_ids=(first.sysid,)).items
        assert not service().bills(actor=actor, query=first.code).items
    with ready.as_user(ready.a.finance) as actor:
        assert not BillPayment.objects.exists()


def test_the_search_finds_by_supplier_document_and_number(ready, subtests):
    first, second = two_bills(ready)
    with ready.as_user(ready.a.finance) as actor:
        for query, found in (
            ("imobiliária", {first.sysid}),
            ("energia do", {second.sysid}),
            (first.code, {first.sysid}),
            (str(int(second.code[1:])), {second.sysid}),
            ("11.222.333", {first.sysid}),
            ("nobody", set()),
        ):
            with subtests.test(query):
                assert {item.sysid for item in service().bills(actor=actor, query=query).items} == found
        kept = service().bills(actor=actor, bill_ids=(second.sysid,)).items
        assert [item.sysid for item in kept] == [second.sysid]
        for bad in ([first.sysid], ("x",), (first.sysid,) * 51):
            with pytest.raises(InvalidInput):
                service().bills(actor=actor, bill_ids=bad)


def test_the_schedule_keeps_the_day_apart(ready):
    supplier, today = new_supplier(ready), ready.today()
    for days in (-40, -1, 0, 1, 7, 8, 30, 31):
        new_bill(ready, supplier, key=f"d{days}", amount=1000, due_date=today + timedelta(days=days))
    with ready.as_user(ready.a.finance) as actor:
        report = service().payables(actor=actor)
        assert [(item.name, item.count) for item in report.schedule] == [
            ("overdue", 2),
            ("today", 1),
            ("next_7", 2),
            ("8-30", 2),
            ("31+", 1),
        ]
        assert sum(item.amount for item in report.schedule) == report.total == 8000
        assert {item.name: item.count for item in report.buckets}["next_7"] == 3  # As before: with the day itself.
        for band in report.schedule:
            listed = service().bills(actor=actor, outstanding=True, start=band.due_from, end=band.due_to).items
            assert len(listed) == band.count, band.name


def test_a_new_amount_counts_from_the_next_bill_not_created_yet(ready):
    supplier, today = new_supplier(ready), ready.today()
    with ready.as_user(ready.a.finance) as actor:
        recurrence = new_recurrence(actor, supplier, today)
        assert recurrence.next_due == today and recurrence.next_new_due > today + timedelta(days=30)
        changed = change(actor, recurrence, amount=15000)
        assert changed.next_new_due == recurrence.next_new_due
        service().generate_recurring_bills(actor=actor, until=recurrence.next_new_due)
        bills = service().bills(actor=actor, recurrence_id=recurrence.sysid).items
        assert {item.amount for item in bills if item.due_date < recurrence.next_new_due} == {12990}
        assert [item.amount for item in bills if item.due_date == recurrence.next_new_due] == [15000]
        with pytest.raises(Conflict):
            service().update_recurrence(
                actor=actor,
                recurrence_id=recurrence.sysid,
                changes=(("amount", 1),),
                expected_revision=recurrence.revision,
            )
        paused = change(actor, recurrence, status="paused")
        assert paused.next_due is None and paused.next_new_due is None
    with ready.as_user(ready.a.reception) as actor, pytest.raises((NotFound, Forbidden)):
        change(actor, recurrence, amount=1)


def test_resuming_never_bills_the_pause(ready):
    supplier, today = new_supplier(ready), ready.today()
    with ready.as_user(ready.a.finance) as actor:
        recurrence = new_recurrence(actor, supplier, today - timedelta(days=100))
        change(actor, recurrence, status="paused")
        before = {item.sysid for item in service().bills(actor=actor, recurrence_id=recurrence.sysid).items}
        change(actor, recurrence, status="active")
        created = service().generate_recurring_bills(actor=actor, until=today + timedelta(days=70))
        assert created and all(item.due_date >= today for item in created)
        assert not before & {item.sysid for item in created}


def test_the_daily_job_creates_each_bill_once_and_only_of_active_recurrences(ready):
    from ..jobs import generate_recurring_bills

    supplier, today = new_supplier(ready), ready.today()
    with ready.as_user(ready.a.finance) as actor:
        due = new_recurrence(actor, supplier, today + timedelta(days=40), key="ahead")
        paused = new_recurrence(actor, supplier, today + timedelta(days=41), key="paused")
        change(actor, paused, status="paused")
        assert not service().bills(actor=actor).items  # 40 days ahead: nothing to create yet.
    from unittest import mock

    from django.utils import timezone

    with mock.patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=12)):
        with system_context(organization_id=ready.org_b.pk, reason="test:job"):
            assert generate_recurring_bills() == 0
        with system_context(organization_id=ready.org_a.pk, reason="test:job"):
            assert generate_recurring_bills() == 1
            assert generate_recurring_bills() == 0
            (bill,) = Bill.objects.all()
            assert bill.recurrence_id == due.sysid and bill.due_date == today + timedelta(days=40)
            assert bill.ledger_title is not None and bill.code
