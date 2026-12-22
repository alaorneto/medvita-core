"""The receipts report by period, method, professional and kind, with its CSV (#216)."""

from __future__ import annotations

import csv
import html as markup
import io
import re
from datetime import UTC, date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from skeleton.service_api import InvalidInput, NotFound

from ..service_api import ChargeItemInput, FinanceService
from .helpers import add_price, book, new_patient, prepare

SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    add_price(clinic, "BIO", 12000)
    with clinic.as_user(clinic.a.reception) as actor:
        service().open_session(actor=actor, idempotency_key="open")
    return clinic


def charge(ready, key, items, *, patient=None, appointment=None):
    patient = patient or new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        if appointment is not None:
            return (
                service()
                .charge_for_appointment(actor=actor, appointment_id=appointment.sysid, idempotency_key=key)
                .charge
            )
        return service().create_charge(actor=actor, patient_id=patient.sysid, items=items, idempotency_key=key).charge


def pay(ready, row, method, amount, key):
    with ready.as_user(ready.a.reception) as actor:
        current = service().charge(actor=actor, charge_id=row.sysid).charge
        return service().register_payment(
            actor=actor,
            charge_id=row.sysid,
            method=method,
            amount=amount,
            expected_revision=current.revision,
            idempotency_key=key,
            issue_receipt=False,
        )


def month(day):
    first = day.replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


@pytest.fixture
def activity(ready):
    """A day of the desk: an appointment's charge, a mixed charge paid in two methods, a reversal and a cancellation."""
    patient = new_patient(ready, full_name="Roberto Relatório", cpf="39053344705")
    appointment = book(ready, patient, readers=("finance",))
    seen = charge(ready, "seen", (), appointment=appointment)
    pay(ready, seen, "pix", 25000, "seen-pix")
    mixed = charge(
        ready,
        "mixed",
        (
            ChargeItemInput(code="C1"),
            ChargeItemInput(code="BIO"),
            ChargeItemInput(description="Taxa Roberto", unit_amount=3000),
        ),
        patient=patient,
    )
    pay(ready, mixed, "cash", 10000, "mixed-cash")
    pay(ready, mixed, "credit_card", 30000, "mixed-card")
    wrong = pay(ready, charge(ready, "wrong", (ChargeItemInput(code="C1"),)), "debit_card", 25000, "wrong-debit")
    dropped = charge(ready, "dropped", (ChargeItemInput(code="BIO"),))
    with ready.as_user(ready.a.reception) as actor:
        service().reverse_payment(
            actor=actor, payment_id=wrong.sysid, reason="Cobrado errado", expected_revision=wrong.revision
        )
        service().cancel_charge(
            actor=actor, charge_id=dropped.sysid, reason="Desistência", expected_revision=dropped.revision
        )
    return patient


def test_the_month_adds_up_to_its_days_and_each_breakdown_to_the_net(ready, activity):
    start, end = month(ready.today())
    with ready.as_user(ready.a.reception) as actor:
        report = service().receipts_report(actor=actor, start=start, end=end)
        days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
        summaries = [service().daily_summary(actor=actor, date=day) for day in days]
    assert (report.gross, report.reversed, report.net) == (90000, 25000, 65000)
    assert report.net == sum(item.received for item in summaries)
    assert report.reversed == sum(item.reversed for item in summaries)
    assert report.gross == sum(item.gross for item in summaries)
    for breakdown in (report.by_method, report.by_professional, report.by_kind):
        assert sum(item.amount for item in breakdown) == report.net
    assert {(item.method, item.amount) for item in report.by_method} == {
        ("pix", 25000),
        ("cash", 10000),
        ("credit_card", 30000),
    }
    professionals = {item.label: item.amount for item in report.by_professional}
    assert professionals == {"Dra. Ana": 25000, "Sem atendimento": 40000}
    kinds = {item.key: (item.label, item.amount) for item in report.by_kind}
    # The mixed charge (250 + 120 + 30) paid 400: split by its lines in whole centavos.
    assert kinds == {
        "C1": ("Consulta C1", 25000 + 25000),
        "BIO": ("Consulta BIO", 12000),
        "": ("Item fora da tabela", 3000),
    }
    # The cancelled charge is apart, out of the issued ones.
    assert (report.charges_issued, report.charged, report.cancelled, report.cancelled_total) == (3, 90000, 1, 12000)
    assert [line.status for line in report.lines].count("reversed") == 1 and len(report.lines) == 4
    assert not report.truncated


def test_the_daily_summary_says_gross_reversed_and_net_and_puts_the_cancelled_apart(ready, activity):
    today = ready.today()
    with ready.as_user(ready.a.reception) as actor:
        summary = service().daily_summary(actor=actor, date=today)
    assert (summary.gross, summary.reversed, summary.received) == (90000, 25000, 65000)
    assert (summary.charges_created, summary.cancelled, summary.cancelled_total) == (3, 1, 12000)
    client = Client()
    client.force_login(ready.a.finance)
    page = markup.unescape(client.get(reverse("med_finance:daily", args=(ready.org_a.pk,))).content.decode())
    # #465: "Recebido" is the net, the value the table by method adds up to; the reversed and the cancelled are apart.
    page = page.replace("\u00a0", " ")
    assert "Estornado" in page and "<dt>Contas canceladas</dt><dd>1 · R$ 120,00</dd>" in page
    assert "R$ 650,00" in page and "R$ 250,00" in page and "R$ 900,00" not in page.split("Contas do dia</h2>")[0]


def test_the_period_is_of_the_clinics_days(ready):
    from ..service_api import _report_period

    # The bounds are the clinic's days whatever zone is active (the instance's here, UTC), as in the REST API.
    with ready.as_user(ready.a.reception) as actor:
        low, high = _report_period(actor, date(2026, 12, 1), date(2026, 12, 1))
    assert (low.astimezone(UTC), high.astimezone(UTC)) == (
        datetime(2026, 12, 1, 3, tzinfo=UTC),
        datetime(2026, 12, 2, 3, tzinfo=UTC),
    )
    today = ready.today()
    late = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=UTC) + timedelta(hours=1, minutes=30)
    row = charge(ready, "late", (ChargeItemInput(code="C1"),))
    with mock.patch("django.utils.timezone.now", return_value=late):
        pay(ready, row, "pix", 25000, "late-pix")  # 22:30 of today in São Paulo, tomorrow in UTC.
    with ready.as_user(ready.a.reception) as actor:
        assert service().receipts_report(actor=actor, start=today, end=today).net == 25000
        tomorrow = today + timedelta(days=1)
        assert service().receipts_report(actor=actor, start=tomorrow, end=tomorrow).net == 0


def test_a_wrong_period_is_refused(ready, subtests):
    today = ready.today()
    cases = {
        "end before start": (today, today - timedelta(days=1)),
        "367 days": (today - timedelta(days=366), today),
        "not a date": ("2026-12-01", today),
        "a datetime": (timezone.now(), today),
    }
    with ready.as_user(ready.a.finance) as actor:
        for name, (start, end) in cases.items():
            with subtests.test(name), pytest.raises(InvalidInput):
                service().receipts_report(actor=actor, start=start, end=end)
        assert service().receipts_report(actor=actor, start=today - timedelta(days=365), end=today).net == 0


def test_who_does_not_read_the_desk_does_not_open_the_report_and_b_sees_nothing_of_a(ready, activity):
    today = ready.today()
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises(NotFound):
        service().receipts_report(actor=doctor, start=today, end=today)
    doctor = Client()
    doctor.force_login(ready.a.doctor)
    for name in ("receipts_report", "receipts_report_csv"):
        assert doctor.get(reverse(f"med_finance:{name}", args=(ready.org_a.pk,))).status_code == 404
    with ready.as_user(ready.b.reception, ready.org_b) as outsider:
        report = service().receipts_report(actor=outsider, start=today, end=today)
    assert (report.gross, report.net, report.lines, report.charges_issued) == (0, 0, (), 0)


def rows_of(response):
    content = response.content.decode("utf-8")
    assert content.startswith("﻿")
    return list(csv.reader(io.StringIO(content[1:]), delimiter=";"))


def test_the_page_and_the_csv_carry_the_same_lines_and_totals_and_no_patient(ready, activity):
    from ..templatetags.med_finance_format import brl

    start, end = month(ready.today())
    client = Client()
    client.force_login(ready.a.finance)
    query = {"start": start.isoformat(), "end": end.isoformat()}
    page = client.get(reverse("med_finance:receipts_report", args=(ready.org_a.pk,)), query)
    html = markup.unescape(page.content.decode()).replace(" ", " ")
    assert page.status_code == 200
    for label in ("Recebido", "Estornado", "Contas canceladas", "Por profissional"):
        assert label in html
    assert "Este mês" in html and "Mês anterior" in html
    assert re.search(r'aria-current="true"><svg\b[^>]*>(?:(?!</svg>).)*</svg>\s*Este mês', html, re.S)
    exported = client.get(reverse("med_finance:receipts_report_csv", args=(ready.org_a.pk,)), query)
    assert exported.status_code == 200 and exported["Content-Type"].startswith("text/csv")
    disposition = exported["Content-Disposition"]
    assert disposition == f'attachment; filename="recebimentos-{start.isoformat()}-a-{end.isoformat()}.csv"'
    content = exported.content.decode("utf-8")
    for personal in ("Roberto", "Relatório", "39053344705", "390.533.447-05", "Taxa"):
        assert personal not in content and personal not in disposition
    rows = rows_of(exported)
    assert rows[0] == [
        "Data",
        "Hora",
        "Conta",
        "Forma de pagamento",
        "Situação",
        "Profissional",
        "Tipo de atendimento",
        "Valor",
    ]
    with ready.as_user(ready.a.finance) as actor:
        report = service().receipts_report(actor=actor, start=start, end=end)
    lines = rows[1 : 1 + len(report.lines)]
    assert [(row[2], row[7]) for row in lines] == [
        (line.charge_code, f"{line.amount // 100},{line.amount % 100:02d}") for line in report.lines
    ]
    assert all(line.charge_code in html for line in report.lines)
    totals = {row[0]: row[1:] for row in rows if row and row[0]}
    assert totals["Recebido (bruto)"] == ["900,00"] and totals["Estornado"] == ["250,00"]
    assert totals["Líquido"] == ["650,00"] and totals["Contas canceladas"] == ["1", "120,00"]
    assert totals["Dra. Ana"] == ["1", "250,00"] and totals["Sem atendimento"] == ["2", "400,00"]
    for amount in (report.reversed, report.net, report.cancelled_total):
        assert brl(amount).replace(" ", " ") in html


def test_a_wrong_period_on_the_page_is_told_on_the_field(ready):
    client = Client()
    client.force_login(ready.a.finance)
    target = reverse("med_finance:receipts_report", args=(ready.org_a.pk,))
    for query, message in (
        ({"start": "2026-12-10", "end": "2026-12-01"}, "Use uma data igual ou depois de “De”."),
        ({"start": "2025-01-01", "end": "2026-12-31"}, "Use um período de até 366 dias."),
        ({"start": "ontem", "end": "2026-12-01"}, "Informe uma data válida."),
    ):
        response = client.get(target, query)
        assert response.status_code == 400 and message in markup.unescape(response.content.decode())
        exported = client.get(reverse("med_finance:receipts_report_csv", args=(ready.org_a.pk,)), query)
        assert exported.status_code == 400 and not exported["Content-Type"].startswith("text/csv")


def test_a_cell_that_starts_like_a_formula_is_written_as_text():
    from ..views import _cell, _reais

    assert _cell("=SOMA(A1)") == "'=SOMA(A1)" and _cell("C00000001") == "C00000001"
    assert (_reais(65000), _reais(5), _reais(-2500)) == ("650,00", "0,05", "-25,00")
