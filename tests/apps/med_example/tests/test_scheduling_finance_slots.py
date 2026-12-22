"""The slots of the agenda and of the finance screens (#177), filled by apps that change neither.

"Atender" (records) and "Receber" (finance) are contributions to ``med_scheduling.appointment_actions``
and show by the state of the appointment, on its page and on the reception board, next to the
example app's own action ("Ver notas", ``slots.py``). Since #218 "Atender" shows only to the
professional of the schedule and "Receber" only to who receives at a desk: the person who sees both is
the doctor of a solo practice, who also receives (here, Dra. Ana in the group Recepção too). The example app adds, for one test at a time,
more actions and more panels of the charge and of the receipt around its own. The core's kit proves
each of its contributions in ``test_extension_points.py`` (#179).
"""

import re
from datetime import datetime, time
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from applications.med_finance.service_api import FinanceService
from applications.med_scheduling.service_api import SchedulingService
from skeleton.system.slots import SlotContribution, contribute
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.slots import isolated_slots
from tests.journey import SP, new_patient, set_up

from ..service_api import ExampleService

ICON = re.compile(r"<svg\b[^>]*>.*?</svg>", re.S)
STATES = ("scheduled", "arrived", "in_progress", "completed")


@pytest.fixture
def afternoon(monkeypatch):
    """Today at 15:00 on the practice's clock: the reception board shows today's appointments."""
    fixed = datetime.combine(timezone.localdate(timezone=SP), time(15), tzinfo=SP)
    monkeypatch.setattr("django.utils.timezone.now", lambda: fixed)
    return fixed


@pytest.fixture
def ready(clinic, afternoon):
    prepared = set_up(clinic, clinic.a)
    set_up(clinic, clinic.b)
    open_app("med_example")
    for organization in (clinic.org_a, clinic.org_b):
        activate_app("med_example", organization.pk)
    with clinic.as_user(clinic.a.admin) as admin:
        ExampleService().setup(
            actor=admin,
            writer_group_ids=(clinic.a.groups["reception"], clinic.a.groups["professionals"]),
            idempotency_key="board",
        )
    patient = new_patient(clinic, clinic.a, full_name="Paciente das Ações da Consulta")
    scheduling = SchedulingService()
    appointments = {}
    with clinic.as_user(clinic.a.reception) as actor:
        for hour, state in enumerate(STATES, start=10):
            row = scheduling.book(
                actor=actor,
                schedule_id=prepared.schedule.sysid,
                patient_id=patient.sysid,
                appointment_type_id=prepared.kind.sysid,
                starts_at=afternoon.replace(hour=hour),
                fit_in=True,
                idempotency_key=f"book-{state}",
            )
            for step in ("check_in", "start", "complete")[: STATES.index(state)]:
                row = getattr(scheduling, step)(actor=actor, appointment_id=row.sysid, expected_revision=row.revision)
            assert row.status == state
            appointments[state] = row
    return SimpleNamespace(clinic=clinic, patient=patient, appointments=appointments, org=clinic.org_a.pk)


@pytest.fixture
def solo(ready):
    """Dra. Ana also receives at the desk: she joins the group Recepção (a solo practice), for the tests of both actions."""
    _receives_too(ready.clinic)
    return ready


def _receives_too(clinic):
    """Dra. Ana joins the group Recepção."""
    clinic.add_to_groups(clinic.a.doctor, ("reception",))


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def html_of(response):
    assert response.status_code == 200, response.status_code
    return ICON.sub("", response.content.decode())


def toolbar(html):
    """The appointment page's own toolbar: the actions of other apps and the steps of the state ("" without any)."""
    start = html.find('<nav class="toolbar" aria-label="Ações">', html.index("<h1"))
    return html[start : html.index("</nav>", start)] if start >= 0 else ""


def page_of(ready, client, state):
    address = reverse("med_scheduling:appointment", args=(ready.org, ready.appointments[state].sysid))
    return html_of(client.get(address))


def route(ready, name, state):
    return reverse(name, args=(ready.org, ready.appointments[state].sysid))


def board_row(ready, html, state):
    """The reception board's row of the appointment in ``state``, found by the link to the appointment.

    The row of who arrived shows the time of the arrival under the name, not the code (#319, #462).
    """
    link = reverse("med_scheduling:appointment", args=(ready.org, ready.appointments[state].sysid))
    rows = [row for row in re.findall(r"<tr>.*?</tr>", html, re.S) if f'href="{link}"' in row]
    assert len(rows) == 1, state
    return rows[0]


def post_form(url, label, primary=False):
    kind = "btn-primary" if primary else "btn-secondary"
    return re.compile(
        rf'<form method="post" action="{re.escape(url)}"><input type="hidden" name="csrfmiddlewaretoken"[^>]*>'
        rf'<button type="submit" class="btn {kind}">{label}</button></form>'
    )


def test_atender_and_receber_follow_the_state_of_the_appointment(solo, subtests):
    ready = solo
    solo = client_for(ready.clinic.a.doctor)
    expected = {
        "scheduled": [],
        "arrived": ["med_records.attend", "med_finance.collect", "med_example.look"],
        "in_progress": ["med_records.attend", "med_finance.collect"],
        "completed": ["med_finance.collect"],
    }
    for state, codes in expected.items():
        with subtests.test("the service lists the slot's actions with the example app's own", state=state):
            with ready.clinic.as_user(ready.clinic.a.doctor) as actor:
                found = SchedulingService().appointment_actions(
                    actor=actor, appointment_id=ready.appointments[state].sysid
                )
            assert [item.code for item in found] == codes
            assert {item.code: item.icon for item in found if item.code != "med_example.look"} == {
                code: {"med_records.attend": "encounter", "med_finance.collect": "payment"}[code]
                for code in codes
                if code != "med_example.look"
            }
    attend, collect = "med_records:attend", "med_finance:collect"
    with subtests.test("scheduled: neither"):
        bar = toolbar(page_of(ready, solo, "scheduled"))
        assert "Atender" not in bar and "Receber" not in bar
    with subtests.test("arrived: Atender is the main action, after Receber and the example app's action, all by POST"):
        bar = toolbar(page_of(ready, solo, "arrived"))
        assert post_form(route(ready, attend, "arrived"), "Atender", primary=True).search(bar)
        assert post_form(route(ready, collect, "arrived"), "Receber").search(bar)
        assert post_form(route(ready, "med_example:look", "arrived"), "Ver notas").search(bar)
        assert bar.index("Receber") < bar.index("Ver notas") < bar.index("Atender")  # The main one at the end (#462).
        assert bar.count("btn-primary") == 1 and "Iniciar atendimento" not in bar
    with subtests.test("in progress: Atender and Receber"):
        bar = toolbar(page_of(ready, solo, "in_progress"))
        assert post_form(route(ready, attend, "in_progress"), "Atender", primary=True).search(bar)
        assert post_form(route(ready, collect, "in_progress"), "Receber").search(bar)
    with subtests.test("completed: only Receber, the main action"):
        bar = toolbar(page_of(ready, solo, "completed"))
        assert "Atender" not in bar
        assert post_form(route(ready, collect, "completed"), "Receber", primary=True).search(bar)
    with subtests.test("the reception receives and does not attend (#218)"):
        bar = toolbar(page_of(ready, client_for(ready.clinic.a.reception), "arrived"))
        assert "Atender" not in bar and "Receber" in bar


def test_the_reception_board_offers_them_from_the_arrival_on(solo, subtests):
    ready = solo
    html = html_of(client_for(ready.clinic.a.doctor).get(reverse("med_scheduling:reception", args=(ready.org,))))
    with subtests.test("scheduled: the desk's own steps only"):
        row = board_row(ready, html, "scheduled")
        assert "Atender" not in row and "Receber" not in row and "Registrar chegada" in row
    with subtests.test("completed with something to pay: still at the desk, which charges (#462)"):
        row = board_row(ready, html, "completed")
        assert "Falta pagar" in row and "Receber" in row and "Atender" not in row
    for state, labels in (
        ("arrived", ("Atender", "Receber", "Ver notas")),
        ("in_progress", ("Atender", "Receber")),
    ):
        with subtests.test(state=state):
            row = board_row(ready, html, state)
            for label, name in (
                ("Atender", "med_records:attend"),
                ("Receber", "med_finance:collect"),
                ("Ver notas", "med_example:look"),
            ):
                # The next step in sight, the others in "Mais ações" (#319): each a POST form with CSRF.
                form = re.compile(
                    rf'<form method="post" action="{re.escape(route(ready, name, state))}">'
                    rf'<input type="hidden" name="csrfmiddlewaretoken"[^>]*>'
                    rf'<button type="submit" class="[^"]*">(?:<svg.*?</svg>)?{label}',
                    re.S,
                )
                assert bool(form.search(row)) == (label in labels), (state, label)


def test_a_disabled_app_takes_its_action_away(solo, subtests):
    """An app outside the suite takes only its own action; a member goes off only with the whole suite (#265)."""
    ready = solo
    both = client_for(ready.clinic.a.doctor)  # Dra. Ana also receives: she sees both actions.
    board = reverse("med_scheduling:reception", args=(ready.org,))
    with (
        subtests.test("the example app off: its action goes, the suite's stay"),
        ready.clinic.app_disabled("med_example"),
    ):
        for place in (toolbar(page_of(ready, both, "arrived")), board_row(ready, html_of(both.get(board)), "arrived")):
            assert "Atender" in place and "Receber" in place and "Ver notas" not in place
    for member in ("med_records", "med_finance"):
        with subtests.test("the suite off with its member: the agenda itself is refused", member=member):
            with ready.clinic.app_disabled(member):
                assert both.get(route(ready, "med_scheduling:appointment", "arrived")).status_code == 403
                assert both.get(board).status_code == 403
                for action in ("med_records:attend", "med_finance:collect"):
                    assert both.post(route(ready, action, "arrived")).status_code == 403
    with subtests.test("on again"):
        bar = toolbar(page_of(ready, both, "arrived"))
        assert "Atender" in bar and "Receber" in bar and "Ver notas" in bar


def test_atender_still_answers_only_post_with_csrf(ready):
    address = route(ready, "med_records:attend", "arrived")
    assert client_for(ready.clinic.a.doctor).get(address).status_code == 405
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(ready.clinic.a.doctor)
    assert strict.post(address).status_code == 403


def _explode(**kwargs):
    raise RuntimeError("Nome Que Não Vai Ao Log")


def _not_when_completed(*, request, actor, appointment_id):
    """An action of the example app: disabled (``False``) once the appointment is over."""
    detail = SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
    return False if detail.appointment.status == "completed" else None


def test_an_action_of_another_app_by_the_slot_name_only(ready, subtests, caplog):
    reception = client_for(ready.clinic.a.reception)
    with isolated_slots():
        contribute(
            SlotContribution(
                slot="med_scheduling.appointment_actions",
                name="med_example.peek",
                owner_app="med_example",
                label="Espiar no exemplo",
                order=30,
                context=_not_when_completed,
                url_name="med_example:look",
                table_key="med_example.exampleboard",
            )
        )
        contribute(
            SlotContribution(
                slot="med_scheduling.appointment_actions",
                name="med_example.admin_only",
                owner_app="med_example",
                label="Só para administrar",
                order=35,
                url_name="med_example:look",
                capability="access.manage",
            )
        )
        contribute(
            SlotContribution(
                slot="med_scheduling.appointment_actions",
                name="med_example.broken",
                owner_app="med_example",
                label="Ação quebrada",
                order=40,
                context=_explode,
                url_name="med_example:look",
                method="post",
            )
        )
        with subtests.test("a get action is a link, before the main one, only with the sysid"):
            bar = toolbar(page_of(ready, reception, "arrived"))
            link = route(ready, "med_example:look", "arrived")
            assert f'<a class="btn btn-secondary" href="{link}">Espiar no exemplo</a>' in bar
            assert bar.index("Espiar no exemplo") < bar.index("Ver notas") < bar.index("Receber")
            assert "Ação quebrada" not in bar
        with subtests.test("context False: drawn disabled"):
            bar = toolbar(page_of(ready, reception, "completed"))
            assert '<button type="button" class="btn btn-secondary" disabled>Espiar no exemplo</button>' in bar
        with subtests.test("the board draws it too"):
            html = html_of(reception.get(reverse("med_scheduling:reception", args=(ready.org,))))
            row = board_row(ready, html, "arrived")
            assert "Espiar no exemplo" in row and "Ação quebrada" not in row
        with subtests.test("the gate: a capability the reception lacks hides the action"):
            with ready.clinic.as_user(ready.clinic.a.doctor) as actor:
                found = SchedulingService().appointment_actions(
                    actor=actor, appointment_id=ready.appointments["arrived"].sysid
                )
            # The service runs no context: the broken action is left out by the screens only. The doctor
            # attends and does not receive (#218): no "Receber".
            assert [item.code for item in found] == [
                "med_records.attend",
                "med_example.peek",
                "med_example.broken",
                "med_example.look",
            ]
            assert "Só para administrar" not in toolbar(page_of(ready, reception, "arrived"))
        with subtests.test("organization B reaches no appointment of A"):
            foreign = reverse(
                "med_scheduling:appointment", args=(ready.clinic.org_b.pk, ready.appointments["arrived"].sysid)
            )
            assert client_for(ready.clinic.b.reception).get(foreign).status_code == 404
    # The core's own record keeps the traceback for the error tracker: the fields are what goes to the log.
    fields = [
        {key: value for key, value in record.__dict__.items() if key not in ("exc_info", "exc_text")}
        for record in caplog.records
    ]
    logged = " ".join(f"{record.getMessage()} {values}" for record, values in zip(caplog.records, fields, strict=True))
    assert "med_example.broken" in logged and "Nome Que" not in logged


def _paid_charge(ready):
    """A charge of the example app, confirmed and paid in cash with its receipt."""
    finance = FinanceService()
    with ready.clinic.as_user(ready.clinic.a.reception) as actor:
        charge_id = ExampleService().bill(
            actor=actor, patient_id=ready.patient.sysid, amount=8000, key="painel-1", idempotency_key="bill"
        )
        charge = finance.charge(actor=actor, charge_id=charge_id).charge
        if charge.status == "draft":
            charge = finance.confirm_charge(actor=actor, charge_id=charge_id, expected_revision=charge.revision).charge
        if finance.current_session(actor=actor) is None:
            finance.open_session(actor=actor, idempotency_key="session")
        finance.register_payment(
            actor=actor,
            charge_id=charge_id,
            method="cash",
            amount=8000,
            expected_revision=charge.revision,
            idempotency_key="pay",
        )
        receipt = finance.receipts(actor=actor, charge_id=charge_id).items[0]
    return charge_id, receipt


def _situation(*, request, actor, charge_id):
    return {"situation": "Emitida"}


def _receipt_notes(*, request, actor, receipt_id):
    return {"note_count": 3}


def test_the_charge_and_receipt_panels_take_their_place_by_order(ready, subtests):
    charge_id, receipt = _paid_charge(ready)
    charge_page = reverse("med_finance:charge", args=(ready.org, charge_id))
    receipt_page = reverse("med_finance:receipt", args=(ready.org, receipt.sysid))
    reception = client_for(ready.clinic.a.reception)
    with subtests.test("without added contributions: the example app's own panels"):
        html = html_of(reception.get(charge_page))
        assert re.findall(r'data-panel="([a-z_.]+)"', html) == ["med_example.fiscal", "med_example.fiscal_side"]
        assert f"Situação de exemplo: Pendente · {charge_id}" in html
        html = html_of(reception.get(receipt_page))
        assert re.findall(r'data-panel="([a-z_.]+)"', html) == ["med_example.receipt"]
    with isolated_slots():
        for slot, name, order, context, template in (
            ("med_finance.charge_panels", "med_example.early_charge", 10, _situation, "charge_panel"),
            ("med_finance.charge_panels", "med_example.late_charge", 200, _situation, "charge_panel"),
            ("med_finance.receipt_panels", "med_example.early_receipt", 10, _receipt_notes, "summary_panel"),
            ("med_finance.receipt_panels", "med_example.broken_receipt", 20, _explode, "summary_panel"),
        ):
            contribute(
                SlotContribution(
                    slot=slot,
                    name=name,
                    owner_app="med_example",
                    label=f"Painel {name}",
                    order=order,
                    context=context,
                    template=f"med_example/{template}.html",
                    table_key="med_example.exampleboard",
                )
            )
        with subtests.test("charge: the added panels around the example app's own, by order, with the sysid"):
            html = html_of(reception.get(charge_page))
            assert re.findall(r'data-panel="([a-z_.]+)"', html) == [
                "med_example.early_charge",
                "med_example.fiscal",
                "med_example.late_charge",
                "med_example.fiscal_side",  # The column beside the charge (#465).
            ]
            assert html.count(f"Situação de exemplo: Emitida · {charge_id}") == 2
        with subtests.test("receipt: the added panel before the example app's link; the broken one is hidden"):
            html = html_of(reception.get(receipt_page))
            assert re.findall(r'data-panel="([a-z_.]+)"', html) == ["med_example.early_receipt", "med_example.receipt"]
            assert '<p class="example-panel">Notas: 3</p>' in html and "Painel med_example.broken" not in html
        with subtests.test("only who reads the cash desk: the doctor gets 404"):
            doctor = client_for(ready.clinic.a.doctor)
            assert doctor.get(charge_page).status_code == 404 and doctor.get(receipt_page).status_code == 404
        with subtests.test("app disabled: none of its panels"), ready.clinic.app_disabled("med_example"):
            for address in (charge_page, receipt_page):
                html = html_of(reception.get(address))
                assert "data-panel=" not in html and "med_example" not in html
