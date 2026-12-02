"""Who reads and writes what across the four apps, organization B seeing nothing of A, apps turned off.

The people are only in the groups of the suite's access profiles, and the four setups are the pages
submitted as they come, with those groups checked (#181): the matrix is what a clinic gets by
following the setup list without choosing groups.
"""

import pytest

from applications.med_finance.service_api import ChargeItemInput, FinanceService
from applications.med_patients.service_api import PatientService
from applications.med_records.service_api import RecordsService
from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api import Conflict, Forbidden, NotFound, Unavailable
from skeleton.service_api.access import AccessService

from .journey import monday_at, new_patient, set_up
from .support import PROFILES


class Ready:
    """The clinic fixture plus the identifiers prepared for the test, forwarding everything else."""

    def __init__(self, clinic, ids):
        self._clinic = clinic
        self.ids = ids

    def __getattr__(self, name):
        return getattr(self._clinic, name)


@pytest.fixture
def ready(clinic):
    a = set_up(clinic, clinic.a, pages=True)
    set_up(clinic, clinic.b, pages=True)
    patient = new_patient(clinic, clinic.a, full_name="Paciente da Matriz")
    with clinic.as_user(clinic.a.reception) as actor:
        appointment = SchedulingService().book(
            actor=actor,
            schedule_id=a.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=a.kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="book",
        )
        charge = (
            FinanceService()
            .create_charge(
                actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="charge"
            )
            .charge
        )
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
        encounter = RecordsService().start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="e")
    with clinic.as_user(clinic.a.finance) as actor:
        supplier = FinanceService().add_supplier(actor=actor, name="Fornecedor da Matriz", idempotency_key="sup")
        (bill,) = FinanceService().create_bill(
            actor=actor,
            supplier_id=supplier.sysid,
            description="Aluguel",
            category="med_finance.expense_rent",
            amount=300000,
            due_date=monday_at(9).date(),
            idempotency_key="bill",
        )
    ids = {
        "patient": patient.sysid,
        "schedule": a.schedule.sysid,
        "appointment": appointment.sysid,
        "charge": charge.sysid,
        "supplier": supplier.sysid,
        "bill": bill.sysid,
        "chart": chart.sysid,
        "encounter": encounter.header.sysid,
    }
    return Ready(clinic, ids)


READS = {
    "patient": lambda actor, ids: PatientService().get(actor=actor, patient_id=ids["patient"]),
    "appointment": lambda actor, ids: SchedulingService().appointment(actor=actor, appointment_id=ids["appointment"]),
    # The queue of the walk-in sessions carries the priority mark: it follows the schedule, like the appointment.
    "queue": lambda actor, ids: SchedulingService().queue(
        actor=actor, schedule_id=ids["schedule"], date=monday_at(9).date()
    ),
    "chart": lambda actor, ids: RecordsService().chart(actor=actor, chart_id=ids["chart"]),
    "encounter": lambda actor, ids: RecordsService().encounter(actor=actor, encounter_id=ids["encounter"]),
    "charge": lambda actor, ids: FinanceService().charge(actor=actor, charge_id=ids["charge"]),
    "supplier": lambda actor, ids: FinanceService().supplier(actor=actor, supplier_id=ids["supplier"]),
    "bill": lambda actor, ids: FinanceService().bill(actor=actor, bill_id=ids["bill"]),
}
# Who of organization A reads each record (docs/access-model.md).
EXPECTED = {
    "reception": {"patient", "appointment", "queue", "charge"},
    "doctor": {"patient", "appointment", "queue", "chart", "encounter"},
    # The finance reads the agenda (#213), never the chart; only it (and the admin owner) reads payables (#230).
    "finance": {"patient", "appointment", "queue", "charge", "supplier", "bill"},
    # The administrator manages who reads the chart and reads it only once granted (#218).
    "admin": {"patient", "appointment", "queue", "charge", "supplier", "bill"},
}


def test_the_people_are_only_in_the_profile_groups(ready):
    with ready.as_user(ready.a.admin) as actor:
        profile_groups = {
            AccessService().profile_group(actor=actor, profile_id=profile_id).sysid for profile_id in PROFILES.values()
        }
    for role in EXPECTED:
        with ready.as_user(getattr(ready.a, role)) as actor:
            mine = {group.sysid for group in AccessService().my_groups(actor=actor)}
        assert mine and mine <= profile_groups, role


def test_who_reads_what(ready, subtests):
    for role, readable in EXPECTED.items():
        user = getattr(ready.a, role)
        for name, read in READS.items():
            with subtests.test(role=role, record=name), ready.as_user(user) as actor:
                if name in readable:
                    read(actor, ready.ids)
                else:
                    with pytest.raises(NotFound):
                        read(actor, ready.ids)


def test_organization_b_sees_nothing_of_a(ready, subtests):
    for role in ("reception", "doctor", "finance", "admin"):
        for name, read in READS.items():
            with subtests.test(role=role, record=name), ready.as_user(getattr(ready.b, role), ready.org_b) as actor:
                with pytest.raises(NotFound):
                    read(actor, ready.ids)


def test_writes_follow_the_containers(ready):
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Forbidden):
            RecordsService().open_chart(actor=actor, patient_id=ready.ids["patient"])
        # The reception works at the desk and never creates suppliers or bills (#230).
        with pytest.raises((Forbidden, NotFound)):
            FinanceService().add_supplier(actor=actor, name="Outro", idempotency_key="rec-sup")
        with pytest.raises((Forbidden, NotFound)):
            FinanceService().create_bill(
                actor=actor,
                supplier_id=ready.ids["supplier"],
                description="Aluguel",
                category="med_finance.expense_rent",
                amount=1000,
                due_date=monday_at(9).date(),
                idempotency_key="rec-bill",
            )
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(NotFound):
            FinanceService().open_session(actor=doctor, idempotency_key="x")
    with ready.as_user(ready.a.finance) as actor:
        # The finance reads the schedule and never books, moves nor cancels in it (#213).
        (current,) = SchedulingService().schedules(actor=actor)
        appointment = SchedulingService().appointment(actor=actor, appointment_id=ready.ids["appointment"])
        assert appointment.writable is False
        with pytest.raises((Forbidden, NotFound)):
            SchedulingService().book(
                actor=actor,
                schedule_id=current.sysid,
                patient_id=ready.ids["patient"],
                appointment_type_id=appointment.appointment.appointment_type_id,
                starts_at=monday_at(10),
                idempotency_key="finance-book",
            )
        with pytest.raises((Forbidden, NotFound)):
            SchedulingService().reschedule(
                actor=actor,
                appointment_id=ready.ids["appointment"],
                starts_at=monday_at(11),
                expected_revision=appointment.appointment.revision,
            )
        with pytest.raises((Forbidden, NotFound)):
            SchedulingService().cancel(
                actor=actor,
                appointment_id=ready.ids["appointment"],
                reason="patient",
                expected_revision=appointment.appointment.revision,
            )
    with ready.as_user(ready.a.reception) as actor:
        FinanceService().open_session(actor=actor, idempotency_key="open")
    with ready.as_user(ready.a.finance) as actor:
        # Who changes the desk closes the session the reception opened (#196).
        session = FinanceService().current_session(actor=actor)
        closed = FinanceService().close_session(
            actor=actor, session_id=session.sysid, counted_amount=0, expected_revision=session.revision
        )
        assert (closed.status, closed.closed_by_id) == ("closed", ready.a.finance.pk)


def test_turning_apps_off(ready, subtests):
    with ready.app_disabled("med_finance"), ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Unavailable):
            FinanceService().charges(actor=actor)
        actions = SchedulingService().appointment_actions(actor=actor, appointment_id=ready.ids["appointment"])
        assert "med_finance.collect" not in [item.code for item in actions]
        tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=ready.ids["patient"])]
        assert "med_finance.account" not in tabs
        assert SchedulingService().appointment(actor=actor, appointment_id=ready.ids["appointment"])
    with ready.app_disabled("med_records"), ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(Unavailable):
            RecordsService().chart(actor=doctor, chart_id=ready.ids["chart"])
        PatientService().get(actor=doctor, patient_id=ready.ids["patient"])


def test_a_patient_with_records_is_not_deleted(ready):
    with ready.as_user(ready.a.reception) as actor:
        patient = PatientService().get(actor=actor, patient_id=ready.ids["patient"])
        with pytest.raises(Conflict) as error:
            PatientService().delete(actor=actor, patient_id=patient.sysid, expected_revision=patient.revision)
    assert error.value.code in ("live_references", "retention")


def test_the_administrator_reads_the_chart_only_once_granted(ready):
    """#218: the role of organization administrator and the ownership of the clinic archive open no chart.

    She still manages the archive (it is listed to her, without content) and, granting herself the
    archive, reads it like any professional; organization B's administrator reads nothing of A.
    """
    records = RecordsService()
    with ready.as_user(ready.a.admin) as admin:
        assert records.archives(actor=admin) == ()
        (archive,) = records.managed_archives(actor=admin)
        assert records.charts_for_patient(actor=admin, patient_id=ready.ids["patient"]) == ()
        with pytest.raises(NotFound):
            records.chart_summary(actor=admin, chart_id=ready.ids["chart"])
        with pytest.raises(Forbidden):
            records.open_chart(actor=admin, patient_id=ready.ids["patient"])
        AccessService().grant_record_access(
            actor=admin,
            table_key="med_records.archive",
            record_id=archive.sysid,
            action="read",
            membership_user_id=admin.pk,
        )
        assert [item.sysid for item in records.archives(actor=admin)] == [archive.sysid]
        records.encounter(actor=admin, encounter_id=ready.ids["encounter"])
    with ready.as_user(ready.b.admin, ready.org_b) as admin:
        assert archive.sysid not in {item.sysid for item in records.managed_archives(actor=admin)}
        with pytest.raises(NotFound):
            records.chart(actor=admin, chart_id=ready.ids["chart"])
