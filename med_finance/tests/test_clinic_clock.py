"""The hours of the desk, the payments and the receipts are the clinic's (#217); the stored instant stays in UTC.

The instance runs in UTC and A's practice in São Paulo (UTC−3): a desk opened at 10:36 UTC says
"aberto desde 07:36", a payment at 11:22 UTC is at 08:22, and a receipt issued at 01:30 UTC is dated
the day before, at the clinic. B's practice is in Manaus (UTC−4) and never takes A's zone.
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_scheduling.service_api import SchedulingService

from ..service_api import ChargeItemInput, FinanceService
from .helpers import add_price, new_patient, prepare

APP_DIR = Path(__file__).resolve().parents[1]
OPENED = datetime.now(UTC).replace(hour=10, minute=36, second=0, microsecond=0)
PAID = OPENED.replace(hour=11, minute=22)
LATE = OPENED.replace(hour=1, minute=30) + timedelta(days=1)  # 22:30 of OPENED's day at the clinic.


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    add_price(clinic, "C1", 25000, side=clinic.b)
    with clinic.as_user(clinic.b.admin, clinic.org_b) as admin:
        practice = SchedulingService().practice(actor=admin)
        SchedulingService().update_practice(
            actor=admin, changes=(("timezone", "America/Manaus"),), expected_revision=practice.revision
        )
    return clinic


def at(monkeypatch, moment):
    monkeypatch.setattr("django.utils.timezone.now", lambda: moment)


def received(ready, side, monkeypatch, *, opened=OPENED, paid=PAID):
    """A desk session opened at ``opened`` and a charge paid in full, with its receipt, at ``paid``."""
    service = FinanceService()
    patient = new_patient(ready, side, full_name="Maria Relógio")
    with ready.as_user(side.reception, side.organization) as actor:
        at(monkeypatch, opened)
        session = service.open_session(actor=actor, idempotency_key="open")
        at(monkeypatch, paid)
        charge = service.create_charge(
            actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="charge"
        ).charge
        payment = service.register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method="pix",
            amount=charge.total,
            expected_revision=charge.revision,
            idempotency_key="pay",
        )
        (receipt,) = service.receipts(actor=actor).items
    return session, charge, payment, receipt


def page(ready, side, name, *args):
    client = Client()
    client.force_login(side.reception)
    response = client.get(reverse(f"med_finance:{name}", args=(side.organization.pk, *args)))
    assert response.status_code == 200, response.status_code
    return response.content.decode()


def visible(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def shown_at(html, moment):
    return re.findall(rf'<time datetime="{re.escape(moment.isoformat())}">([^<]*)</time>', html)


def test_every_page_runs_on_the_clinic_clock():
    source = (APP_DIR / "views.py").read_text(encoding="utf-8")
    assert "@tenant_page" not in source and source.count("@clinic_page()") >= 20


def test_the_desk_and_the_payment_show_the_hour_of_the_clinic(ready, monkeypatch, subtests):
    session, charge, payment, receipt = received(ready, ready.a, monkeypatch)
    day = f"{OPENED:%d/%m/%Y}"
    assert (session.opened_at, payment.received_at) == (OPENED, PAID)
    with subtests.test("the desk: open since 07:36"):
        text = visible(page(ready, ready.a, "desk"))
        assert f"Caixa aberto desde {day} 07:36" in text and "10:36" not in text
    with subtests.test("the session: opened at 07:36"):
        html = page(ready, ready.a, "session", session.sysid)
        assert all(text.endswith("07:36") for text in shown_at(html, OPENED)) and shown_at(html, OPENED)
        assert "10:36" not in visible(html)
    with subtests.test("the charge: the payment at 08:22"):
        html = page(ready, ready.a, "charge", charge.sysid)
        assert shown_at(html, PAID) and all(text.endswith("08:22") for text in shown_at(html, PAID))
        assert "11:22" not in visible(html)
    with subtests.test("the REST API keeps the instant in UTC"):
        client = Client()
        client.force_login(ready.a.reception)
        url = reverse("med_finance_api:payments", args=(ready.org_a.pk, charge.sysid))
        (item,) = client.get(url).json()["results"]
        assert datetime.fromisoformat(item["received_at"]) == PAID
        assert item["received_at"].startswith(PAID.strftime("%Y-%m-%dT11:22"))
    with subtests.test("negative: rendering changes no stored value"), ready.as_user(ready.a.reception) as actor:
        (stored,) = FinanceService().payments(actor=actor, charge_id=charge.sysid)
        assert stored.received_at == PAID and stored.received_at.utcoffset().total_seconds() == 0


def test_a_receipt_issued_after_midnight_utc_is_dated_by_the_clinic(ready, monkeypatch, subtests):
    _session, _charge, _payment, receipt = received(ready, ready.a, monkeypatch, opened=LATE, paid=LATE)
    clinic_day, utc_day = f"{OPENED:%d/%m/%Y}", f"{LATE:%d/%m/%Y}"
    # The print of a receipt not issued in this session is the "2ª via" (#215): its reprint time is the clinic's too.
    for name, expected in (("receipt", [clinic_day]), ("receipt_print", [f"{clinic_day} 22:30", clinic_day])):
        with subtests.test(name):
            html = page(ready, ready.a, name, receipt.sysid)
            assert shown_at(html, LATE) == expected and utc_day not in visible(html)


def test_organization_b_keeps_its_own_clock(ready, monkeypatch):
    received(ready, ready.b, monkeypatch)
    text = visible(page(ready, ready.b, "desk"))
    assert f"Caixa aberto desde {OPENED:%d/%m/%Y} 06:36" in text and "07:36" not in text
