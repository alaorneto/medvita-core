"""The finance pages pressed as a browser presses them (#212, #213, #215).

Kept outside the app package: the form submitter (med_records/tests/browser.py) belongs to the
records app's tests, which an app's own tests do not import (check E019).
"""

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import ChargeItemInput, FinanceService
from applications.med_finance.templatetags.med_finance_format import brl
from applications.med_finance.tests.helpers import add_price, book, new_patient, prepare
from applications.med_records.tests.browser import submit


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    return clinic


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args, organization=None):
    return reverse(f"med_finance:{name}", args=((organization or ready.org_a).pk, *args))


def page(client, address):
    response = client.get(address)
    assert response.status_code == 200, response.status_code
    return response.content.decode()


def test_the_finance_changes_a_price_from_a_day_on_as_in_the_browser(ready):
    """E1: Consulta from R$ 350,00 to R$ 380,00 from today, on the page of "Alterar preço" (#239)."""
    finance = client_for(ready.a.finance)
    with ready.as_user(ready.a.finance) as actor:
        item = FinanceService().add_price_item(
            actor=actor, code="consulta", description="Consulta médica", amount=35000, idempotency_key="consulta"
        )
    listing = page(finance, url(ready, "settings_prices"))
    assert url(ready, "settings_price", item.sysid) in listing and "Alterar preço" in listing
    assert 'placeholder="consulta"' in page(finance, url(ready, "settings_price_new"))
    html = page(finance, url(ready, "settings_price", item.sysid))
    assert "Histórico de preços" in html and "Inclusão do item" in html
    assert url(ready, "settings_price_change", item.sysid) in html
    today = ready.today()  # The clinic's day (#217), the page's.
    done = submit(
        finance,
        url(ready, "settings_price_change", item.sysid),
        "Alterar preço",
        {"amount": "380,00", "valid_from": today.isoformat()},
    )
    assert done.status_code == 302, done.status_code
    after = page(finance, done["Location"])
    assert brl(38000) in after and brl(35000) in after and "Preço alterado para" in after
    with ready.as_user(ready.a.reception) as actor:
        assert FinanceService().price_for(actor=actor, code="consulta").amount == 38000
    # A date before the latest vigency comes back on its field, nothing recorded.
    refused = finance.post(
        url(ready, "settings_price_change", item.sysid),
        {"amount": "390,00", "valid_from": "2020-01-01", "idempotency_key": "past"},
    )
    assert refused.status_code == 400
    assert "Use uma data igual ou depois da última vigência" in refused.content.decode()
    negative = finance.post(
        url(ready, "settings_price_change", item.sysid),
        {"amount": "-1,00", "valid_from": today.isoformat(), "idempotency_key": "n"},
    )
    assert negative.status_code == 400 and "O valor não pode ser negativo." in negative.content.decode()
    with ready.as_user(ready.a.finance) as actor:
        assert len(FinanceService().price_history(actor=actor, item_id=item.sysid)) == 2


def test_a_deactivated_item_is_reactivated_after_a_confirmation(ready):
    finance = client_for(ready.a.finance)
    with ready.as_user(ready.a.finance) as actor:
        (item,) = FinanceService().price_items(actor=actor)
        FinanceService().update_price_item(
            actor=actor, item_id=item.sysid, changes=(("is_active", False),), expected_revision=item.revision
        )
    listing = page(finance, url(ready, "settings_prices"))
    assert url(ready, "settings_price_reactivate", item.sysid) in listing
    asked = page(finance, url(ready, "settings_price_reactivate", item.sysid))
    assert "Reativar o item" in asked and "volta a entrar em contas novas" in asked
    done = submit(finance, url(ready, "settings_price_reactivate", item.sysid), "Reativar o item")
    assert done.status_code == 302
    assert "Item reativado." in finance.get(done["Location"]).content.decode()
    with ready.as_user(ready.a.reception) as actor:
        assert FinanceService().price_for(actor=actor, code="C1").amount == 25000
    # Active again: nothing left to reactivate.
    assert finance.get(url(ready, "settings_price_reactivate", item.sysid)).status_code == 404


# ------------------------------------------------------------------ the charge of the appointment (#213)


def seen(ready, patient, **values):
    """An appointment of the patient seen by the doctor ("Realizada"), on a schedule the finance reads."""
    from applications.med_scheduling.service_api import SchedulingService

    appointment = book(ready, patient, readers=("finance",), **values)
    with ready.as_user(ready.a.doctor) as actor:
        return SchedulingService().complete(
            actor=actor, appointment_id=appointment.sysid, expected_revision=appointment.revision
        )


def test_receber_on_the_appointment_asks_before_creating_the_charge(ready):
    """B10: "Receber" shows the item and the price, then creates the charge linked to the appointment."""
    patient = new_patient(ready, full_name="Fernanda Receber")
    appointment = book(ready, patient)
    reception = client_for(ready.a.reception)
    appointment_page = reverse("med_scheduling:appointment", args=(ready.org_a.pk, appointment.sysid))
    asked = submit(reception, appointment_page, "Receber")
    assert asked.status_code == 200
    html = asked.content.decode()
    assert "Criar a conta" in html and "1x Consulta C1" in html and brl(25000) in html
    with ready.as_user(ready.a.reception) as actor:
        assert not FinanceService().charges(actor=actor, patient_id=patient.sysid).items
    from applications.med_records.tests.browser import payload

    action, data = payload(html, "Criar a conta")
    done = reception.post(action or url(ready, "collect", appointment.sysid), data)
    assert done.status_code == 302 and "/charges/" in done["Location"]
    charge_page = page(reception, done["Location"])
    assert "Conta a receber criada." in charge_page and "Consulta de origem" in charge_page
    assert appointment.code in charge_page and "Dra. Ana" in charge_page and "CRM-SP 123456" in charge_page
    with ready.as_user(ready.a.reception) as actor:
        (charge,) = FinanceService().charges(actor=actor, patient_id=patient.sysid).items
    assert charge.appointment_id == appointment.sysid


def test_the_finance_sees_what_was_seen_and_not_billed_and_bills_it(ready):
    """E3, E4: the finance reads the agenda, lists the appointments seen without a charge and bills one."""
    patient = new_patient(ready, full_name="Roberto Sem Conta")
    appointment = seen(ready, patient)
    finance = client_for(ready.a.finance)
    day = page(
        finance, reverse("med_scheduling:day", args=(ready.org_a.pk,)) + f"?date={appointment.starts_at:%Y-%m-%d}"
    )
    assert appointment.code in day or "Roberto Sem Conta" in day
    desk = page(finance, url(ready, "desk"))
    assert "Atendimentos realizados sem conta" in desk and appointment.code in desk and "Roberto Sem Conta" in desk
    asked = submit(finance, url(ready, "desk"), f"Gerar a conta {appointment.code}")
    assert asked.status_code == 200 and "Criar a conta" in asked.content.decode()
    from applications.med_records.tests.browser import payload

    action, data = payload(asked.content.decode(), "Criar a conta")
    assert data["back"] == "desk"
    done = finance.post(action or url(ready, "collect", appointment.sysid), data)
    assert done.status_code == 302
    charge_page = page(finance, done["Location"])
    assert "Conta a receber criada." in charge_page
    assert reverse("med_scheduling:appointment", args=(ready.org_a.pk, appointment.sysid)) in charge_page
    assert appointment.code not in page(finance, url(ready, "desk")).split("Atendimentos realizados sem conta")[1]


def test_the_new_charge_lists_the_patient_appointments_and_links_the_one_chosen(ready):
    patient = new_patient(ready, full_name="Paciente da Nova Conta")
    appointment = seen(ready, patient)
    finance = client_for(ready.a.finance)
    with ready.as_user(ready.a.finance) as actor:
        FinanceService().open_session(actor=actor, idempotency_key="open")
    new = url(ready, "charge_new") + f"?patient={patient.sysid}"
    html = page(finance, new)
    assert "Atendimentos realizados sem conta" in html and f'value="{appointment.sysid}"' in html
    done = submit(
        finance,
        new,
        "Criar e confirmar a conta",
        {"item-0-code": "C1", "item-0-quantity": "1", "appointment": str(appointment.sysid)},
    )
    assert done.status_code == 302, done.status_code
    with ready.as_user(ready.a.finance) as actor:
        (charge,) = FinanceService().charges(actor=actor, patient_id=patient.sysid).items
    assert charge.appointment_id == appointment.sysid
    # A second charge of the same appointment names the first and creates nothing.
    again = finance.post(
        new,
        {
            "patient": patient.sysid,
            "mode": "table",
            "rows": 1,
            "item-0-code": "C1",
            "item-0-quantity": 1,
            "appointment": str(appointment.sysid),
            "idempotency_key": "second",
        },
    )
    assert again.status_code == 400
    assert f"A consulta {appointment.code} já tem a conta {charge.code}." in again.content.decode()
    with ready.as_user(ready.a.finance) as actor:
        assert len(FinanceService().charges(actor=actor, patient_id=patient.sysid).items) == 1


def test_the_finance_has_no_booking_action_on_the_agenda(ready):
    patient = new_patient(ready)
    appointment = book(ready, patient, readers=("finance",))
    finance = client_for(ready.a.finance)
    detail = page(finance, reverse("med_scheduling:appointment", args=(ready.org_a.pk, appointment.sysid)))
    assert appointment.code in detail
    cancel = reverse("med_scheduling:cancel", args=(ready.org_a.pk, appointment.sysid))
    assert finance.post(cancel, {"reason": "patient", "revision": appointment.revision}).status_code in (403, 404)
    from applications.med_scheduling.service_api import SchedulingService

    with ready.as_user(ready.a.reception) as actor:
        assert SchedulingService().appointment(actor=actor, appointment_id=appointment.sysid).appointment.status == (
            "arrived"
        )


# ------------------------------------------------------------------ receipts and searches (#215)


def test_the_first_print_is_the_original_and_the_next_ones_the_second_copy(ready):
    """B12, E6: receive by the page, print the original, reprint the "2ª via"."""
    patient = new_patient(ready, full_name="Mariana Recibo", cpf="39053344705")
    reception = client_for(ready.a.reception)
    with ready.as_user(ready.a.reception) as actor:
        FinanceService().open_session(actor=actor, idempotency_key="open")
        charge = FinanceService().create_charge(
            actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="c"
        )
    received = submit(
        reception,
        url(ready, "charge", charge.charge.sysid),
        "Receber e emitir recibo",
        {"method": "credit_card", "amount": "100,00", "installments": "2"},
    )
    assert received.status_code == 302 and "/receipts/" in received["Location"]
    receipt_page = page(reception, received["Location"])
    assert "390.533.447-05" in receipt_page and "em 2 parcelas" in receipt_page
    assert "Pagamento parcial da conta" in receipt_page and brl(15000) in receipt_page
    receipt_id = received["Location"].rstrip("/").split("/")[-1]
    original = page(reception, url(ready, "receipt_print", receipt_id))
    assert "2ª via" not in original and "Assinatura de quem recebeu" in original
    copy = page(reception, url(ready, "receipt_print", receipt_id))
    assert "2ª via" in copy and "Segunda via impressa em" in copy
    # Another person, another session: the second copy too.
    assert "2ª via" in page(client_for(ready.a.finance), url(ready, "receipt_print", receipt_id))


def test_charges_and_receipts_are_searched_by_post_never_in_the_address(ready):
    patient = new_patient(ready, full_name="Fernanda Procura", cpf="39053344705")
    other = new_patient(ready, full_name="Roberto Outro")
    with ready.as_user(ready.a.reception) as actor:
        FinanceService().open_session(actor=actor, idempotency_key="open")
        mine = FinanceService().create_charge(
            actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="m"
        )
        theirs = FinanceService().create_charge(
            actor=actor, patient_id=other.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="t"
        )
        FinanceService().register_payment(
            actor=actor,
            charge_id=mine.charge.sysid,
            method="pix",
            amount=25000,
            expected_revision=mine.charge.revision,
            idempotency_key="p",
        )
        (receipt,) = FinanceService().receipts(actor=actor, charge_id=mine.charge.sysid).items
    finance = client_for(ready.a.finance)
    found = finance.post(url(ready, "charges"), {"q": patient.code})
    assert found.status_code == 200
    html = found.content.decode()
    assert mine.charge.code in html and theirs.charge.code not in html
    assert patient.code not in found.request["PATH_INFO"] and "q=" not in found.request.get("QUERY_STRING", "")
    by_number = finance.post(url(ready, "charges"), {"q": f"c{int(theirs.charge.code[1:])}"}).content.decode()
    assert theirs.charge.code in by_number and mine.charge.code not in by_number
    by_cpf = finance.post(url(ready, "charges"), {"q": "390.533.447-05"}).content.decode()
    assert mine.charge.code in by_cpf and theirs.charge.code not in by_cpf
    listing = page(finance, url(ready, "receipts"))
    assert receipt.number in listing and "Fernanda Procura" in listing
    searched = finance.post(url(ready, "receipts"), {"q": receipt.number})
    assert searched.status_code == 200 and receipt.number in searched.content.decode()
    nothing = finance.post(url(ready, "receipts"), {"q": "Roberto Outro"}).content.decode()
    assert receipt.number not in nothing and "Nenhum recibo com esta busca." in nothing
    wrong = finance.post(url(ready, "receipts"), {"q": "", "issued_from": "2026-12-10", "issued_to": "2026-12-01"})
    assert wrong.status_code == 400
    assert client_for(ready.a.doctor).get(url(ready, "receipts")).status_code == 404
    outsider = client_for(ready.b.finance).post(url(ready, "receipts", organization=ready.org_b), {"q": receipt.number})
    # The term comes back in its field only; organization B has no receipt of A.
    assert "Nenhum recibo com esta busca." in outsider.content.decode()
