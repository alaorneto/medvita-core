"""The screens of the payables (#466): how to pay, several bills at once, one form for the three kinds of bill."""

import re
from datetime import timedelta

import pytest

from ..models import BillPayment
from ..service_api import FinanceService
from .helpers import prepare
from .test_payables import new_bill, new_supplier, setup_payables
from .test_payables_together import new_recurrence, two_bills
from .test_views import client_for, url

BARCODE = "34191790010104351004791020150008291070026000"


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    for side in (clinic.a, clinic.b):
        setup_payables(clinic, side)
    return clinic


def text(response):
    return response.content.decode().replace("\xa0", " ")


def bill_fields(supplier, today, **values):
    return {
        "supplier": str(supplier.sysid),
        "description": "Cadeiras da recepção",
        "category": "med_finance.expense_other",
        "amount": "3.000,00",
        "due_date": today.isoformat(),
        "idempotency_key": "new",
        **values,
    }


def test_the_list_opens_on_what_is_owed_and_searches_by_post(ready):
    first, second = two_bills(ready)
    finance = client_for(ready.a.finance)
    page = finance.get(url(ready, "bills"))
    html = text(page)
    assert [item["key"] for item in page.context["stats"]] == ["overdue", "today", "next_7", "paid"]
    assert page.context["chosen"] == "outstanding" and first.code in html and "Vence hoje" in html
    assert html.count('form="bills-pay"') == 2 and "Registrar pagamento" in html
    today = finance.get(url(ready, "bills") + f"?status=outstanding&due_to={ready.today().isoformat()}")
    assert today.context["chosen"] == "due" and first.code not in text(today) and second.code in text(today)
    found = finance.post(url(ready, "bills"), {"q": "energia do"})
    assert found.status_code == 200 and second.code in text(found) and first.code not in text(found)
    none = text(finance.post(url(ready, "bills"), {"q": "ninguém"}))
    assert "Nenhuma conta com esta busca." in none and "Confira o nome" in none


def test_marked_bills_are_paid_together_by_the_page(ready):
    first, second = two_bills(ready)
    finance = client_for(ready.a.finance)
    address = url(ready, "bills_pay")
    page = finance.get(address, {"bill": [first.sysid, second.sysid]})
    html = text(page)
    assert "Registrar 2 pagamentos" in html and "R$ 1.250,50" in html and page.context["total"] == 125050
    body = {
        "bill": [str(first.sysid), str(second.sysid)],
        "method": "pix",
        "paid_on": ready.today().isoformat(),
        "idempotency_key": "many",
    }
    for bill, amount in ((first, "1.000,00"), (second, "250,50")):
        body |= {f"{bill.sysid}-amount": amount, f"{bill.sysid}-revision": bill.revision}
    stale = finance.post(address, {**body, f"{second.sysid}-revision": second.revision + 1})
    assert stale.status_code == 400 and second.code in text(stale)
    done = finance.post(address, {**body, f"{second.sysid}-interest_amount": "2,00"}, follow=True)
    assert "2 pagamentos registrados, no total de R$ 1.252,50." in text(done)
    with ready.as_user(ready.a.finance):
        assert BillPayment.objects.count() == 2
    # Paid already, or none marked: back to the list. Not the person's to read: 404.
    assert finance.get(address, {"bill": [first.sysid]}).status_code == 302
    assert finance.get(address).status_code == 302
    assert finance.get(address, {"bill": ["x"]}).status_code == 404
    assert client_for(ready.a.reception).get(address, {"bill": [first.sysid]}).status_code == 404
    other = client_for(ready.b.finance)
    assert other.get(url(ready, "bills_pay", organization=ready.org_b), {"bill": [first.sysid]}).status_code == 404


def test_the_bill_says_how_to_pay_and_reverses_each_payment(ready):
    supplier = new_supplier(ready, pix_key="pix@imobiliaria.example")
    (bill,) = new_bill(ready, supplier, amount=50000, barcode=BARCODE)
    finance = client_for(ready.a.finance)
    html = text(finance.get(url(ready, "bill", bill.sysid)))
    assert html.index("Como pagar") < html.index('id="pay-heading"')
    assert f'data-copy="{BARCODE}"' in html and 'data-copy="pix@imobiliaria.example"' in html
    assert "Falta pagar R$ 500,00" in html
    paid = finance.post(
        url(ready, "bill_action", bill.sysid, "pay"),
        {"method": "pix", "amount": "200,00", "revision": bill.revision, "idempotency_key": "part"},
        follow=True,
    )
    assert "Falta pagar R$ 300,00 de R$ 500,00" in text(paid) and "Estornar" in text(paid)
    supplier_page = text(finance.get(url(ready, "supplier", supplier.sysid)))
    assert "R$ 300,00" in supplier_page and 'data-copy="pix@imobiliaria.example"' in supplier_page
    assert 'data-copy="pix@imobiliaria.example"' in text(finance.get(url(ready, "suppliers")))


def test_the_plan_of_installments_and_months_comes_before_posting(ready):
    supplier, today = new_supplier(ready), ready.today()
    finance = client_for(ready.a.finance)
    address = url(ready, "bill_new")
    fields = bill_fields(supplier, today, mode="installments", installments="6")
    region = finance.post(address, {**fields, "preview": "region"})
    html = text(region)
    assert "<html" not in html and "Lançar 6 parcelas" in html and html.count("R$ 500,00") == 6
    whole = finance.post(address, {**fields, "preview": "page"})
    assert whole.status_code == 200 and "Serão 6 parcelas" in text(whole)
    monthly = {**fields, "mode": "monthly", "day_of_month": str(today.day), "interval_months": "1"}
    months = text(finance.post(address, {**monthly, "preview": "region"}))
    assert "Próximas contas" in months and "Lançar conta de todo mês" in months and months.count("R$ 3.000,00") == 3
    missing = text(finance.post(address, {"mode": "installments", "preview": "region"}))
    assert "Informe o valor total" in missing
    with ready.as_user(ready.a.finance) as actor:
        assert not FinanceService().bills(actor=actor).items
    done = finance.post(address, fields, follow=True)
    assert "6 parcelas lançadas" in text(done) and "parcela 1 de 6" in text(done)
    assert "R$ 3.000,00 em 6 parcelas" in text(done)
    assert client_for(ready.a.reception).post(address, {**fields, "preview": "region"}).status_code == 404


def test_the_repeating_bill_changes_its_amount_pauses_and_warns_before_ending(ready):
    supplier, today = new_supplier(ready), ready.today()
    with ready.as_user(ready.a.finance) as actor:
        recurrence = new_recurrence(actor, supplier, today)
    finance = client_for(ready.a.finance)
    address = url(ready, "recurrence", recurrence.sysid)
    listed = text(finance.get(url(ready, "recurrences")))
    assert "Internet" in listed and f"{today:%d/%m/%Y}" in listed
    page = re.sub(r"<[^>]+>", "", text(finance.get(address)))
    assert f"Vale a partir da conta de {recurrence.next_new_due:%d/%m/%Y}" in page
    stale = finance.post(address, {"amount": "150,00", "revision": recurrence.revision + 5})
    assert stale.status_code == 400
    changed = finance.post(address, {"amount": "150,00", "revision": recurrence.revision}, follow=True)
    assert "R$ 150,00" in text(changed) and "R$ 129,90" in text(changed)
    confirm = text(finance.get(url(ready, "recurrence_end", recurrence.sysid)))
    assert "Pausar por enquanto" in confirm and "Encerrar recorrência" in confirm
    with ready.as_user(ready.a.finance) as actor:
        current = FinanceService().recurrence(actor=actor, recurrence_id=recurrence.sysid)
    paused = finance.post(address, {"status": "paused", "revision": current.revision}, follow=True)
    assert "Parada" in text(paused) and "Retomar" in text(paused)
    # Ending never happens from the page itself: it goes through the confirmation.
    with ready.as_user(ready.a.finance) as actor:
        current = FinanceService().recurrence(actor=actor, recurrence_id=recurrence.sysid)
    asked = finance.post(address, {"status": "ended", "revision": current.revision})
    assert asked.status_code == 302 and asked["Location"] == url(ready, "recurrence_end", recurrence.sysid)
    ended = finance.post(url(ready, "recurrence_end", recurrence.sysid), {"revision": current.revision}, follow=True)
    assert "Encerrada" in text(ended) and "Mudar valor" not in text(ended)
    for route in ("recurrence", "recurrence_end"):
        assert client_for(ready.a.reception).get(url(ready, route, recurrence.sysid)).status_code == 404
        outsider = client_for(ready.b.finance).get(url(ready, route, recurrence.sysid, organization=ready.org_b))
        assert outsider.status_code == 404


def test_the_bands_of_the_report_open_their_bills(ready):
    supplier, today = new_supplier(ready), ready.today()
    (late,) = new_bill(ready, supplier, key="late", due_date=today - timedelta(days=3))
    (now,) = new_bill(ready, supplier, key="now", due_date=today)
    finance = client_for(ready.a.finance)
    report = finance.get(url(ready, "payables_report"))
    assert "Vence hoje" in text(report)
    band = next(item for item in report.context["bands"] if item["band"].name == "today")
    listed = text(finance.get(url(ready, "bills") + "?" + band["query"]))
    assert now.code in listed and late.code not in listed
