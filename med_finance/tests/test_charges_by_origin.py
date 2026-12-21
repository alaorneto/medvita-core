"""A charge an app creates in system context by its registered origin (#417): a consumer or a job, no person."""

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..extension import isolated_origins
from ..service_api import ChargeItemInput, ChargeOrigin, FinanceService, register_charge_origin
from .helpers import add_price, book, new_patient, prepare

# A registered charge origin (the agenda's) stands for the app that creates charges by its jobs.
ORIGIN = "med_scheduling"


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    return clinic


def create(ready, patient, key, **values):
    values.setdefault("items", (ChargeItemInput(code="C1"),))
    with ready.as_system() as actor:
        return service().create_charge_by_origin(
            actor=actor, origin_app=ORIGIN, origin_key=key, patient_id=patient.sysid, **values
        )


def test_the_job_creates_one_confirmed_charge_per_origin_key(ready):
    patient = new_patient(ready)
    charge = create(ready, patient, "plan-1:2027-01")
    again = create(ready, patient, "plan-1:2027-01")
    assert again.sysid == charge.sysid
    assert (charge.status, charge.total, charge.origin_app, charge.origin_key) == (
        "open",
        25000,
        ORIGIN,
        "plan-1:2027-01",
    )
    with ready.as_user(ready.a.reception) as actor:
        seen = service().charge(actor=actor, charge_id=charge.sysid)
    assert seen.charge.patient_id == patient.sysid and [item.code for item in seen.items] == ["C1"]


def test_the_charge_of_an_appointment_is_the_appointments(ready):
    patient = new_patient(ready)
    appointment = book(ready, patient, check_in=False)
    charge = create(ready, patient, f"online:{appointment.sysid}", appointment_id=appointment.sysid)
    assert charge.appointment_id == appointment.sysid
    with ready.as_user(ready.a.reception) as actor:
        at_the_desk = service().charge_for_appointment(
            actor=actor, appointment_id=appointment.sysid, idempotency_key="d"
        )
    assert at_the_desk.charge.sysid == charge.sysid  # One live charge per appointment (#213).
    with pytest.raises(Conflict) as taken:
        create(ready, patient, "another-key", appointment_id=appointment.sysid)
    assert taken.value.code == "appointment_charged"


def test_what_is_refused(ready):
    patient = new_patient(ready)
    other = new_patient(ready, full_name="Outra Pessoa")
    with ready.as_user(ready.a.reception) as actor, pytest.raises(Forbidden):
        service().create_charge_by_origin(
            actor=actor,
            origin_app=ORIGIN,
            origin_key="k",
            patient_id=patient.sysid,
            items=(ChargeItemInput(code="C1"),),
        )
    with ready.as_system() as actor, pytest.raises(InvalidInput):
        service().create_charge_by_origin(
            actor=actor,
            origin_app="med_patients",
            origin_key="k",
            patient_id=patient.sysid,
            items=(ChargeItemInput(code="C1"),),
        )
    with pytest.raises(InvalidInput):
        create(ready, patient, "no-price", items=(ChargeItemInput(code="NOPE"),))
    insurance = book(ready, patient, payment_kind="insurance", check_in=False)
    with pytest.raises(InvalidInput):
        create(ready, patient, "insurance", appointment_id=insurance.sysid)
    private = book(ready, other, check_in=False)
    with pytest.raises(InvalidInput):
        create(ready, patient, "someone-else", appointment_id=private.sysid)
    other_side = new_patient(ready, ready.b)
    with pytest.raises(NotFound):
        create(ready, other_side, "other-organization")


def test_the_origin_cancels_its_charge_without_a_person(ready):
    """``cancel_charge_by_origin`` (#426): the prepayment not paid in time, say; again returns the same."""
    patient = new_patient(ready)
    charge = create(ready, patient, "prepay:1")
    with ready.as_system() as actor:
        cancelled = service().cancel_charge_by_origin(
            actor=actor, origin_app=ORIGIN, origin_key="prepay:1", reason="Prazo do pagamento vencido"
        )
        again = service().cancel_charge_by_origin(
            actor=actor, origin_app=ORIGIN, origin_key="prepay:1", reason="Prazo do pagamento vencido"
        )
    assert (cancelled.sysid, cancelled.status, again.status) == (charge.sysid, "cancelled", "cancelled")
    with ready.as_user(ready.a.reception) as actor:
        seen = service().charge(actor=actor, charge_id=charge.sysid)
    assert seen.charge.status == "cancelled"
    with ready.as_user(ready.a.reception) as actor, pytest.raises(Forbidden):
        service().cancel_charge_by_origin(actor=actor, origin_app=ORIGIN, origin_key="prepay:1", reason="x")
    with ready.as_system() as actor:
        with pytest.raises(NotFound):
            service().cancel_charge_by_origin(actor=actor, origin_app=ORIGIN, origin_key="none", reason="x")
        with pytest.raises(InvalidInput):
            service().cancel_charge_by_origin(actor=actor, origin_app="med_patients", origin_key="k", reason="x")
        with pytest.raises(InvalidInput):
            service().cancel_charge_by_origin(actor=actor, origin_app=ORIGIN, origin_key="prepay:1", reason=" ")


def test_the_charge_keeps_who_pays_when_it_is_not_the_patient(ready):
    """#450: a health plan's operator pays the charge the consumer creates."""
    patient = new_patient(ready)
    charge = create(ready, patient, "guide:1", payer_name=" Operadora Boa ", payer_document="11.222.333/0001-81")
    assert (charge.payer_name, charge.payer_document) == ("Operadora Boa", "11222333000181")
    with pytest.raises(InvalidInput) as refused:
        create(ready, patient, "guide:2", payer_name="Operadora", payer_document="11222333000182")
    assert set(refused.value.errors) == {"payer_document"} and "11222333000182" not in str(refused.value.errors)


def test_what_a_third_party_owes_is_not_the_patients_balance(ready):
    """#450: the charge of an origin registered with ``third_party`` stays out of the patient's balance."""
    patient = new_patient(ready)
    with isolated_origins() as origins:
        origins.clear()
        register_charge_origin(ChargeOrigin(ORIGIN, "Convênios", third_party=True))
        owed_by_operator = create(ready, patient, "guide:1")
        with ready.as_user(ready.a.reception) as actor:
            assert service().patient_balance(actor=actor, patient_id=patient.sysid) == 0
            own = service().create_charge(
                actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="own"
            )
            assert service().patient_balance(actor=actor, patient_id=patient.sysid) == own.charge.total
            # Still the clinic's receivable: the charge is open and listed.
            assert service().charge(actor=actor, charge_id=owed_by_operator.sysid).charge.status == "open"
