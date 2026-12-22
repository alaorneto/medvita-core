"""The month for the accountant (#466): what still needs a look, the files, and what other apps add to both."""

import io
import zipfile
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from skeleton.service_api import Forbidden, InvalidInput, NotFound

from .. import extension
from ..service_api import (
    FinanceService,
    MonthCheck,
    MonthFile,
    register_month_checks,
    register_month_files,
)
from .test_accounting import _grant_ledger_read, activity  # noqa: F401 - a fixture
from .test_payables import new_bill, new_supplier, setup_payables
from .test_views import client_for, url


@pytest.fixture
def month(activity):  # noqa: F811 - the fixture above
    clinic, _paid, _charge = activity
    _grant_ledger_read(clinic, "finance")
    setup_payables(clinic, clinic.a)
    with extension.isolated_providers():
        yield clinic


def period(clinic, days=0):
    end = clinic.today()
    return {"start": (end.replace(day=1) - timedelta(days=days)).isoformat(), "end": end.isoformat()}


def text(response):
    return response.content.decode().replace("\xa0", " ")


def test_what_is_pending_in_the_month(month):
    clinic, today = month, month.today()
    supplier = new_supplier(clinic)
    new_bill(clinic, supplier, amount=7700, due_date=today - timedelta(days=1))
    with clinic.as_user(clinic.a.finance) as actor:
        pending = FinanceService().month_pending(actor=actor, start=today - timedelta(days=5), end=today)
        assert (pending.overdue_bills, pending.overdue_amount) == (1, 7700)
        assert pending.open_sessions == 0  # Today's cash is still open because the day is not over.
        with pytest.raises(InvalidInput):
            FinanceService().month_pending(actor=actor, start=today, end=today - timedelta(days=1))
    with mock.patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=1)):
        with clinic.as_user(clinic.a.finance) as actor:
            later = FinanceService().month_pending(actor=actor, start=today, end=today + timedelta(days=1))
            assert later.open_sessions == 1 and later.overdue_bills == 0
    for side, person in ((clinic.a, "reception"), (clinic.a, "doctor"), (clinic.b, "finance")):
        with clinic.as_user(getattr(side, person), side.organization) as actor:
            with pytest.raises((NotFound, Forbidden)):
                FinanceService().month_pending(actor=actor, start=today, end=today)


def test_the_result_has_the_checks_and_every_file(month):
    clinic = month
    finance = client_for(clinic.a.finance)
    page = finance.get(url(clinic, "accounting_income_statement"), period(clinic))
    html = text(page)
    assert page.status_code == 200 and "Baixar tudo para a contabilidade" in html
    names = [item.filename for item in page.context["files"]]
    assert [name.split("-20")[0] for name in names] == [
        "resultado",
        "balancete",
        "lancamentos",
        "fluxo-de-caixa",
        "recebimentos",
        "pagamentos",
    ]
    archive = finance.get(url(clinic, "accounting_files"), period(clinic))
    assert archive.status_code == 200 and archive["Content-Type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(archive.content)) as files:
        assert files.namelist() == names and files.testzip() is None
        for name in names:
            alone = finance.get(url(clinic, "accounting_file", name), period(clinic))
            assert alone.content == files.read(name) and f'filename="{name}"' in alone["Content-Disposition"]
    # The book itself stays in the menu, and the pages keep answering.
    for route in ("accounting_trial_balance", "accounting_entries", "accounting_statement"):
        assert url(clinic, route) in html


def test_the_lists_of_the_month_say_when_a_reversal_counts(month):
    """The lists count a reversal on the day of the payment, the book on the day it was made (#465, #466)."""
    clinic = month
    said = "o estorno entra no dia em que foi feito"
    finance = client_for(clinic.a.finance)
    for route in ("receipts_report", "bill_payments_report"):
        assert said in text(finance.get(url(clinic, route), period(clinic))), route
    # Who does not open the book has no "Resultado" to compare with.
    assert said not in text(client_for(clinic.a.reception).get(url(clinic, "receipts_report"), period(clinic)))


def test_a_download_needs_the_book_and_a_month(month):
    clinic = month
    finance = client_for(clinic.a.finance)
    name = f"resultado-{period(clinic)['start']}-a-{period(clinic)['end']}.csv"
    routes = (url(clinic, "accounting_files"), url(clinic, "accounting_file", name))
    for route in routes:
        assert finance.get(route, period(clinic, days=40)).status_code == 404
        assert finance.get(route).status_code in (200, 404)
        for person in (clinic.a.reception, clinic.a.doctor):
            assert client_for(person).get(route, period(clinic)).status_code == 404
        assert finance.post(route).status_code == 405
    assert finance.get(url(clinic, "accounting_file", "outro.csv"), period(clinic)).status_code == 404


def test_a_long_period_comes_in_a_region(month):
    clinic = month
    finance = client_for(clinic.a.finance)
    routes = ("accounting_income_statement", "accounting_cash_flow", "accounting_trial_balance")
    for route in (*routes, "receipts_report", "bill_payments_report"):
        long = period(clinic, days=62)
        page = finance.get(url(clinic, route), long)
        assert page.status_code == 200 and page.context.get("report") is None, route
        assert "all=1" in text(page), route
        region = finance.get(url(clinic, route), {**long, "all": "1"}, HTTP_X_REQUESTED_WITH="fetch")
        assert region.status_code == 200, route


def test_other_apps_add_checks_and_files_and_a_failure_stops_the_download(month):
    clinic = month
    extra = MonthFile("notas-fiscais.xml", "Notas fiscais", lambda: b"<notas/>", detail="Do exemplo")
    broken = MonthFile("quebrado.csv", "Arquivo quebrado", lambda: 1 // 0)
    answers = {"files": [extra]}
    with mock.patch.object(extension, "check_code"):
        register_month_checks(
            "med_records.month",
            lambda *, actor, start, end: [
                MonthCheck("2 notas por enviar", "/o/x/", action="Enviar"),
                MonthCheck("Outro site", "https://example.test/x/"),
                MonthCheck("Outro host", "//example.test/x/"),
            ],
        )
        register_month_files("med_records.month", lambda *, actor, start, end: answers["files"])
    finance = client_for(clinic.a.finance)
    html = text(finance.get(url(clinic, "accounting_income_statement"), period(clinic)))
    assert "2 notas por enviar" in html and "Notas fiscais" in html
    assert "Outro site" not in html and "Outro host" not in html  # Only paths of this site are linked.
    archive = finance.get(url(clinic, "accounting_files"), period(clinic))
    with zipfile.ZipFile(io.BytesIO(archive.content)) as files:
        assert files.read("notas-fiscais.xml") == b"<notas/>"
    answers["files"] = [broken]
    refused = finance.get(url(clinic, "accounting_files"), period(clinic), follow=True)
    assert "Não foi possível montar o arquivo “Arquivo quebrado”" in text(refused)
    for name in ("Maria Silva.csv", "../x.csv", "x.exe"):
        with pytest.raises(ValueError):
            MonthFile(name, "x", lambda: b"")
