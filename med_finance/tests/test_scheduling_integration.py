"""The finance app on the agenda and on the patient page: Receber, tab, timeline, report, retention."""

import pytest

from applications.med_patients.service_api import PatientService
from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api import Conflict, InvalidInput, NotFound

from ..service_api import FinanceService
from .helpers import add_price, book, new_patient, prepare


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    return clinic


def test_charge_for_a_private_appointment(ready):
    patient = new_patient(ready)
    appointment = book(ready, patient)
    with ready.as_user(ready.a.reception) as actor:
        codes = [
            item.code for item in SchedulingService().appointment_actions(actor=actor, appointment_id=appointment.sysid)
        ]
        assert "med_finance.collect" in codes
        detail = service().charge_for_appointment(actor=actor, appointment_id=appointment.sysid, idempotency_key="a")
        again = service().charge_for_appointment(actor=actor, appointment_id=appointment.sysid, idempotency_key="b")
    charge = detail.charge
    assert again.charge.sysid == charge.sysid
    assert (charge.origin_app, charge.origin_key, charge.appointment_id) == (
        "med_scheduling",
        str(appointment.sysid),
        appointment.sysid,
    )
    assert charge.total == 25000 and charge.status == "open"


def test_insurance_appointment_has_no_charge(ready):
    patient = new_patient(ready)
    appointment = book(ready, patient, payment_kind="insurance")
    with ready.as_user(ready.a.reception) as actor, pytest.raises(InvalidInput):
        service().charge_for_appointment(actor=actor, appointment_id=appointment.sysid, idempotency_key="a")


def test_an_appointment_of_an_insurance_kind_has_no_charge(ready):
    """Booked without saying the payment, the appointment is paid for as its kind says."""
    patient = new_patient(ready)
    appointment = book(ready, patient, payment_kind=None, kind_payment="insurance")
    assert appointment.payment_kind == "insurance"
    with ready.as_user(ready.a.reception) as actor, pytest.raises(InvalidInput) as error:
        service().charge_for_appointment(actor=actor, appointment_id=appointment.sysid, idempotency_key="a")
    assert set(error.value.errors) == {"appointment_id"}


def test_patient_page_and_retention(ready):
    patient = new_patient(ready)
    appointment = book(ready, patient)
    with ready.as_user(ready.a.reception) as actor:
        service().charge_for_appointment(actor=actor, appointment_id=appointment.sysid, idempotency_key="a")
        tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=patient.sysid)]
        timeline = [entry.title for entry in PatientService().timeline(actor=actor, patient_id=patient.sysid).items]
    assert "med_finance.account" in tabs and "Conta emitida" in timeline
    with ready.as_user(ready.a.doctor) as doctor:
        tabs = [tab.code for tab in PatientService().page_tabs(actor=doctor, patient_id=patient.sysid)]
    assert "med_finance.account" not in tabs
    with ready.as_user(ready.a.admin) as admin:
        current = PatientService().get(actor=admin, patient_id=patient.sysid)
        report = PatientService().data_report(actor=admin, patient_id=patient.sysid)
        with pytest.raises(Conflict) as error:
            PatientService().anonymize(actor=admin, patient_id=patient.sysid, expected_revision=current.revision)
    assert "5 anos" in str(error.value.detail)
    assert "250.00" in repr(report)


# ------------------------------------------------------------------ the charge of the appointment (#213)


def complete(ready, appointment, side=None):
    """The professional concludes the appointment of the arrived patient: it becomes "Realizada"."""
    side = side or ready.a
    with ready.as_user(side.doctor, side.organization) as actor:
        return SchedulingService().complete(
            actor=actor, appointment_id=appointment.sysid, expected_revision=appointment.revision
        )


def test_the_unbilled_rule(ready):
    """Unit of the rule "sem conta": seen, private, no live charge; a cancelled charge does not count."""
    patient = new_patient(ready)
    seen = complete(ready, book(ready, patient, readers=("finance",)))
    with ready.as_user(ready.a.finance) as actor:
        (row,) = service().unbilled_appointments(actor=actor)
        assert (row.appointment_id, row.code, row.patient_id) == (seen.sysid, seen.code, patient.sysid)
        assert (row.professional_name, row.billing_code, row.description, row.amount) == (
            "Dra. Ana",
            "C1",
            "Consulta C1",
            25000,
        )
        assert service().unbilled_appointments(actor=actor, patient_id=patient.sysid)[0].appointment_id == seen.sysid
        charge = service().charge_for_appointment(actor=actor, appointment_id=seen.sysid, idempotency_key="g").charge
        assert service().unbilled_appointments(actor=actor) == ()
        service().cancel_charge(
            actor=actor, charge_id=charge.sysid, reason="Duplicada", expected_revision=charge.revision
        )
        assert [item.appointment_id for item in service().unbilled_appointments(actor=actor)] == [seen.sysid]
        # Generated again after the cancellation: a new charge, linked, without the origin taken by the first.
        again = service().charge_for_appointment(actor=actor, appointment_id=seen.sysid, idempotency_key="g").charge
        assert again.sysid != charge.sysid and again.appointment_id == seen.sysid and again.status == "open"
        assert service().unbilled_appointments(actor=actor) == ()
        with pytest.raises(InvalidInput):
            service().unbilled_appointments(actor=actor, limit=0)
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises(NotFound):
        service().unbilled_appointments(actor=doctor)


def at(moment):
    from unittest import mock

    return mock.patch("django.utils.timezone.now", return_value=moment)


def test_cancelled_no_show_insurance_and_other_organization_never_show(ready):
    from datetime import timedelta

    scheduling = SchedulingService()
    patient = new_patient(ready, full_name="Paciente A")
    cancelled = book(ready, patient, readers=("finance",))
    with ready.as_user(ready.a.reception) as actor:
        scheduling.cancel(
            actor=actor, appointment_id=cancelled.sysid, reason="patient", expected_revision=cancelled.revision
        )
    other = new_patient(ready, full_name="Paciente B")
    missed = book(ready, other, readers=("finance",), check_in=False)
    with ready.as_user(ready.a.reception) as actor, at(missed.starts_at + timedelta(hours=2)):
        scheduling.mark_no_show(actor=actor, appointment_id=missed.sysid, expected_revision=missed.revision)
    covered = complete(ready, book(ready, new_patient(ready, full_name="Paciente C"), payment_kind="insurance"))
    outsider_patient = new_patient(ready, side=ready.b, full_name="Paciente da B")
    outsider = complete(ready, book(ready, outsider_patient, side=ready.b, readers=("finance",)), side=ready.b)
    with ready.as_user(ready.a.finance) as actor:
        assert service().unbilled_appointments(actor=actor) == ()
    with ready.as_user(ready.b.finance, ready.org_b) as actor:
        assert [item.appointment_id for item in service().unbilled_appointments(actor=actor)] == [outsider.sysid]
    assert covered.payment_kind == "insurance"


def test_a_second_live_charge_of_an_appointment_is_refused_naming_the_first(ready):
    from ..service_api import ChargeItemInput

    patient = new_patient(ready)
    seen = complete(ready, book(ready, patient, readers=("finance",)))
    with ready.as_user(ready.a.finance) as actor:
        first = service().create_charge(
            actor=actor,
            patient_id=patient.sysid,
            items=(ChargeItemInput(code="C1"),),
            appointment_id=seen.sysid,
            idempotency_key="manual",
        )
        assert first.charge.appointment_id == seen.sysid and first.charge.origin_app == ""
        with pytest.raises(Conflict) as taken:
            service().create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(description="Outra", unit_amount=100),),
                appointment_id=seen.sysid,
                idempotency_key="second",
            )
        assert taken.value.code == "appointment_charged"
        assert str(taken.value.detail) == f"A consulta {seen.code} já tem a conta {first.charge.code}."
        # "Receber" of the appointment finds the charge made by hand: no second one.
        found = service().charge_for_appointment(actor=actor, appointment_id=seen.sysid, idempotency_key="r")
        assert found.charge.sysid == first.charge.sysid
        assert len(service().charges(actor=actor, patient_id=patient.sysid).items) == 1


def test_the_charge_says_its_appointment_date_and_professional(ready):
    from ..service_api import ChargeItemInput

    patient = new_patient(ready)
    seen = complete(ready, book(ready, patient, readers=("finance",)))
    with ready.as_user(ready.a.finance) as actor:
        billing = service().appointment_billing(actor=actor, appointment_id=seen.sysid)
        assert (billing.appointment.code, billing.description, billing.amount, billing.charge_id) == (
            seen.code,
            "Consulta C1",
            25000,
            None,
        )
        charge = service().charge_for_appointment(actor=actor, appointment_id=seen.sysid, idempotency_key="c").charge
        origin = service().charge_appointment(actor=actor, charge_id=charge.sysid)
        assert service().appointment_billing(actor=actor, appointment_id=seen.sysid).charge_code == charge.code
        loose = service().create_charge(
            actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="loose"
        )
        assert service().charge_appointment(actor=actor, charge_id=loose.charge.sysid) is None
    assert origin.readable and (origin.code, origin.starts_at, origin.status) == (
        seen.code,
        seen.starts_at,
        "completed",
    )
    assert (origin.professional_name, origin.professional_council) == ("Dra. Ana", "CRM-SP 123456")


def test_who_reads_the_desk_but_not_the_schedule_gets_only_the_sysid(ready):
    """The schedule here is the reception's alone: the finance reads the charge, not its appointment."""
    other = complete(ready, book(ready, new_patient(ready, full_name="Sem leitura")))
    with ready.as_user(ready.a.reception) as actor:
        blind_charge = (
            service().charge_for_appointment(actor=actor, appointment_id=other.sysid, idempotency_key="b").charge
        )
    with ready.as_user(ready.a.finance) as actor:
        blind = service().charge_appointment(actor=actor, charge_id=blind_charge.sysid)
        assert (blind.appointment_id, blind.readable, blind.code, blind.professional_name) == (
            other.sysid,
            False,
            "",
            "",
        )
        with pytest.raises(NotFound):
            service().appointment_billing(actor=actor, appointment_id=other.sysid)


def test_the_finance_reads_the_agenda_but_never_books_moves_or_cancels(ready):
    from datetime import timedelta

    from skeleton.service_api import Forbidden

    patient = new_patient(ready)
    appointment = book(ready, patient, readers=("finance",))
    scheduling = SchedulingService()
    with ready.as_user(ready.a.finance) as actor:
        (schedule,) = scheduling.schedules(actor=actor)
        assert scheduling.appointment(actor=actor, appointment_id=appointment.sysid).writable is False
        kinds = scheduling.appointment_types(actor=actor)
        with pytest.raises((Forbidden, NotFound)):
            scheduling.book(
                actor=actor,
                schedule_id=schedule.sysid,
                patient_id=patient.sysid,
                appointment_type_id=kinds[0].sysid,
                starts_at=appointment.starts_at + timedelta(hours=1),
                fit_in=True,
                idempotency_key="finance-book",
            )
        with pytest.raises((Forbidden, NotFound)):
            scheduling.reschedule(
                actor=actor,
                appointment_id=appointment.sysid,
                starts_at=appointment.starts_at + timedelta(hours=2),
                expected_revision=appointment.revision,
                idempotency_key="finance-move",
            )
        with pytest.raises((Forbidden, NotFound)):
            scheduling.cancel(
                actor=actor, appointment_id=appointment.sysid, reason="patient", expected_revision=appointment.revision
            )
    with ready.as_user(ready.a.reception) as actor:
        assert scheduling.appointment(actor=actor, appointment_id=appointment.sysid).appointment.status == "arrived"
