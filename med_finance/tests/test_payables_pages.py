"""Pages of the accounts payable (#230-#234): who sees them, the flow by form, files and the CSV."""

import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from ..service_api import FinanceService
from .helpers import open_setup_flow, prepare
from .test_payables import new_bill, new_supplier, setup_payables
from .test_views import INLINE_SCRIPT, UNSAFE, client_for, url

PAGES = ("bills", "bill_new", "suppliers", "supplier_new", "recurrences", "payables_report", "bill_payments_report")


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    setup_payables(clinic, clinic.a)
    return clinic


def test_setup_step_creates_the_wallet_for_the_finance(clinic):
    prepare(clinic)
    admin = client_for(clinic.a.admin)
    with open_setup_flow():
        page = admin.get(url(clinic, "payables_setup"))
        assert page.status_code == 200 and "Contas a pagar" in page.content.decode()
        finance_group = str(clinic.a.groups["finance"])
        assert re.search(rf'value="{finance_group}"[^>]*checked', page.content.decode())
        response = admin.post(url(clinic, "payables_setup"), {"wallet_name": "", "writer_groups": [finance_group]})
        assert response.status_code == 302
        with clinic.as_user(clinic.a.finance) as actor:
            (wallet,) = FinanceService().wallets(actor=actor)
        assert wallet.name == "Contas a pagar" and wallet.writable
        assert client_for(clinic.a.reception).get(url(clinic, "payables_setup")).status_code == 404


def test_only_who_reads_the_wallet_sees_the_tab_and_the_pages(ready):
    finance = client_for(ready.a.finance)
    desk = finance.get(url(ready, "desk")).content.decode()
    assert "Contas a pagar" in desk and "Contas a receber" in desk
    reception = client_for(ready.a.reception)
    assert "Contas a pagar" not in reception.get(url(ready, "desk")).content.decode()
    for name in PAGES:
        page = finance.get(url(ready, name))
        assert page.status_code == 200, name
        html = page.content.decode()
        assert not INLINE_SCRIPT.search(html) and not UNSAFE.search(html), name
        assert reception.get(url(ready, name)).status_code == 404, name
        assert client_for(ready.b.finance).get(url(ready, name, organization=ready.org_b)).status_code == 404, name


def test_supplier_bill_payment_and_cancel_by_the_pages(ready):
    finance = client_for(ready.a.finance)
    response = finance.post(
        url(ready, "supplier_new"),
        {"name": "Laboratório Bom", "document": "11.222.333/0001-80", "idempotency_key": "s"},
    )
    assert response.status_code == 400 and "CPF ou CNPJ" in response.content.decode()
    response = finance.post(
        url(ready, "supplier_new"),
        {"name": "Laboratório Bom", "document": "11.222.333/0001-81", "idempotency_key": "s"},
    )
    assert response.status_code == 302
    search = finance.post(url(ready, "suppliers"), {"q": "Bom"})
    assert "Laboratório Bom" in search.content.decode()
    with ready.as_user(ready.a.finance) as actor:
        (supplier,) = FinanceService().suppliers(actor=actor)
    due = (timezone.localdate()).isoformat()
    response = finance.post(
        url(ready, "bill_new"),
        {
            "supplier": str(supplier.sysid),
            "description": "Exames",
            "category": "med_finance.expense_services",
            "amount": "1.500,00",
            "due_date": due,
            "mode": "installments",
            "installments": "2",
            "idempotency_key": "b",
        },
    )
    assert response.status_code == 302
    with ready.as_user(ready.a.finance) as actor:
        first, second = FinanceService().bills(actor=actor, supplier_id=supplier.sysid).items
    assert first.amount + second.amount == 150000
    page = finance.get(url(ready, "bill", first.sysid)).content.decode()
    assert "Parcelas" in page and first.code in page and "Registrar pagamento" in page
    response = finance.post(
        url(ready, "bill_action", first.sysid, "pay"),
        {"method": "pix", "amount": "750,00", "revision": first.revision, "idempotency_key": "p"},
    )
    assert response.status_code == 302
    paid = finance.get(url(ready, "bill", first.sysid)).content.decode()
    assert "Paga" in paid and "Estornar" in paid
    confirm = finance.get(url(ready, "bill_action", second.sysid, "cancel"))
    assert confirm.status_code == 200 and "Motivo do cancelamento" in confirm.content.decode()
    refused = finance.post(url(ready, "bill_action", second.sysid, "cancel"), {"revision": second.revision})
    assert refused.status_code == 400
    response = finance.post(
        url(ready, "bill_action", second.sysid, "cancel"), {"revision": second.revision, "reason": "Duplicada"}
    )
    assert response.status_code == 302
    assert "Duplicada" in finance.get(url(ready, "bill", second.sysid)).content.decode()
    listed = finance.get(url(ready, "bills") + "?status=outstanding").content.decode()
    assert first.code not in listed and second.code not in listed


def test_the_file_keeps_the_code_not_the_name_sent(ready, tmp_path, settings):
    settings.MEDIA_ROOT = str(tmp_path)
    supplier = new_supplier(ready)
    (bill,) = new_bill(ready, supplier)
    finance = client_for(ready.a.finance)
    upload = SimpleUploadedFile(
        "boleto Maria da Silva.pdf", b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n", "application/pdf"
    )
    response = finance.post(url(ready, "bill_action", bill.sysid, "attach"), {"file": upload})
    assert response.status_code == 302
    page = finance.get(url(ready, "bill", bill.sysid)).content.decode()
    assert f"conta-{bill.code}.pdf" in page and "Maria" not in page
    with ready.as_user(ready.a.finance) as actor:
        (attachment,) = FinanceService().bill_attachments(actor=actor, bill_id=bill.sysid)
    assert finance.get(url(ready, "bill_attachment", bill.sysid, attachment.sysid)).status_code == 302
    reception = client_for(ready.a.reception)
    assert reception.get(url(ready, "bill_attachment", bill.sysid, attachment.sysid)).status_code == 404
    wrong = SimpleUploadedFile("x.pdf", b"not a pdf at all", "application/pdf")
    assert finance.post(url(ready, "bill_action", bill.sysid, "attach"), {"file": wrong}).status_code == 400
    assert (
        client_for(ready.b.finance).get(url(ready, "bill_attachment", bill.sysid, attachment.sysid)).status_code == 404
    )


def test_bill_payments_csv_neutralizes_formulas_and_refuses_long_periods(ready):
    supplier = new_supplier(ready, name="=SUM(A1:A2) Ltda")
    (bill,) = new_bill(ready, supplier, amount=10000)
    with ready.as_user(ready.a.finance) as actor:
        service_pay = FinanceService().pay_bill(
            actor=actor,
            bill_id=bill.sysid,
            method="pix",
            amount=10000,
            expected_revision=bill.revision,
            idempotency_key="p-csv",
        )
        assert service_pay.amount == 10000
    paid_day = service_pay.paid_on.isoformat()
    finance = client_for(ready.a.finance)
    period = f"start={paid_day}&end={paid_day}"
    csv = finance.get(url(ready, "bill_payments_report_csv") + "?" + period)
    assert csv.status_code == 200
    assert "'=SUM(A1:A2) Ltda" in csv.content.decode("utf-8")
    too_long = "start=2025-01-01&end=2026-06-01"
    assert finance.get(url(ready, "bill_payments_report") + "?" + too_long).status_code == 400
    assert finance.get(url(ready, "bill_payments_report_csv") + "?" + too_long).status_code == 400


def test_recurrence_page_generates_and_the_reports_link_and_export(ready):
    supplier = new_supplier(ready)
    today = timezone.localdate()
    finance = client_for(ready.a.finance)
    response = finance.post(
        url(ready, "bill_new"),
        {
            "mode": "monthly",
            "supplier": str(supplier.sysid),
            "description": "Aluguel da sala",
            "category": "med_finance.expense_rent",
            "amount": "3.000,00",
            "day_of_month": str(today.day),
            "interval_months": "1",
            "due_date": today.isoformat(),
            "idempotency_key": "r",
        },
    )
    assert response.status_code == 302
    recurrence_page = finance.get(response["Location"]).content.decode()
    assert "Aluguel da sala" in recurrence_page and "Pausar" in recurrence_page
    report = finance.get(url(ready, "payables_report")).content.decode()
    assert "Vence hoje" in report and "R$ 3.000,00" in report.replace("\xa0", " ")
    with ready.as_user(ready.a.finance) as actor:
        (bill,) = FinanceService().bills(actor=actor).items
        payment = FinanceService().pay_bill(
            actor=actor,
            bill_id=bill.sysid,
            method="bank_transfer",
            amount=bill.amount,
            expected_revision=bill.revision,
            idempotency_key="pay",
        )
    paid_day = payment.paid_on.isoformat()
    period = f"start={paid_day}&end={paid_day}"
    page = finance.get(url(ready, "bill_payments_report") + "?" + period).content.decode()
    assert bill.code in page and "Transferência" in page
    csv = finance.get(url(ready, "bill_payments_report_csv") + "?" + period)
    assert csv["Content-Disposition"] == f'attachment; filename="pagamentos-{paid_day}-a-{paid_day}.csv"'
    body = csv.content.decode("utf-8")
    assert body.startswith("﻿Pago em;") and bill.code in body and "3000,00" in body.replace(".", "")
    assert finance.get(url(ready, "bill_payments_report") + "?start=2026-01-10&end=2026-01-01").status_code == 400


def test_who_reads_only_the_wallet_lands_on_the_bills(clinic):
    """A group given the wallet and no desk (here the doctors, as readers) opens "Financeiro" on the bills."""
    prepare(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FinanceService().setup_payables(
            actor=admin,
            writer_group_ids=(clinic.a.groups["finance"],),
            reader_group_ids=(clinic.a.groups["professionals"],),
            idempotency_key="payables",
        )
    doctor = client_for(clinic.a.doctor)
    response = doctor.get(url(clinic, "desk"))
    assert response.status_code == 302 and response["Location"] == url(clinic, "bills")
    page = doctor.get(url(clinic, "bills")).content.decode()
    assert "Nova conta a pagar" not in page


def test_rest_api_of_the_bills(ready):
    import json

    from .test_views import api

    supplier = new_supplier(ready)
    client = client_for(ready.a.finance)
    suppliers = client.get(api(ready, "suppliers") + "?active=1").json()["results"]
    assert [item["sysid"] for item in suppliers] == [str(supplier.sysid)]
    body = {
        "supplier": str(supplier.sysid),
        "description": "Energia",
        "category": "med_finance.expense_utilities",
        "amount": 45678,
        "due_date": timezone.localdate().isoformat(),
    }
    missing = client.post(api(ready, "bills"), data=json.dumps(body), content_type="application/json")
    assert missing.status_code == 400
    unknown = client.post(
        api(ready, "bills"),
        data=json.dumps({**body, "status": "paid"}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="x",
    )
    assert unknown.status_code == 400
    created = client.post(
        api(ready, "bills"), data=json.dumps(body), content_type="application/json", HTTP_IDEMPOTENCY_KEY="k"
    )
    assert created.status_code == 201, created.content
    (bill,) = created.json()["results"]
    assert bill["amount"] == 45678 and bill["code"].startswith("P")
    detail = client.get(api(ready, "bill", bill["sysid"]))
    assert detail["ETag"] == f'"{bill["revision"]}"'
    no_match = client.post(
        api(ready, "bill_payments", bill["sysid"]),
        data=json.dumps({"method": "pix", "amount": 45678}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="p",
    )
    assert no_match.status_code == 400
    paid = client.post(
        api(ready, "bill_payments", bill["sysid"]),
        data=json.dumps({"method": "pix", "amount": 45678}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="p",
        HTTP_IF_MATCH=f'"{bill["revision"]}"',
    )
    assert paid.status_code == 201, paid.content
    assert client.get(api(ready, "bill", bill["sysid"])).json()["bill"]["status"] == "paid"
    assert [item["amount"] for item in client.get(api(ready, "bill_payments", bill["sysid"])).json()["results"]] == [
        45678
    ]
    listed = client.get(api(ready, "bills") + "?status=paid").json()["results"]
    assert [item["sysid"] for item in listed] == [bill["sysid"]]
    assert client_for(ready.a.reception).get(api(ready, "bill", bill["sysid"])).status_code == 404
    outsider = client_for(ready.b.finance)
    assert outsider.get(api(ready, "bill", bill["sysid"], organization=ready.org_b)).status_code == 404
