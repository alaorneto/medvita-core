"""Receipts: numbered per year without gaps, sealed at issue, voided by a record, never reused."""

from datetime import UTC, datetime

import pytest

from skeleton.service_api import Conflict
from skeleton.service_api.sequences import SequenceService
from skeleton.testing.sealing import assert_sealed_contract

from ..models import Receipt
from ..service_api import ChargeItemInput, FinanceService, receipt_extra
from .helpers import add_price, new_patient, prepare


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    with clinic.as_user(clinic.a.reception) as actor:
        service().open_session(actor=actor, idempotency_key="open")
    return clinic


def paid(ready, key, *, receipt=True, patient=None):
    patient = patient or new_patient(ready, full_name="Maria Recibo")
    with ready.as_user(ready.a.reception) as actor:
        charge = (
            service()
            .create_charge(
                actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key=key
            )
            .charge
        )
        return service().register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method="pix",
            amount=charge.total,
            expected_revision=charge.revision,
            idempotency_key=f"pay-{key}",
            issue_receipt=receipt,
        )


def receipts(ready):
    with ready.as_user(ready.a.reception) as actor:
        return service().receipts(actor=actor).items


def test_payment_issues_a_sealed_receipt(ready):
    payment = paid(ready, "a")
    (receipt,) = receipts(ready)
    year = datetime.now(UTC).year
    assert receipt.payment_id == payment.sysid and receipt.number == f"{year}/000001"
    assert receipt.patient_name == "Maria Recibo" and receipt.payer_name == "Maria Recibo"
    assert receipt.issuer_name == "Consultório Central" and receipt.amount == 25000
    with ready.as_user(ready.a.reception) as actor:
        assert service().issue_receipt(actor=actor, payment_id=payment.sysid, idempotency_key="again").sysid == (
            receipt.sysid
        )
        assert service().verify_receipt(actor=actor, receipt_id=receipt.sysid)


def test_numbers_are_consecutive_and_restart_each_year(ready):
    for key in "abcde":
        paid(ready, key)
    numbers = sorted(item.number for item in receipts(ready))
    year = datetime.now(UTC).year
    assert numbers == [f"{year}/{n:06d}" for n in range(1, 6)]
    with ready.as_user(ready.a.reception) as actor:
        later = SequenceService().next_number(
            actor=actor, key="med_finance.receipt", at=datetime(year + 1, 1, 2, tzinfo=UTC)
        )
    assert later.formatted == f"{year + 1}/000001"


def test_void_keeps_the_receipt_and_allows_reversal(ready):
    payment = paid(ready, "a")
    (receipt,) = receipts(ready)
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Conflict) as error:
            service().reverse_payment(
                actor=actor, payment_id=payment.sysid, reason="x", expected_revision=payment.revision
            )
        assert error.value.code == "receipt_not_voided"
        voided = service().void_receipt(
            actor=actor, receipt_id=receipt.sysid, reason="Emitido errado", idempotency_key="v"
        )
        assert voided.voided and voided.number == receipt.number
        assert service().verify_receipt(actor=actor, receipt_id=receipt.sysid)
        current = next(item for item in service().payments(actor=actor, charge_id=payment.charge_id))
        service().reverse_payment(
            actor=actor, payment_id=payment.sysid, reason="Duplicado", expected_revision=current.revision
        )
    paid(ready, "b")
    year = datetime.now(UTC).year
    assert sorted(item.number for item in receipts(ready)) == [f"{year}/000001", f"{year}/000002"]


def test_seal_contract(ready):
    reception = ready.a.reception  # acting() opens the reception's context around make_record and seal.
    keys = iter(range(100))
    patient = new_patient(ready)

    def make_record():
        number = next(keys)
        charge = (
            service()
            .create_charge(
                actor=reception,
                patient_id=patient.sysid,
                items=(ChargeItemInput(code="C1"),),
                idempotency_key=f"s{number}",
            )
            .charge
        )
        payment = service().register_payment(
            actor=reception,
            charge_id=charge.sysid,
            method="cash",
            amount=charge.total,
            expected_revision=charge.revision,
            idempotency_key=f"sp{number}",
            issue_receipt=False,
        )
        # The receipt is sealed at issue; the kit needs an unsealed one first, so build it like the service does.
        from ..models import Payment

        row = Payment.objects.get(pk=payment.sysid)
        receipt = Receipt(
            organization_id=row.organization_id,
            charge_id=row.charge_id,
            payment=row,
            number=f"T/{number}",
            issued_at=datetime(2026, 1, 1, tzinfo=UTC),
            amount=row.amount,
            method=row.method,
            payer_name="Pagador",
            patient_name="Paciente",
            description="Consulta",
            issuer_name="Consultório",
        )
        receipt.save()
        return receipt

    def seal(record):
        from skeleton.records.sealing import seal_record

        return seal_record(record, user=reception, expected_revision=record.revision, extra=receipt_extra(record))

    assert_sealed_contract(
        Receipt,
        make_record=make_record,
        seal=seal,
        acting=lambda: ready.as_user(ready.a.reception),
        foreign=lambda: ready.as_user(ready.b.reception, ready.org_b),
        extra=receipt_extra,
    )


# ------------------------------------------------------------------ what the receipt brings and the searches (#215)

PATIENT_CPF = "39053344705"
PRACTICE_CNPJ = "11222333000181"


def set_practice(ready, **values):
    from applications.med_scheduling.service_api import SchedulingService

    with ready.as_user(ready.a.admin) as admin:
        practice = SchedulingService().practice(actor=admin)
        return SchedulingService().update_practice(
            actor=admin, changes=tuple(values.items()), expected_revision=practice.revision
        )


def test_the_details_enter_the_seal_only_when_the_receipt_has_them():
    """Unit: a receipt sealed before the details keeps its digest (the extra is the same as it was)."""
    from types import SimpleNamespace
    from uuid import uuid4

    old = SimpleNamespace(charge_id=uuid4(), payment_id=uuid4(), details={})
    assert receipt_extra(old) == {"references": {"charge": old.charge_id, "payment": old.payment_id}}
    new = SimpleNamespace(charge_id=old.charge_id, payment_id=old.payment_id, details={"balance": 0})
    assert receipt_extra(new)["details"] == {"balance": 0}


def test_the_receipt_of_an_appointment_brings_the_clinic_the_professional_and_the_day(ready):
    from .helpers import book

    set_practice(
        ready,
        legal_name="Clínica Central Ltda",
        tax_id=PRACTICE_CNPJ,
        address="Rua das Flores, 100",
        city="São Paulo",
        state="SP",
        phone="(11) 3333-4444",
    )
    patient = new_patient(ready, full_name="Maria Reembolso", cpf=PATIENT_CPF)
    appointment = book(ready, patient)
    with ready.as_user(ready.a.reception) as actor:
        charge = service().charge_for_appointment(actor=actor, appointment_id=appointment.sysid, idempotency_key="c")
        service().register_payment(
            actor=actor,
            charge_id=charge.charge.sysid,
            method="credit_card",
            amount=10000,
            installments=3,
            expected_revision=charge.charge.revision,
            idempotency_key="partial",
        )
        (receipt,) = service().receipts(actor=actor, charge_id=charge.charge.sysid).items
    assert (receipt.issuer_name, receipt.issuer_document) == ("Clínica Central Ltda", PRACTICE_CNPJ)
    assert (receipt.issuer_address, receipt.issuer_phone) == ("Rua das Flores, 100 · São Paulo/SP", "1133334444")
    # The patient who pays: the CPF is the payer's.
    assert (receipt.payer_name, receipt.payer_document) == ("Maria Reembolso", PATIENT_CPF)
    assert (receipt.professional_name, receipt.professional_council) == ("Dra. Ana", "CRM-SP 123456")
    assert (receipt.appointment_code, receipt.service_at) == (appointment.code, appointment.starts_at)
    assert (receipt.installments, receipt.charge_code, receipt.charge_total, receipt.balance) == (
        3,
        charge.charge.code,
        25000,
        15000,
    )
    # Moving the clinic later does not change the receipt already issued, nor its seal.
    set_practice(ready, address="Avenida Nova, 2000")
    with ready.as_user(ready.a.reception) as actor:
        again = service().receipt(actor=actor, receipt_id=receipt.sysid)
        assert again.issuer_address == "Rua das Flores, 100 · São Paulo/SP"
        assert service().verify_receipt(actor=actor, receipt_id=receipt.sysid)


def test_a_payer_other_than_the_patient_keeps_its_own_document(ready):
    patient = new_patient(ready, full_name="Lucas Menor", cpf=PATIENT_CPF)
    with ready.as_user(ready.a.reception) as actor:
        charge = service().create_charge(
            actor=actor,
            patient_id=patient.sysid,
            items=(ChargeItemInput(code="C1"),),
            payer_name="Juliana Mãe",
            payer_document="52998224725",
            idempotency_key="payer",
        )
        service().register_payment(
            actor=actor,
            charge_id=charge.charge.sysid,
            method="pix",
            amount=25000,
            expected_revision=charge.charge.revision,
            idempotency_key="all",
        )
        (receipt,) = service().receipts(actor=actor, charge_id=charge.charge.sysid).items
    assert (receipt.payer_name, receipt.payer_document, receipt.patient_name) == (
        "Juliana Mãe",
        "52998224725",
        "Lucas Menor",
    )
    assert (receipt.balance, receipt.installments, receipt.appointment_code, receipt.service_at) == (0, 1, "", None)


def test_receipts_and_charges_are_found_by_number_patient_and_period(ready):
    from datetime import timedelta

    from django.utils import timezone

    first = new_patient(ready, full_name="Fernanda Busca")
    other = new_patient(ready, full_name="Outra Pessoa")
    paid(ready, "f1", patient=first)
    paid(ready, "o1", patient=other)
    today = timezone.localdate()
    with ready.as_user(ready.a.reception) as actor:
        mine = service().receipts(actor=actor, patient_ids=(first.sysid,)).items
        assert [item.patient_name for item in mine] == ["Fernanda Busca"] and mine[0].patient_id == first.sysid
        by_number = service().receipts(actor=actor, number=mine[0].number).items
        assert [item.sysid for item in by_number] == [mine[0].sysid]
        assert len(service().receipts(actor=actor, start=today, end=today).items) == 2
        assert service().receipts(actor=actor, start=today + timedelta(days=1)).items == ()
        charges = service().charges(actor=actor, patient_ids=(first.sysid,)).items
        assert len(charges) == 1
        assert [item.sysid for item in service().charges(actor=actor, code=charges[0].code).items] == [charges[0].sysid]
        assert service().charges(actor=actor, patient_ids=()).items == ()
    with ready.as_user(ready.b.reception, ready.org_b) as outsider:
        assert service().receipts(actor=outsider, number=mine[0].number).items == ()
        assert service().charges(actor=outsider, patient_ids=(first.sysid,)).items == ()


def test_the_consumer_of_a_receipt_learns_whose_it_is(ready):
    """``receipt_notice`` (#428): in system context, the patient and the number; never for a person."""
    from skeleton.service_api import Forbidden, NotFound

    patient = new_patient(ready, full_name="Maria Aviso")
    paid(ready, "notice", patient=patient)
    (receipt,) = receipts(ready)
    with ready.as_system() as actor:
        notice = service().receipt_notice(actor=actor, receipt_id=receipt.sysid)
        with pytest.raises(NotFound):
            service().receipt_notice(actor=actor, receipt_id=patient.sysid)
    assert (notice.patient_id, notice.number, notice.voided) == (patient.sysid, receipt.number, False)
    assert "Maria Aviso" not in repr(notice)
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Forbidden):
            service().receipt_notice(actor=actor, receipt_id=receipt.sysid)
        service().void_receipt(actor=actor, receipt_id=receipt.sysid, reason="Emitido errado", idempotency_key="v")
    with ready.as_system() as actor:
        assert service().receipt_notice(actor=actor, receipt_id=receipt.sysid).voided
