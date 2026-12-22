"""The organization's home of each profile (#460): the boxes, their rows and the way each row goes on.

What decides is the access of the person (its schedule, the schedules and desks it writes, the wallet,
the archive, the capability of the organization), never the name of a role. Rendered here as the browser
gets it: the page first, then each deferred box in its own request.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import unescape
from types import SimpleNamespace
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tests.journey import monday_at, new_patient, next_monday, set_up

pytestmark = pytest.mark.usefixtures("skeleton_db")

NOW = "med_scheduling.now"
MY_DAY = "med_scheduling.my_day"
PENDING = "med_patients.home_pending_box"
TO_FINISH = "med_patients.home_to_finish_box"
MONTH = "med_patients.home_month_box"


@dataclass
class Ready:
    """The clinic of the tests with what was set up in it; any other name is the clinic's own."""

    clinic: Any
    kind: Any
    schedule: Any
    patients: list
    booked: list
    at: Any

    def __getattr__(self, name):
        return getattr(self.clinic, name)


@pytest.fixture
def ready(clinic, monkeypatch):
    """Organization A with its set up and three patients on the Monday of the tests, at 08:40."""
    from applications.med_scheduling.service_api import SchedulingService

    found = set_up(clinic, clinic.a, pages=True)
    set_up(clinic, clinic.b, pages=True)
    patients = [
        new_patient(clinic, clinic.a, full_name=name, birth_date=date(1990, 1, 1))
        for name in ("Carla Modelo", "Bruno Demonstracao", "Vera Exemplo")
    ]
    booked = []
    with clinic.as_user(clinic.a.reception, clinic.org_a) as actor:
        for patient, hour in zip(patients, (8, 9, 10), strict=True):
            booked.append(
                SchedulingService().book(
                    actor=actor,
                    schedule_id=found.schedule.sysid,
                    patient_id=patient.sysid,
                    starts_at=monday_at(hour),
                    appointment_type_id=found.kind.sysid,
                    idempotency_key=uuid.uuid4().hex,
                )
            )

    def at(hour, minute=0):
        monkeypatch.setattr("django.utils.timezone.now", lambda: monday_at(hour, minute))

    at(8, 40)
    return Ready(clinic, found.kind, found.schedule, patients, booked, at)


def arrive(ready, booked):
    from applications.med_scheduling.service_api import SchedulingService

    with ready.as_user(ready.a.reception, ready.org_a) as actor:
        service = SchedulingService()
        current = service.appointment(actor=actor, appointment_id=booked.sysid).appointment
        return service.check_in(actor=actor, appointment_id=booked.sysid, expected_revision=current.revision)


def text_of(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def open_home(user, organization):
    """The page and its boxes: ``{name: html}``, each deferred one from its own request."""
    client = Client()
    client.force_login(user)
    page = client.get(reverse("web:dashboard", kwargs={"organization_id": organization.pk}))
    assert page.status_code == 200
    html = page.content.decode()
    names = dict.fromkeys(re.findall(r"dashboard/widgets/([a-z0-9_.]+)/", html))
    found = {name: box(client, organization, name) for name in names}
    return SimpleNamespace(client=client, html=html, boxes=found)


def box(client, organization, name):
    response = client.get(
        reverse("web:dashboard-widget", kwargs={"organization_id": organization.pk, "name": name}),
        headers={"X-Skeleton-Fragment": "1"},
    )
    assert response.status_code == 200, (name, response.status_code)
    return response.content.decode()


def test_the_doctor_opens_on_the_patient_in_turn_with_the_steps_of_the_encounter(ready):
    arrive(ready, ready.booked[0])
    ready.at(9, 5)
    home = open_home(ready.a.doctor, ready.org_a)
    heading = text_of(re.search(r"<h1.*?</h1>", home.html, re.S)[0])
    assert heading == "Bom dia, Dra. Ana"
    assert "3 pacientes hoje: 1 esperando, 2 por vir." in text_of(home.html)
    now = text_of(home.boxes[NOW])
    assert re.search(r"Carla Modelo, \d+ anos", now) and "espera há 25 min" in now
    # Atender is the records app's own route, a form with CSRF: the same step of the appointment page.
    attend = reverse("med_records:attend", args=(ready.org_a.pk, ready.booked[0].sysid))
    assert f'action="{attend}"' in home.boxes[NOW] and "csrfmiddlewaretoken" in home.boxes[NOW]
    day = text_of(home.boxes[MY_DAY])
    assert "Carla Modelo" not in day  # The one in turn is on top, never twice.
    assert "09:00 · Bruno Demonstracao" in day and "10:00 · Vera Exemplo" in day and "Atrasada 5 min" in day
    assert TO_FINISH in home.boxes
    # Nothing of the front desk, of the finances or of the setup.
    assert not {PENDING, MONTH, "med_scheduling.first_free", "med_finance.cash_today"} & set(home.boxes)


def test_before_anybody_arrives_the_doctor_sees_the_next_one_and_no_record_is_read(ready):
    from applications.med_records.models import AccessLog

    home = open_home(ready.a.doctor, ready.org_a)
    ready.at(8, 40)
    now = text_of(home.boxes[NOW])
    assert "Próximo paciente" in now and "Carla Modelo" in now and "ainda não chegou" in now
    with ready.as_user(ready.a.doctor, ready.org_a):
        assert not AccessLog.objects.exists()


def test_what_the_chart_says_of_the_patient_in_turn_leaves_the_line_of_the_read(ready):
    from applications.med_records.models import AccessLog
    from applications.med_records.service_api import RecordsService

    records = RecordsService()
    with ready.as_user(ready.a.doctor, ready.org_a) as actor:
        chart = records.open_chart(actor=actor, patient_id=ready.patients[0].sysid, idempotency_key="chart")
        records.add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Dipirona", severity="severe", idempotency_key="allergy"
        )
        before = AccessLog.objects.count()
    arrive(ready, ready.booked[0])
    home = open_home(ready.a.doctor, ready.org_a)
    assert "Alergia: Dipirona" in text_of(home.boxes[NOW])
    with ready.as_user(ready.a.doctor, ready.org_a) as actor:
        assert AccessLog.objects.filter(chart_id=chart.sysid, actor_id=actor.pk).count() >= max(before, 1)


def test_the_reception_opens_on_who_waits_and_what_to_resolve(ready):
    arrive(ready, ready.booked[0])
    ready.at(9, 5)
    home = open_home(ready.a.reception, ready.org_a)
    now = text_of(home.boxes[NOW])
    assert "1 paciente esperando, 1 há mais de 15 min" in now
    assert "às 10:00: Vera Exemplo, com Dra. Ana" in now
    assert reverse("med_scheduling:reception", args=(ready.org_a.pk,)) in home.boxes[NOW]
    # No clinical fact and nothing of the professional's day.
    assert "Alergia" not in now
    assert MY_DAY not in home.boxes and TO_FINISH not in home.boxes and MONTH not in home.boxes
    assert "Dra. Ana" in text_of(home.boxes["med_scheduling.first_free"])
    assert "Recebido hoje" in text_of(home.boxes["med_finance.cash_today"])


def test_the_day_before_the_reception_confirms_and_offers(ready, monkeypatch):
    sunday = monday_at(9) - timedelta(days=1)
    monkeypatch.setattr("django.utils.timezone.now", lambda: sunday)
    home = open_home(ready.a.reception, ready.org_a)
    pending = home.boxes[PENDING]
    assert "3 consultas de amanhã sem confirmar" in text_of(pending)
    assert f"date={next_monday().isoformat()}" in pending
    assert "Ninguém esperando agora" in text_of(home.boxes[NOW])


def test_a_block_over_booked_times_asks_the_reception_to_reschedule(ready):
    from applications.med_scheduling.service_api import SchedulingService

    service = SchedulingService()
    with ready.as_user(ready.a.reception, ready.org_a) as actor:
        service.add_block(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            starts_at=monday_at(9),
            ends_at=monday_at(12),
            reason="meeting",
            idempotency_key="block",
        )
        found = service.to_reschedule(actor=actor)
        assert [item.appointment.sysid for item in found] == [item.sysid for item in ready.booked[1:]]
    assert "2 pacientes para remarcar" in text_of(open_home(ready.a.reception, ready.org_a).boxes[PENDING])
    # Who only reads the schedule resolves nothing, and the other organization has none of it.
    with ready.as_user(ready.a.finance, ready.org_a) as actor:
        assert service.to_reschedule(actor=actor) == ()
    with ready.as_user(ready.b.reception, ready.org_b) as actor:
        assert service.to_reschedule(actor=actor) == ()


def test_an_open_time_somebody_on_the_waitlist_wants_is_offered(ready):
    from applications.med_scheduling.service_api import SchedulingService

    service = SchedulingService()
    with ready.as_user(ready.a.reception, ready.org_a) as actor:
        assert service.open_slot(actor=actor, date=next_monday()) is None
        service.add_to_waitlist(
            actor=actor,
            patient_id=ready.patients[0].sysid,
            earliest_date=next_monday(),
            idempotency_key="wait",
        )
        slot = service.open_slot(actor=actor, date=next_monday())
        assert slot is not None and slot.waiting == 1 and slot.schedule_id == ready.schedule.sysid
    assert "Vaga aberta hoje às" in text_of(open_home(ready.a.reception, ready.org_a).boxes[PENDING])
    with ready.as_user(ready.b.reception, ready.org_b) as actor:
        assert service.open_slot(actor=actor, date=next_monday()) is None


def _bill(ready, due, amount, description):
    from applications.med_finance.service_api import FinanceService

    service = FinanceService()
    with ready.as_user(ready.a.finance, ready.org_a) as actor:
        supplier = service.add_supplier(actor=actor, name="Imobiliaria Exemplo", idempotency_key="supplier")
        return service.create_bill(
            actor=actor,
            supplier_id=supplier.sysid,
            description=description,
            category="med_finance.expense_rent",
            amount=amount,
            due_date=due,
            issue_date=due - timedelta(days=30),
            idempotency_key=uuid.uuid4().hex,
        )


def test_the_finance_opens_on_what_is_due_with_the_action_on_the_row(ready):
    today = next_monday()
    _bill(ready, today - timedelta(days=11), 160000, "Aluguel")
    _bill(ready, today, 25000, "Material")
    _bill(ready, today + timedelta(days=2), 64000, "Exames")
    home = open_home(ready.a.finance, ready.org_a)
    assert "Financeiro de hoje" in text_of(re.search(r"<h1.*?</h1>", home.html, re.S)[0])
    pending = text_of(home.boxes[PENDING])
    assert "Aluguel: vencida há 11 dias" in pending and "Material: vence hoje" in pending and "Pagar" in pending
    week = text_of(home.boxes["med_finance.payables_week"])
    assert (
        "Imobiliaria Exemplo" in week and "Exames" in week and "Registrar pagamento" in week and "Aluguel" not in week
    )
    # No patient's day: the finance reads the schedules only for the charges.
    assert NOW not in home.boxes and MY_DAY not in home.boxes
    # The number beside "Financeiro" is of the bills overdue or of today.
    address = reverse("med_finance:home", args=(ready.org_a.pk,))
    entry = re.search(rf'<a[^>]+href="{re.escape(address)}"[^>]*>.*?</a>', home.html, re.S)
    assert entry is not None and "2" in text_of(entry[0])


def test_the_owner_sees_the_setup_the_clinic_and_the_month(ready):
    _bill(ready, next_monday() - timedelta(days=2), 160000, "Aluguel")
    home = open_home(ready.a.admin, ready.org_a)
    assert "a clínica em uma tela" in text_of(home.html)
    clinic = text_of(home.boxes["med_scheduling.clinic_today"])
    assert "Dra. Ana 3 0 0 0" in clinic and "Carla" not in clinic
    pending = text_of(home.boxes[PENDING])
    assert "1 conta a pagar vencida ou de hoje" in pending and "Ver" in pending
    month = text_of(home.boxes[MONTH])
    assert "Consultas" in month and "Recebido" in month and "Resultado" in month
    assert NOW not in home.boxes and MY_DAY not in home.boxes and "med_finance.payables_week" not in home.boxes


def test_who_attends_and_owns_the_clinic_sees_both_each_box_once(ready):
    from applications.med_scheduling.service_api import SchedulingService

    service = SchedulingService()
    with ready.as_user(ready.a.admin, ready.org_a) as admin:
        professional = service.register_professional(
            actor=admin,
            display_name="Dr. Dono",
            council_number="654321",
            council_state="SP",
            membership_user_id=ready.a.admin.pk,
            idempotency_key="owner",
        )
        service.create_schedule(
            actor=admin, name="Agenda do Dr. Dono", professional_id=professional.sysid, idempotency_key="owner-schedule"
        )
    home = open_home(ready.a.admin, ready.org_a)
    assert "Bom dia, Dr. Dono" in text_of(home.html)
    assert {NOW, MY_DAY, "med_scheduling.clinic_today", PENDING, MONTH} <= set(home.boxes)
    for name in home.boxes:
        assert len(re.findall(rf"widgets/{re.escape(name)}/", home.html)) <= 2  # The box and its way without scripts.


def test_a_box_answers_nothing_to_who_it_is_not_for(ready):
    client = Client()
    client.force_login(ready.a.finance)
    for name in (NOW, MY_DAY, "med_scheduling.clinic_today", "med_finance.cash_today"):
        url = reverse("web:dashboard-widget", kwargs={"organization_id": ready.org_a.pk, "name": name})
        response = client.get(url)
        assert response.status_code == 404 or "Carla" not in response.content.decode(), name
    other = reverse("web:dashboard-widget", kwargs={"organization_id": ready.org_b.pk, "name": NOW})
    assert client.get(other).status_code == 404


def test_the_boxes_leave_with_the_apps(ready):
    """The four apps go off together (skeleton#1150): the home is the core's own again."""
    with ready.app_disabled("med_finance"):
        home = open_home(ready.a.reception, ready.org_a)
        assert not [name for name in home.boxes if name.startswith("med_")]
        assert "med_scheduling" not in home.html.replace("apps/med_scheduling", "")
    assert NOW in open_home(ready.a.reception, ready.org_a).boxes


def test_no_query_per_patient(ready):
    """The boxes of the doctor and of the reception read the same number of times with three patients or eight."""
    from applications.med_scheduling.service_api import SchedulingService

    def count(user, name):
        client = Client()
        client.force_login(user)
        box(client, ready.org_a, name)
        with CaptureQueriesContext(connection) as captured:
            box(client, ready.org_a, name)
        # The reads of the apps: the core also refreshes its process caches when their time is over, whatever the box.
        return sorted(
            table for query in captured for table in re.findall(r'(?:FROM|JOIN) "(med_[a-z_]+)"', query["sql"])
        )

    names = ((ready.a.doctor, MY_DAY), (ready.a.reception, NOW), (ready.a.reception, "med_scheduling.first_free"))
    before = [count(*item) for item in names]
    assert all(before)
    patients = [new_patient(ready, ready.a, full_name=f"Paciente Teste {number}") for number in range(1, 4)]
    with ready.as_user(ready.a.reception, ready.org_a) as actor:
        for hour, patient in enumerate(patients, start=9):
            SchedulingService().book(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                patient_id=patient.sysid,
                starts_at=monday_at(hour, 30),
                appointment_type_id=ready.kind.sysid,
                idempotency_key=uuid.uuid4().hex,
            )
    assert [count(*item) for item in names] == before


def test_the_month_counts_only_what_the_person_reads(ready):
    from applications.med_finance.service_api import FinanceService
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.service_api import InvalidInput, NotFound

    day = next_monday()
    with ready.as_user(ready.a.admin, ready.org_a) as actor:
        found = SchedulingService().period_counts(actor=actor, start_date=day, end_date=day)
        assert (found.booked, found.completed, found.no_show, found.cancelled) == (3, 0, 0, 0)
        with pytest.raises(InvalidInput):
            SchedulingService().period_counts(actor=actor, start_date=day, end_date=day - timedelta(days=1))
    with ready.as_user(ready.a.doctor, ready.org_a) as actor:
        totals = FinanceService().period_totals(actor=actor, start=day, end=day)
        assert totals.paid is None  # The doctor reads no wallet.
    with ready.as_user(ready.b.admin, ready.org_b) as actor:
        try:
            assert SchedulingService().period_counts(actor=actor, start_date=day, end_date=day).booked == 0
        except NotFound:
            pytest.fail("B has its own practice")


def test_a_clinic_not_set_up_says_when_the_numbers_of_the_month_appear(clinic):
    client = Client()
    client.force_login(clinic.a.admin)
    shown = text_of(box(client, clinic.org_a, MONTH))
    assert "Os números aparecem com a primeira consulta ou conta." in shown
    assert "Nada precisa de você" not in shown


def test_the_system_invoice_is_a_row_of_who_sees_the_billing(clinic, monkeypatch):
    """Due in a week, with what is still to pay; the late, the paid and the far ones stay out."""
    from skeleton.service_api.billing import BillingService

    def invoice(number, days, status="open"):
        due = datetime.now(UTC) + timedelta(days=days)
        return SimpleNamespace(
            number=number, status=status, currency="BRL", total=123456, amount_paid=0, due_at=due, sysid=uuid.uuid4()
        )

    found = [invoice("F-1", -3), invoice("F-2", 5), invoice("F-3", 20), invoice("F-4", -9, "paid")]
    monkeypatch.setattr(BillingService, "list_invoices", lambda self, **_: SimpleNamespace(items=found))
    shown = text_of(open_home(clinic.a.admin, clinic.org_a).boxes[PENDING])
    assert "Fatura do sistema vence em 5 dias R$ 1.234,56 · F-2" in shown
    assert "F-1" not in shown  # The late one is in the core's own list for who pays it, never twice.
    assert "F-3" not in shown and "F-4" not in shown
    assert "Fatura" not in text_of(open_home(clinic.a.reception, clinic.org_a).boxes.get(PENDING, ""))


def test_who_pays_sees_what_is_late_to_receive_and_the_desk_that_closed_short(ready):
    from applications.med_finance.service_api import ChargeItemInput, FinanceService

    service, today = FinanceService(), next_monday()
    with ready.as_user(ready.a.reception, ready.org_a) as actor:
        opened = service.open_session(actor=actor, opening_amount=10000, idempotency_key="day")
        service.close_session(
            actor=actor, session_id=opened.sysid, counted_amount=5000, expected_revision=opened.revision, note="Falta"
        )
        service.create_charge(
            actor=actor,
            patient_id=ready.patients[0].sysid,
            items=(ChargeItemInput(description="Consulta", unit_amount=24000),),
            due_date=today - timedelta(days=12),
            idempotency_key="late",
        )
    home = open_home(ready.a.finance, ready.org_a)
    shown = text_of(home.boxes[PENDING])
    assert "1 conta a receber vencida R$ 240,00" in shown
    assert "Caixa de segunda" in shown and "Faltaram R$ 50,00 · fechado às 08:40" in shown
    assert ready.patients[0].display_name not in shown
    for address in re.findall(r'href="([^"]+)"', home.boxes[PENDING]):
        assert home.client.get(unescape(address)).status_code == 200, address


def test_who_reports_the_exams_sees_how_many_wait(ready, monkeypatch):
    from applications.med_records.service_api import RecordsService

    monkeypatch.setattr(RecordsService, "pending_report_count", lambda self, **_: 2)
    home = open_home(ready.a.doctor, ready.org_a)
    assert "2 laudos por fazer" in text_of(home.boxes[TO_FINISH])
    (address,) = re.findall(r'href="([^"]+)"', home.boxes[TO_FINISH])
    assert home.client.get(address).status_code == 200
