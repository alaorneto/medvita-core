"""The suite in the core's global search (#315): what each profile finds, and what it never finds.

Every app registers its concepts as search providers of the core (docs/extension-points.md#busca-global).
The core's ``SearchService`` and its page run them in the person's request: the matrix below is the
one of ``test_isolation_matrix.py``, the people only in the groups of the suite's profiles and the
setups submitted as they come.
"""

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import ChargeItemInput, FinanceService
from applications.med_patients.service_api import PatientService
from applications.med_records.service_api import RecordsService
from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api.search import SearchService
from skeleton.system.search_providers import search_providers

from .journey import monday_at, new_patient, set_up
from .support import APPS

CPF = "52998224725"
PHONE = "(21) 98765-4321"


class Ready:
    """The clinic fixture plus the identifiers prepared for the test, forwarding everything else."""

    def __init__(self, clinic, records):
        self._clinic = clinic
        self.records = records

    def __getattr__(self, name):
        return getattr(self._clinic, name)


@pytest.fixture
def ready(clinic):
    a = set_up(clinic, clinic.a, pages=True)
    set_up(clinic, clinic.b, pages=True)
    patient = new_patient(clinic, clinic.a, full_name="Joana Buscável", cpf=CPF, phone=PHONE)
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
        RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
    with clinic.as_user(clinic.a.finance) as actor:
        supplier = FinanceService().add_supplier(actor=actor, name="Distribuidora Hospitalar", idempotency_key="sup")
    return Ready(
        clinic,
        {
            "patient": patient,
            "appointment": appointment,
            "charge": charge,
            "supplier": supplier,
            "schedule": a.schedule,
        },
    )


def found(ready, user, query, organization=None):
    """``{group key: ((label, url, detail), ...)}`` of what ``user`` finds for ``query``."""
    with ready.as_user(user, organization) as actor:
        results = SearchService().search(actor=actor, query=query)
    return {group.key: tuple((hit.label, hit.url, hit.detail) for hit in group.hits) for group in results.groups}


def address(ready, name, **kwargs):
    return reverse(name, kwargs={"organization_id": ready.org_a.pk, **kwargs})


def test_every_app_of_the_suite_registers_its_concepts():
    owners = {provider.owner_app for provider in search_providers()}
    assert set(APPS) <= owners


def test_each_profile_finds_the_patient_and_only_the_clinical_profiles_the_chart(ready, subtests):
    patient = ready.records["patient"]
    expected = (
        "Joana Buscável",
        address(ready, "med_patients:detail", patient_id=patient.sysid),
        patient.code,
    )
    chart = ("Joana Buscável", address(ready, "med_records:patient_section", patient_id=patient.sysid), patient.code)
    for role, reads_chart in (("reception", False), ("doctor", True), ("finance", False), ("admin", False)):
        with subtests.test(role=role):
            groups = found(ready, getattr(ready.a, role), "joana buscavel")
            assert groups["med_patients.patients"] == (expected,)
            assert ("med_records.charts" in groups) is reads_chart
            if reads_chart:
                assert groups["med_records.charts"] == (chart,)


def test_the_patient_is_found_as_the_registry_search_finds_it(ready, subtests):
    patient = ready.records["patient"]
    for query, detail in (
        (CPF, patient.code),
        (patient.code, patient.code),
        ("P" + patient.code.lstrip("P0"), patient.code),
        ("4321", f"{patient.code} · telefone final 4321"),
        ("Buscável", patient.code),
    ):
        with subtests.test(query=query):
            groups = found(ready, ready.a.reception, query)
            ((label, _url, seen),) = groups["med_patients.patients"]
            assert (label, seen) == ("Joana Buscável", detail)
    for query in ("--", "12"):  # No words left, or too few digits for a phone: nobody, never everyone.
        with subtests.test(query=query):
            assert "med_patients.patients" not in found(ready, ready.a.reception, query)


def test_appointment_and_charge_by_their_numbers(ready, subtests):
    appointment, charge = ready.records["appointment"], ready.records["charge"]
    short = "a" + appointment.code.lstrip("A0")
    for query in (appointment.code, short):
        with subtests.test(query=query):
            ((label, url, detail),) = found(ready, ready.a.reception, query)["med_scheduling.appointments"]
            assert (label, url) == (
                appointment.code,
                address(ready, "med_scheduling:appointment", appointment_id=appointment.sysid),
            )
            assert "Joana Buscável" in detail and "Agendada" in detail
    with subtests.test(query=charge.code):
        groups = found(ready, ready.a.reception, charge.code)
        ((label, url, detail),) = groups["med_finance.charges"]
        assert (label, url) == (charge.code, address(ready, "med_finance:charge", charge_id=charge.sysid))
        assert detail.startswith("Joana Buscável · ")
    with subtests.test("the doctor reads no desk"):
        assert "med_finance.charges" not in found(ready, ready.a.doctor, charge.code)


def test_schedules_by_their_name_or_their_professional(ready, subtests):
    schedule = ready.records["schedule"]
    hit = ("Agenda da Dra. Ana", address(ready, "med_scheduling:schedule", schedule_id=schedule.sysid))
    for query in ("agenda ana", "Dra. Ana", "123456"):
        with subtests.test(query=query):
            ((label, url, _detail),) = found(ready, ready.a.reception, query)["med_scheduling.schedules"]
            assert (label, url) == hit
    with subtests.test("a word that is in no schedule"):
        assert "med_scheduling.schedules" not in found(ready, ready.a.reception, "agenda bruno")


def test_suppliers_only_for_whom_reads_the_wallet(ready):
    supplier = ready.records["supplier"]
    assert found(ready, ready.a.finance, "distribuidora")["med_finance.suppliers"] == (
        ("Distribuidora Hospitalar", address(ready, "med_finance:supplier", supplier_id=supplier.sysid), ""),
    )
    assert "med_finance.suppliers" not in found(ready, ready.a.reception, "distribuidora")


def test_organization_b_finds_nothing_of_a(ready, subtests):
    queries = ("joana", CPF, ready.records["appointment"].code, ready.records["charge"].code, "distribuidora")
    for role in ("reception", "doctor", "finance", "admin"):
        for query in queries:
            with subtests.test(role=role, query=query):
                assert found(ready, getattr(ready.b, role), query, ready.org_b) == {}


def test_the_suite_turned_off_takes_its_groups_away(ready):
    # A member of the suite goes off only with the whole suite (core 0.22, tests/support.py).
    charge = ready.records["charge"]
    with ready.app_disabled("med_finance"):
        assert found(ready, ready.a.reception, charge.code) == {}
        assert found(ready, ready.a.reception, "joana") == {}
    assert "med_finance.charges" in found(ready, ready.a.reception, charge.code)
    assert "med_patients.patients" in found(ready, ready.a.reception, "joana")


def test_an_anonymized_patient_is_not_found_by_the_old_name(ready):
    other = new_patient(ready, ready.a, full_name="Teodora Esquecida")
    with ready.as_user(ready.a.admin) as admin:
        PatientService().anonymize(actor=admin, patient_id=other.sysid, expected_revision=other.revision)
    assert "med_patients.patients" not in found(ready, ready.a.reception, "teodora esquecida")


def test_the_core_page_finds_by_post_and_keeps_the_term_out_of_the_address(ready):
    patient = ready.records["patient"]
    client = Client()
    client.force_login(ready.a.reception)
    page = reverse("web:search", kwargs={"organization_id": ready.org_a.pk})
    response = client.post(page, {"q": "Joana"})
    html = response.content.decode()
    assert response.status_code == 200
    assert address(ready, "med_patients:detail", patient_id=patient.sysid) in html
    assert "Pacientes" in html and patient.code in html
    assert "Joana" not in response.request["PATH_INFO"] + response.request.get("QUERY_STRING", "")
    assert (
        address(ready, "med_patients:detail", patient_id=patient.sysid)
        not in client.get(page, {"q": "Joana"}).content.decode()
    )
