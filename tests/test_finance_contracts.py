"""The core's derived access contract for the finance tables (built here, outside the app packages)."""

from datetime import UTC, date, datetime
from itertools import count

import pytest

from skeleton.testing.applications import open_app
from skeleton.testing.derived import assert_derived_access_contract
from skeleton.testing.service_api import build_service_scenario

NUMBERS = count(1)
# The suite comes on whole (skeleton#1150), so every member is offered.
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")


def _patient(organization, owner):
    from applications.med_patients.models import Patient, PatientRegistry

    registry = PatientRegistry(organization=organization, owner=owner, visibility="private", name=f"R{next(NUMBERS)}")
    registry.save()
    patient = Patient(organization=organization, registry=registry, code=f"P{next(NUMBERS):06d}", full_name="Maria")
    patient.save()
    return patient


def _book(organization, owner):
    from skeleton.contrib.ledger.models import Book

    book = Book(organization=organization, owner=owner, visibility="private", name=f"Livro {next(NUMBERS)}")
    book.save()
    return book


def test_price_item_follows_the_price_list(skeleton_db):
    from applications.med_finance.models import PriceItem, PriceList

    for label in APPS:
        open_app(label)
    scenario = build_service_scenario(PriceItem, slug="derived-priceitem")

    def make_list(*, organization, owner):
        row = PriceList(organization=organization, owner=owner, visibility="private", name=f"T{next(NUMBERS)}")
        row.save()
        return row

    def make_item(price_list):
        row = PriceItem(
            organization=price_list.organization, price_list=price_list, code="C1", description="Consulta", amount=1
        )
        row.save()
        return row

    assert_derived_access_contract(
        child_model=PriceItem, make_anchor=make_list, make_child=make_item, scenario=scenario
    )


def test_price_change_follows_the_price_list(skeleton_db):
    """The history of prices (#212) is read and written as its price list."""
    from applications.med_finance.models import PriceChange, PriceItem, PriceList

    for label in APPS:
        open_app(label)
    scenario = build_service_scenario(PriceChange, slug="derived-pricechange")

    def make_list(*, organization, owner):
        row = PriceList(organization=organization, owner=owner, visibility="private", name=f"T{next(NUMBERS)}")
        row.save()
        return row

    def make_change(price_list):
        item = PriceItem(
            organization=price_list.organization,
            price_list=price_list,
            code=f"C{next(NUMBERS)}",
            description="Consulta",
            amount=1,
        )
        item.save()
        row = PriceChange(
            organization=price_list.organization,
            price_list=price_list,
            item=item,
            amount=2,
            valid_from=date(2026, 12, 1),
        )
        row.save()
        return row

    assert_derived_access_contract(
        child_model=PriceChange, make_anchor=make_list, make_child=make_change, scenario=scenario
    )


def desk_maker():
    from applications.med_finance.models import CashDesk

    def make_desk(*, organization, owner):
        row = CashDesk(
            organization=organization,
            owner=owner,
            visibility="private",
            name=f"Caixa {next(NUMBERS)}",
            book=_book(organization, owner),
        )
        row.save()
        return row

    return make_desk


def make_session(desk):
    from applications.med_finance.models import CashSession

    row = CashSession(
        organization=desk.organization,
        desk=desk,
        opened_by=desk.owner,
        opened_at=datetime(2026, 1, 1, 12, tzinfo=UTC),
    )
    row.save()
    return row


def make_charge(desk):
    from applications.med_finance.models import Charge

    row = Charge(
        organization=desk.organization,
        desk=desk,
        code=f"C{next(NUMBERS):08d}",
        patient=_patient(desk.organization, desk.owner),
        due_date=date(2026, 1, 1),
    )
    row.save()
    return row


CHILDREN = {}


def register_child(name):
    def decorate(function):
        CHILDREN[name] = function
        return function

    return decorate


@register_child("cashsession")
def _session(desk):
    return make_session(desk)


@register_child("cashmovement")
def _movement(desk):
    from applications.med_finance.models import CashMovement

    row = CashMovement(
        organization=desk.organization,
        session=make_session(desk),
        kind="supply",
        amount=100,
        reason="Troco",
        at=datetime(2026, 1, 1, 12, tzinfo=UTC),
    )
    row.save()
    return row


@register_child("charge")
def _charge(desk):
    return make_charge(desk)


@register_child("chargeitem")
def _item(desk):
    from applications.med_finance.models import ChargeItem

    row = ChargeItem(organization=desk.organization, charge=make_charge(desk), description="Consulta", unit_amount=1)
    row.save()
    return row


@register_child("payment")
def _payment(desk):
    from applications.med_finance.models import Payment

    row = Payment(
        organization=desk.organization,
        charge=make_charge(desk),
        session=make_session(desk),
        method="cash",
        amount=100,
        received_at=datetime(2026, 1, 1, 12, tzinfo=UTC),
        received_by=desk.owner,
    )
    row.save()
    return row


def _receipt_of(desk):
    from applications.med_finance.models import Receipt

    payment = _payment(desk)
    row = Receipt(
        organization=desk.organization,
        charge=payment.charge,
        payment=payment,
        number=f"T/{next(NUMBERS)}",
        issued_at=datetime(2026, 1, 1, tzinfo=UTC),
        amount=100,
        method="cash",
        payer_name="Pagador",
        patient_name="Paciente",
        description="Consulta",
        issuer_name="Consultório",
    )
    row.save()
    return row


@register_child("receipt")
def _receipt(desk):
    return _receipt_of(desk)


@register_child("receiptvoid")
def _receipt_void(desk):
    from applications.med_finance.models import ReceiptVoid

    row = ReceiptVoid(
        organization=desk.organization,
        receipt=_receipt_of(desk),
        reason="Erro",
        voided_at=datetime(2026, 1, 2, tzinfo=UTC),
        voided_by=desk.owner,
    )
    row.save()
    return row


def _model(name):
    from django.apps import apps

    return apps.get_model("med_finance", name)


@pytest.mark.parametrize(
    "table", ["cashsession", "cashmovement", "charge", "chargeitem", "payment", "receipt", "receiptvoid"]
)
def test_desk_tables_follow_the_desk(skeleton_db, table):
    for label in APPS:
        open_app(label)
    model = _model(table)
    scenario = build_service_scenario(model, slug=f"derived-{table}")
    assert_derived_access_contract(
        child_model=model, make_anchor=desk_maker(), make_child=CHILDREN[table], scenario=scenario
    )


def wallet_maker():
    from applications.med_finance.models import PayableWallet

    def make_wallet(*, organization, owner):
        row = PayableWallet(
            organization=organization,
            owner=owner,
            visibility="private",
            name=f"Carteira {next(NUMBERS)}",
            book=_book(organization, owner),
        )
        row.save()
        return row

    return make_wallet


def make_supplier(wallet):
    from applications.med_finance.models import Supplier

    row = Supplier(organization=wallet.organization, wallet=wallet, name=f"Fornecedor {next(NUMBERS)}")
    row.save()
    return row


def make_bill(wallet):
    from applications.med_finance.models import Bill

    row = Bill(
        organization=wallet.organization,
        wallet=wallet,
        code=f"P{next(NUMBERS):08d}",
        supplier=make_supplier(wallet),
        description="Aluguel",
        category="med_finance.expense_rent",
        amount=10000,
        issue_date=date(2026, 1, 1),
        due_date=date(2026, 1, 10),
    )
    row.save()
    return row


def make_bill_payment(wallet):
    from applications.med_finance.models import BillPayment

    row = BillPayment(
        organization=wallet.organization,
        bill=make_bill(wallet),
        method="pix",
        amount=10000,
        paid_on=date(2026, 1, 5),
        paid_at=datetime(2026, 1, 5, 12, tzinfo=UTC),
        paid_by=wallet.owner,
    )
    row.save()
    return row


def make_bill_recurrence(wallet):
    from applications.med_finance.models import BillRecurrence

    row = BillRecurrence(
        organization=wallet.organization,
        wallet=wallet,
        supplier=make_supplier(wallet),
        description="Internet",
        category="med_finance.expense_utilities",
        amount=12990,
        day_of_month=10,
        start_date=date(2026, 1, 1),
    )
    row.save()
    return row


WALLET_CHILDREN = {
    "supplier": make_supplier,
    "bill": make_bill,
    "billpayment": make_bill_payment,
    "billrecurrence": make_bill_recurrence,
}


@pytest.mark.parametrize("table", ["supplier", "bill", "billpayment", "billrecurrence"])
def test_wallet_tables_follow_the_wallet(skeleton_db, table):
    for label in APPS:
        open_app(label)
    model = _model(table)
    scenario = build_service_scenario(model, slug=f"derived-{table}")
    assert_derived_access_contract(
        child_model=model, make_anchor=wallet_maker(), make_child=WALLET_CHILDREN[table], scenario=scenario
    )
