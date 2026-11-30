"""The charge and the cash session read on the grid of their forms, and every collected datum shown (#162)."""

from __future__ import annotations

from ..service_api import ChargeItemInput, FinanceService
from .helpers import new_patient
from .test_views import assert_safe, client_for, ready, url

__all__ = ["ready"]


def test_the_charge_shows_the_payer_and_the_card_authorization(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        FinanceService().open_session(actor=actor, idempotency_key="session")
        charge = (
            FinanceService()
            .create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(description="Consulta", unit_amount=20000),),
                payer_name="Empresa Pagadora",
                payer_document="11222333000181",
                confirm=True,
                idempotency_key="charge",
            )
            .charge
        )
    client = client_for(ready.a.reception)
    paid = client.post(
        url(ready, "charge_action", charge.sysid, "pay"),
        {
            "method": "credit_card",
            "amount": "200,00",
            "installments": "1",
            "authorization_code": "AB12",
            "revision": charge.revision,
            "idempotency_key": "pay",
        },
    )
    assert paid.status_code == 302
    html = assert_safe(client.get(url(ready, "charge", charge.sysid)))
    assert '<h2 class="form-section-title">Pagador</h2>' in html
    assert '<div class="field field-span-8"><dt>Pagador</dt><dd>Empresa Pagadora</dd></div>' in html
    assert '<div class="field field-span-4"><dt>CPF ou CNPJ do pagador</dt><dd>11222333000181</dd></div>' in html
    assert 'autorização <span translate="no">AB12</span>' in html


def test_the_session_reads_its_opening_in_the_field_of_the_form(ready):
    with ready.as_user(ready.a.reception) as actor:
        session = FinanceService().open_session(actor=actor, opening_amount=5000, idempotency_key="session")
    html = assert_safe(client_for(ready.a.reception).get(url(ready, "session", session.sysid)))
    assert '<h2 class="form-section-title">Abertura</h2>' in html
    assert "<dt>Dinheiro na gaveta</dt><dd>R$ 50,00</dd>" in html
    assert "Fechamento" not in html
