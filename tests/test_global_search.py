"""The suite in the core's global search (#315): what each profile finds, and what it never finds.

Every app registers its concepts as search providers of the core (docs/extension-points.md#busca-global).
The core's ``SearchService`` and its page run them in the person's request: the matrix below is the
one of ``test_isolation_matrix.py``, the people only in the groups of the suite's profiles and the
setups submitted as they come.
"""

from datetime import date, datetime, timedelta
from unittest import mock
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from applications.med_finance.service_api import ChargeItemInput, FinanceService
from applications.med_patients.search import search_patients
from applications.med_patients.service_api import PatientService, clinic_today
from applications.med_records.service_api import RecordsService
from applications.med_scheduling.service_api import AvailabilityRuleInput, SchedulingService
from skeleton.service_api import InvalidInput
from skeleton.service_api.search import HitBadge, SearchService
from skeleton.system.search_providers import search_providers, search_signals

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
    suite_providers = [provider for provider in search_providers() if provider.owner_app in APPS]
    owners = {provider.owner_app for provider in suite_providers}
    assert set(APPS) <= owners
    for provider in suite_providers:
        assert provider.concept, provider.name
        assert provider.resolve is not None, provider.name
    signal_names = {signal.name for signal in search_signals()}
    assert {
        "med_patients.birthday",
        "med_scheduling.patient_day",
        "med_scheduling.chart_patient_day",
        "med_scheduling.schedule_owner",
        "med_scheduling.schedule_day",
        "med_finance.patient_charges",
        "med_finance.charge_due",
        "med_finance.supplier_due",
        "med_records.own_encounter",
        "med_records.own_chart_encounter",
    } <= signal_names


def test_every_suite_provider_returns_ref_and_concept_on_every_hit(ready, subtests):
    by_name = {provider.name: provider for provider in search_providers() if provider.owner_app in APPS}
    cases = (
        ("med_patients.patients", ready.a.reception, "Joana", "med_patients.patient", ready.records["patient"].sysid),
        (
            "med_scheduling.schedules",
            ready.a.reception,
            "Agenda",
            "med_scheduling.schedule",
            ready.records["schedule"].sysid,
        ),
        (
            "med_scheduling.appointments",
            ready.a.reception,
            ready.records["appointment"].code,
            "med_scheduling.appointment",
            ready.records["appointment"].sysid,
        ),
        ("med_records.charts", ready.a.doctor, "Joana", "med_records.chart", ready.records["patient"].sysid),
        (
            "med_finance.charges",
            ready.a.reception,
            ready.records["charge"].code,
            "med_finance.charge",
            ready.records["charge"].sysid,
        ),
        (
            "med_finance.suppliers",
            ready.a.finance,
            "Distribuidora",
            "med_finance.supplier",
            ready.records["supplier"].sysid,
        ),
    )
    for name, user, term, expected_concept, expected_ref in cases:
        with subtests.test(provider=name), ready.as_user(user) as actor:
            result = by_name[name].search(actor=actor, term=term, limit=5)
            assert result.hits
            assert all(isinstance(hit.ref, UUID) and hit.concept == expected_concept for hit in result.hits)
            assert result.hits[0].ref == expected_ref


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
    assert "med_patients.patients" not in found(ready, ready.a.reception, "12")  # Too few digits for a phone.


def test_punctuation_alone_cannot_list_patients(ready):
    # Skeleton 0.34 rejects the query before dispatch. The provider also guards against a full listing.
    with pytest.raises(InvalidInput) as error:
        found(ready, ready.a.reception, "--")
    assert "q" in error.value.errors
    with ready.as_user(ready.a.reception) as actor:
        assert search_patients(actor=actor, term="--", limit=10).hits == ()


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


def _search_hits(ready, user, query, organization=None):
    with ready.as_user(user, organization) as actor:
        results = SearchService().search(actor=actor, query=query)
    return {group.key: group.hits for group in results.groups}


def _enable_every_day(ready, schedule):
    with ready.as_user(ready.a.reception) as actor:
        current = SchedulingService().schedule(actor=actor, schedule_id=schedule.sysid)
        SchedulingService().set_availability(
            actor=actor,
            schedule_id=schedule.sysid,
            rules=tuple(AvailabilityRuleInput(w, 0, 1440, date(2025, 1, 1)) for w in range(7)),
            expected_revision=current.revision,
        )


def test_scheduling_patient_day_signals_rank_and_follow_appointment_lifecycle(ready, monkeypatch):
    zone = ZoneInfo("America/Sao_Paulo")
    now_morning = datetime(2026, 12, 17, 13, 0, tzinfo=zone)
    monkeypatch.setattr(timezone, "now", lambda: now_morning.astimezone(ZoneInfo("UTC")))

    schedule = ready.records["schedule"]
    _enable_every_day(ready, schedule)
    with ready.as_user(ready.a.admin) as admin:
        (kind,) = SchedulingService().appointment_types(actor=admin)

    # Alphabetically "Maria Alice" comes before "Maria Zelia", but Maria Zelia has an appointment today.
    maria_a = new_patient(ready, ready.a, full_name="Maria Alice Sem Consulta")
    maria_z = new_patient(ready, ready.a, full_name="Maria Zelia Agendada")
    with ready.as_user(ready.a.doctor) as doctor:
        RecordsService().open_chart(actor=doctor, patient_id=maria_a.sysid)
        RecordsService().open_chart(actor=doctor, patient_id=maria_z.sysid)

    with ready.as_user(ready.a.reception) as actor:
        appt = SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=maria_z.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(2026, 12, 17, 14, 30, tzinfo=zone),
            idempotency_key="maria-today",
        )

    # 1. Booked today -> Maria Zelia rises above Maria Alice with "Consulta hoje às 14:30".
    groups = _search_hits(ready, ready.a.reception, "maria")
    hits = groups["med_patients.patients"]
    assert [hit.label for hit in hits] == ["Maria Zelia Agendada", "Maria Alice Sem Consulta"]
    assert hits[0].badges == (HitBadge("Consulta hoje às 14:30", "neutral"),)
    assert hits[1].badges == ()
    # The chart group for the doctor gets the same signal and ordering too.
    doctor_groups = _search_hits(ready, ready.a.doctor, "maria")
    assert [hit.label for hit in doctor_groups["med_records.charts"]] == [
        "Maria Zelia Agendada",
        "Maria Alice Sem Consulta",
    ]
    assert doctor_groups["med_records.charts"][0].badges == (HitBadge("Consulta hoje às 14:30", "neutral"),)

    # 2. Check-in -> "Aguardando desde 14:10" (warning), and schedule shows "1 aguardando".
    arrived_time = datetime(2026, 12, 17, 14, 10, tzinfo=zone)
    monkeypatch.setattr(timezone, "now", lambda: arrived_time.astimezone(ZoneInfo("UTC")))
    with ready.as_user(ready.a.reception) as actor:
        appt = SchedulingService().check_in(actor=actor, appointment_id=appt.sysid, expected_revision=appt.revision)
    hits = _search_hits(ready, ready.a.reception, "maria")["med_patients.patients"]
    assert hits[0].badges == (HitBadge("Aguardando desde 14:10", "warning"),)

    sched_reception = _search_hits(ready, ready.a.reception, "Agenda")["med_scheduling.schedules"][0]
    assert sched_reception.badges == (HitBadge("1 aguardando", "warning"),)
    sched_doctor = _search_hits(ready, ready.a.doctor, "Agenda")["med_scheduling.schedules"][0]
    assert sched_doctor.badges == (HitBadge("Sua agenda", "neutral"), HitBadge("1 aguardando", "warning"))

    # Palette renders the pills too.
    client = Client()
    client.force_login(ready.a.reception)
    palette = client.post(reverse("web:search-palette", kwargs={"organization_id": ready.org_a.pk}), {"q": "maria"})
    assert palette.status_code == 200
    assert "Aguardando desde 14:10" in palette.content.decode()

    # 3. Start -> "Em atendimento" (brand).
    with ready.as_user(ready.a.reception) as actor:
        appt = SchedulingService().start(actor=actor, appointment_id=appt.sysid, expected_revision=appt.revision)
    hits = _search_hits(ready, ready.a.reception, "maria")["med_patients.patients"]
    assert hits[0].badges == (HitBadge("Em atendimento", "brand"),)

    # 4. Complete -> "Atendido hoje às 14:40" (success).
    done_time = datetime(2026, 12, 17, 14, 40, tzinfo=zone)
    monkeypatch.setattr(timezone, "now", lambda: done_time.astimezone(ZoneInfo("UTC")))
    with ready.as_user(ready.a.reception) as actor:
        appt = SchedulingService().complete(actor=actor, appointment_id=appt.sysid, expected_revision=appt.revision)
    hits = _search_hits(ready, ready.a.reception, "maria")["med_patients.patients"]
    assert hits[0].badges == (HitBadge("Atendido hoje às 14:40", "success"),)

    # 5. No-show -> "Faltou hoje" (danger); cancelled -> no pill.
    with ready.as_user(ready.a.reception) as actor:
        missed = SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=maria_a.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(2026, 12, 17, 11, 0, tzinfo=zone),
            idempotency_key="maria-noshow",
        )
        SchedulingService().mark_no_show(actor=actor, appointment_id=missed.sysid, expected_revision=missed.revision)
    hits = _search_hits(ready, ready.a.reception, "Maria Alice")["med_patients.patients"]
    assert hits[0].badges == (HitBadge("Faltou hoje", "danger"),)

    maria_c = new_patient(ready, ready.a, full_name="Maria Cancelada")
    with ready.as_user(ready.a.reception) as actor:
        cancelled = SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=maria_c.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(2026, 12, 17, 16, 0, tzinfo=zone),
            idempotency_key="maria-cancel",
        )
        SchedulingService().cancel(
            actor=actor, appointment_id=cancelled.sysid, reason="patient", expected_revision=cancelled.revision
        )
    assert _search_hits(ready, ready.a.reception, "Maria Cancelada")["med_patients.patients"][0].badges == ()


def test_scheduling_own_schedule_boost_and_timezone_midnight_boundary(ready, monkeypatch):
    zone = ZoneInfo("America/Sao_Paulo")
    # 2026-12-17 22:00 São Paulo == 2026-12-18 01:00 UTC!
    now_sp = datetime(2026, 12, 17, 22, 0, tzinfo=zone)
    monkeypatch.setattr(timezone, "now", lambda: now_sp.astimezone(ZoneInfo("UTC")))

    schedule = ready.records["schedule"]
    _enable_every_day(ready, schedule)
    with ready.as_user(ready.a.admin) as admin:
        (kind,) = SchedulingService().appointment_types(actor=admin)
        other_prof = SchedulingService().register_professional(
            actor=admin, display_name="Dr. Bruno", council_number="654321", council_state="SP", idempotency_key="bruno"
        )
        other_sched = SchedulingService().create_schedule(
            actor=admin,
            name="Agenda do Dr. Bruno",
            professional_id=other_prof.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            reader_group_ids=(ready.a.groups["professionals"],),
            idempotency_key="sched-bruno",
        )
    _enable_every_day(ready, other_sched)

    # Alphabetically "Helena A" < "Helena B", but Helena B is on Dra. Ana's own schedule.
    helena_a = new_patient(ready, ready.a, full_name="Helena A Outra Agenda")
    helena_b = new_patient(ready, ready.a, full_name="Helena B Minha Agenda")
    helena_next = new_patient(ready, ready.a, full_name="Helena C Madrugada")
    with ready.as_user(ready.a.reception) as actor:
        SchedulingService().book(
            actor=actor,
            schedule_id=other_sched.sysid,
            patient_id=helena_a.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(2026, 12, 17, 23, 30, tzinfo=zone),
            idempotency_key="helena-a",
        )
        SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=helena_b.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(2026, 12, 17, 23, 30, tzinfo=zone),
            idempotency_key="helena-b",
        )
        SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=helena_next.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(2026, 12, 18, 0, 10, tzinfo=zone),
            idempotency_key="helena-next",
        )

    hits = _search_hits(ready, ready.a.doctor, "Helena")["med_patients.patients"]
    assert [hit.label for hit in hits] == [
        "Helena B Minha Agenda",
        "Helena A Outra Agenda",
        "Helena C Madrugada",
    ]
    assert hits[0].badges == (HitBadge("Consulta hoje às 23:30", "neutral"),)
    assert hits[1].badges == (HitBadge("Consulta hoje às 23:30", "neutral"),)
    assert hits[2].badges == (HitBadge("Consulta em 18/12", "neutral"),)


def test_finance_and_records_signals_and_max_weight_combination(ready):
    with ready.as_user(ready.a.reception) as actor:
        today = clinic_today(actor=actor)
    zone = ZoneInfo("America/Sao_Paulo")
    schedule = ready.records["schedule"]
    _enable_every_day(ready, schedule)
    with ready.as_user(ready.a.admin) as admin:
        (kind,) = SchedulingService().appointment_types(actor=admin)

    patient = new_patient(ready, ready.a, full_name="Roberto Pendências", birth_date=today.replace(year=1990))
    with ready.as_user(ready.a.reception) as actor:
        overdue = (
            FinanceService()
            .create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(code="C1"),),
                due_date=today - timedelta(days=3),
                idempotency_key="roberto-overdue",
            )
            .charge
        )
        due_today_charge = (
            FinanceService()
            .create_charge(
                actor=actor,
                patient_id=ready.records["patient"].sysid,
                items=(ChargeItemInput(code="C1"),),
                due_date=today,
                idempotency_key="joana-due-today",
            )
            .charge
        )
        appt = SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=kind.sysid,
            starts_at=datetime(today.year, today.month, today.day, 10, 0, tzinfo=zone),
            idempotency_key="roberto-appt",
        )
        appt = SchedulingService().check_in(actor=actor, appointment_id=appt.sysid, expected_revision=appt.revision)
        SchedulingService().start(actor=actor, appointment_id=appt.sysid, expected_revision=appt.revision)

    # Supplier bill due today -> "Pagamento vence hoje" for finance; Reception sees neither supplier nor pill.
    with ready.as_user(ready.a.finance) as actor:
        category = FinanceService().expense_categories(actor=actor)[0].code
        FinanceService().create_bill(
            actor=actor,
            supplier_id=ready.records["supplier"].sysid,
            description="Insumos",
            category=category,
            amount=10000,
            issue_date=today,
            due_date=today,
            idempotency_key="bill-today",
        )

    # Finance sees overdue charge pill on patient, overdue days on charge, due today on charge & supplier.
    # Patient has in_progress (95) + overdue charge (55) + birthday (10): top 2 pills kept, ordered by weight.
    roberto_finance = _search_hits(ready, ready.a.finance, "Roberto Pendências")["med_patients.patients"][0]
    assert roberto_finance.badges == (
        HitBadge("Em atendimento", "brand"),
        HitBadge("Conta vencida", "danger"),
    )
    assert all("R$" not in badge.text and "100" not in badge.text for badge in roberto_finance.badges)

    charge_overdue_hit = _search_hits(ready, ready.a.finance, overdue.code)["med_finance.charges"][0]
    assert charge_overdue_hit.badges == (HitBadge("Vencida há 3 dias", "danger"),)
    charge_today_hit = _search_hits(ready, ready.a.finance, due_today_charge.code)["med_finance.charges"][0]
    assert charge_today_hit.badges == (HitBadge("Vence hoje", "warning"),)
    supplier_hit = _search_hits(ready, ready.a.finance, "Distribuidora")["med_finance.suppliers"][0]
    assert supplier_hit.badges == (HitBadge("Pagamento vence hoje", "warning"),)

    # Doctor does NOT read cash desks: sees NO finance pill, sees in_progress + own encounter draft!
    with ready.as_user(ready.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
        draft = RecordsService().start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="roberto-draft")
    from applications.med_records.tests.helpers import grant_admin_reading

    grant_admin_reading(ready, ready.a)
    with ready.as_user(ready.a.admin) as admin:
        trail_before = len(RecordsService().access_log(actor=admin, chart_id=chart.sysid).items)

    doctor_groups = _search_hits(ready, ready.a.doctor, "Roberto Pendências")
    assert doctor_groups["med_patients.patients"][0].badges == (
        HitBadge("Em atendimento", "brand"),
        HitBadge("Seu atendimento em rascunho", "neutral"),
    )
    assert doctor_groups["med_records.charts"][0].badges == (
        HitBadge("Em atendimento", "brand"),
        HitBadge("Seu atendimento em rascunho", "neutral"),
    )
    # Saving a section upgrades the pill to "Pronto para assinar" (brand, 85).
    with ready.as_user(ready.a.doctor) as doctor:
        RecordsService().save_section(
            actor=doctor,
            encounter_id=draft.header.sysid,
            section_type="med_records.evolution",
            data=(("subjective", "Evolução clínica sigilosa"),),
            expected_revision=draft.header.revision,
        )
    doctor_groups = _search_hits(ready, ready.a.doctor, "Roberto Pendências")
    assert doctor_groups["med_patients.patients"][0].badges == (
        HitBadge("Em atendimento", "brand"),
        HitBadge("Pronto para assinar", "brand"),
    )
    assert doctor_groups["med_records.charts"][0].badges == (
        HitBadge("Em atendimento", "brand"),
        HitBadge("Pronto para assinar", "brand"),
    )
    # No clinical text in any badge, and searching never writes to AccessLog!
    for group_hits in doctor_groups.values():
        for hit in group_hits:
            assert all("sigilosa" not in badge.text for badge in hit.badges)
    with ready.as_user(ready.a.admin) as admin:
        trail_after = len(RecordsService().access_log(actor=admin, chart_id=chart.sysid).items)
    assert trail_after == trail_before

    # Reception and Finance never see the doctor's encounter pill.
    for role in ("reception", "finance", "admin"):
        hit = _search_hits(ready, getattr(ready.a, role), "Roberto Pendências")["med_patients.patients"][0]
        assert all("rascunho" not in b.text and "assinar" not in b.text for b in hit.badges)


def test_signal_failure_never_breaks_the_search_group(ready):
    with mock.patch(
        "applications.med_scheduling.service_api.SchedulingService.patients_day", side_effect=RuntimeError("boom")
    ):
        # Even if a signal fails, the Patients group still returns the matching patient.
        groups = _search_hits(ready, ready.a.reception, "Joana")
        assert len(groups["med_patients.patients"]) == 1


def test_scheduling_signals_read_each_batch_in_one_query(ready, subtests):
    from uuid import uuid4

    from applications.med_scheduling.search import annotate_patient_day, annotate_schedule_day, annotate_schedule_owner

    # Count domain reads separately from the core's authorization and transaction statements.
    def reads(queries):
        return sum('FROM "med_scheduling_' in q["sql"] for q in queries)

    patient = new_patient(ready, ready.a, full_name="Paciente na Espera")
    with ready.as_user(ready.a.reception) as actor:
        SchedulingService().add_to_waitlist(
            actor=actor, patient_id=patient.sysid, earliest_date=clinic_today(actor=actor), idempotency_key="waiting"
        )
    with ready.as_user(ready.a.reception) as actor:
        clinic_today(actor=actor)
        for size in (1, 20):
            with subtests.test(size=size):
                refs = (patient.sysid, *(uuid4() for _ in range(size - 1)))
                with CaptureQueriesContext(connection) as captured:
                    signals = annotate_patient_day(actor=actor, refs=refs)
                    assert signals[patient.sysid].badge == HitBadge("Na lista de espera", "warning")
                    assert annotate_patient_day(actor=actor, refs=refs[::-1]) == signals
                assert reads(captured) == 1

    with ready.as_user(ready.a.doctor) as actor:
        clinic_today(actor=actor)
        refs = (ready.records["schedule"].sysid,)
        with CaptureQueriesContext(connection) as captured:
            assert refs[0] in annotate_schedule_owner(actor=actor, refs=refs)
            annotate_schedule_day(actor=actor, refs=refs)
        assert reads(captured) == 1


def test_med_example_addon_signal_annotates_patient_when_enabled(ready):
    from applications.med_example.service_api import ExampleService
    from skeleton.testing.applications import activate_app, open_app

    patient = ready.records["patient"]
    open_app("med_example")
    activate_app("med_example", ready.org_a.pk)
    with ready.as_user(ready.a.admin) as admin:
        ExampleService().setup(
            actor=admin, writer_group_ids=(ready.a.groups["reception"],), idempotency_key="signal-example"
        )
    appointment = ready.records["appointment"]
    with ready.as_user(ready.a.reception) as actor:
        ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Texto sensível", keep=True)
        # Without the appointment: on a Monday it is 7 days ahead, and its pill (weight 30) would push
        # the note (weight 15) out of the two badges a hit shows.
        SchedulingService().cancel(
            actor=actor, appointment_id=appointment.sysid, reason="clinic", expected_revision=appointment.revision
        )
    hit = _search_hits(ready, ready.a.reception, "Joana")["med_patients.patients"][0]
    assert HitBadge("Nota de exemplo", "neutral") in hit.badges
    assert all("sensível" not in b.text for b in hit.badges)
    with ready.app_disabled("med_example"):
        hit_after = _search_hits(ready, ready.a.reception, "Joana")["med_patients.patients"][0]
        assert HitBadge("Nota de exemplo", "neutral") not in hit_after.badges
