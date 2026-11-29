"""A refused form of the finance pages comes back with what was typed and the error on its field (#158)."""

import re

from ..service_api import ChargeItemInput, FinanceService
from .helpers import new_patient
from .test_views import assert_safe, client_for, ready, url  # noqa: F401 - ready is a fixture

LINK = re.compile(r'<a href="#([^"]*)">')


def links_lead_somewhere(html):
    for summary in html.split("data-error-summary")[1:]:
        for target in LINK.findall(summary.split("</div>", 1)[0]):
            assert target and f'id="{target}"' in html, target


def test_opening_the_desk_with_a_wrong_amount_keeps_it_on_the_field(ready):  # noqa: F811
    client = client_for(ready.a.reception)
    response = client.post(url(ready, "session_open"), {"opening_amount": "1,505", "idempotency_key": "o"})
    assert response.status_code == 400
    html = response.content.decode()
    assert 'value="1,505"' in html and 'href="#id_opening_amount"' in html
    links_lead_somewhere(html)
    with ready.as_user(ready.a.reception) as actor:
        assert FinanceService().current_session(actor=actor) is None


def test_a_long_reason_is_told_on_the_confirmation(ready):  # noqa: F811
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        charge = (
            FinanceService()
            .create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(description="Consulta", unit_amount=20000),),
                idempotency_key="long",
            )
            .charge
        )
    response = client_for(ready.a.reception).post(
        url(ready, "charge_action", charge.sysid, "cancel"), {"reason": "x" * 250, "revision": charge.revision}
    )
    assert response.status_code == 400
    html = response.content.decode()
    assert "Use até 200 caracteres." in html and "Cancelar a conta" in html
    assert "Informe o motivo." not in html
    with ready.as_user(ready.a.reception) as actor:
        assert FinanceService().charge(actor=actor, charge_id=charge.sysid).charge.status != "cancelled"


def test_the_error_of_an_item_says_which_item(ready):  # noqa: F811
    patient = new_patient(ready)
    free = url(ready, "charge_new") + f"?patient={patient.sysid}&mode=free"
    response = client_for(ready.a.reception).post(
        free,
        {
            "patient": patient.sysid,
            "mode": "free",
            "rows": "2",
            "idempotency_key": "items",
            "item-0-description": "Consulta",
            "item-0-unit_amount": "100,00",
            "item-0-quantity": "1",
            "item-1-description": "Curativo",
            "item-1-unit_amount": "50,00",
            "item-1-quantity": "1",
            "item-1-discount_amount": "80,00",
        },
    )
    assert response.status_code == 400
    html = response.content.decode()
    assert "Item 2 · Desconto: O desconto passa o valor do item." in html
    assert re.search(r'id="id_item-1-discount_amount_error"', html)
    assert 'value="Curativo"' in html


def test_a_wrong_date_in_the_charges_filter_is_told_on_the_filter(ready):  # noqa: F811
    """#159: never a 404; the period in the wrong order is told too."""
    client = client_for(ready.a.reception)
    wrong = client.get(url(ready, "charges"), {"due_from": "2026-13-01"})
    assert wrong.status_code == 400
    html = wrong.content.decode()
    assert "Informe uma data válida." in html and 'href="#due_from"' in html
    links_lead_somewhere(html)
    inverted = client.get(url(ready, "charges"), {"due_from": "2026-03-10", "due_to": "2026-03-01"})
    assert inverted.status_code == 400 and "Vencimento de" in inverted.content.decode()
    assert client.get(url(ready, "charges"), {"due_from": "2026-03-01"}).status_code == 200
