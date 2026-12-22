"""Read-only accounting consultation in med_finance (#246): entries and ledger statements."""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import urlencode

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.contrib.ledger.service_api import LedgerService
from skeleton.service_api import InvalidInput, NotFound
from skeleton.service_api.access import AccessService

from ..service_api import ChargeItemInput, FinanceService
from .helpers import add_price, new_patient, prepare


def service() -> FinanceService:
    return FinanceService()


def client_for(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def url(clinic, name: str, *args, organization=None) -> str:
    return reverse(f"med_finance:{name}", args=((organization or clinic.org_a).pk, *args))


@pytest.fixture
def activity(clinic):
    """Clinic A with a charge payment, a reversed payment, a supply and a withdrawal in the current month."""
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    patient = new_patient(clinic)
    with clinic.as_user(clinic.a.reception) as actor:
        session = service().open_session(actor=actor, idempotency_key="acc-open")
        charge = (
            service()
            .create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(code="C1"),),
                idempotency_key="acc-charge",
            )
            .charge
        )
        paid = service().register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method="cash",
            amount=15000,
            expected_revision=charge.revision,
            idempotency_key="acc-pay-1",
            issue_receipt=False,
        )
        current = service().charge(actor=actor, charge_id=charge.sysid).charge
        reversed_payment = service().register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method="pix",
            amount=10000,
            expected_revision=current.revision,
            idempotency_key="acc-pay-2",
            issue_receipt=False,
        )
        service().reverse_payment(
            actor=actor,
            payment_id=reversed_payment.sysid,
            reason="Lançado no meio errado",
            expected_revision=reversed_payment.revision,
        )
        service().add_movement(
            actor=actor,
            session_id=session.sysid,
            kind="supply",
            amount=5000,
            reason="Troco inicial",
            idempotency_key="acc-supply",
        )
        service().add_movement(
            actor=actor,
            session_id=session.sysid,
            kind="withdrawal",
            amount=2000,
            reason="Deposito bancario",
            idempotency_key="acc-withdrawal",
        )
    return clinic, paid, charge


def _grant_ledger_read(clinic, group_key: str) -> None:
    """Grant read access on the clinic's default ledger book to a profile group."""
    with clinic.as_user(clinic.a.admin) as admin:
        (desk,) = service().desks(actor=admin)
        access = AccessService()
        access.grant_member_table_access(actor=admin, table_key="skeleton_ledger.book", actions=("read",))
        access.grant_record_access(
            actor=admin,
            table_key="skeleton_ledger.book",
            record_id=desk.book_id,
            action="read",
            group_id=clinic.a.groups[group_key],
        )


def test_accounting_service_matches_ledger_and_enforces_access(activity, subtests):
    clinic, _paid, _charge = activity
    today = clinic.today()
    start = today.replace(day=1)
    end = today

    with clinic.as_user(clinic.a.admin) as admin:
        (desk,) = service().desks(actor=admin)
        book = service().ledger_book(actor=admin)
        accounts = service().ledger_accounts(actor=admin)
        entries_page = service().ledger_entries(actor=admin, start=start, end=end)
        ledger_entries = LedgerService().entries(actor=admin, start=start, end=end, book_id=desk.book_id)
        tb = service().ledger_trial_balance(actor=admin, start=start, end=end)
        core_tb = LedgerService().trial_balance(actor=admin, start=start, end=end, book_id=desk.book_id)
        inc = service().ledger_income_statement(actor=admin, start=start, end=end)
        core_inc = LedgerService().income_statement(actor=admin, start=start, end=end, book_id=desk.book_id)
        cf = service().ledger_cash_flow(actor=admin, start=start, end=end)
        core_cf = LedgerService().cash_flow(actor=admin, start=start, end=end, book_id=desk.book_id)
        cash_account = next(item for item in accounts if item.code == "1.1")
        stmt = service().ledger_account_statement(actor=admin, account_id=cash_account.sysid, start=start, end=end)
        core_stmt = LedgerService().account_statement(
            actor=admin, account_id=cash_account.sysid, start=start, end=end, book_id=desk.book_id
        )

    with subtests.test("entries match the ledger: payments, reversal, supply and withdrawal with origins"):
        assert book.sysid == desk.book_id
        assert [item.sysid for item in entries_page.items] == [item.sysid for item in ledger_entries.items]
        assert len(entries_page.items) >= 4
        source_tables = {item.source_table for item in entries_page.items}
        rules = {item.rule for item in entries_page.items}
        assert "med_finance.charge" in source_tables and "med_finance.cashmovement" in source_tables
        assert {"med_finance.cash_supply", "med_finance.cash_withdrawal"} <= rules
        assert any(item.reverses_id is not None for item in entries_page.items)
        assert any(item.reversed_by_id is not None for item in entries_page.items)

    with subtests.test("trial balance closes debit == credit and matches the ledger"):
        assert tb.total_debit == tb.total_credit and tb.total_debit > 0
        assert (tb.total_debit, tb.total_credit) == (core_tb.total_debit, core_tb.total_credit)
        assert [(r.code, r.opening, r.debit, r.credit, r.closing) for r in tb.rows] == [
            (r.code, r.opening, r.debit, r.credit, r.closing) for r in core_tb.rows
        ]

    with subtests.test("income statement, cash flow and account statement match the ledger"):
        assert (inc.revenue, inc.expense, inc.result) == (core_inc.revenue, core_inc.expense, core_inc.result)
        assert (cf.opening, cf.realized_in, cf.realized_out, cf.closing, cf.forecast_in, cf.forecast_out) == (
            core_cf.opening,
            core_cf.realized_in,
            core_cf.realized_out,
            core_cf.closing,
            core_cf.forecast_in,
            core_cf.forecast_out,
        )
        assert stmt.opening == core_stmt.opening
        assert [(row.entry_id, row.debit, row.credit, row.balance) for row in stmt.page.items] == [
            (row.entry_id, row.debit, row.credit, row.balance) for row in core_stmt.page.items
        ]

    with subtests.test("entry detail returns lines and enforces book and tenant isolation"):
        sample_entry = entries_page.items[0]
        with clinic.as_user(clinic.a.admin) as admin:
            detail = service().ledger_entry(actor=admin, entry_id=sample_entry.sysid)
        assert sum(line.debit for line in detail.lines) == detail.total
        assert sum(line.credit for line in detail.lines) == detail.total
        with clinic.as_user(clinic.b.admin, clinic.b.organization) as admin_b, pytest.raises(NotFound):
            service().ledger_entry(actor=admin_b, entry_id=sample_entry.sysid)
        with clinic.as_user(clinic.b.admin, clinic.b.organization) as admin_b, pytest.raises(NotFound):
            service().ledger_account_statement(actor=admin_b, account_id=cash_account.sysid, start=start, end=end)

    with subtests.test("who does not read the ledger book gets NotFound; granting access opens it"):
        for user in (clinic.a.reception, clinic.a.doctor, clinic.a.finance):
            with clinic.as_user(user) as actor:
                with pytest.raises(NotFound):
                    service().ledger_book(actor=actor)
                with pytest.raises(NotFound):
                    service().ledger_entries(actor=actor, start=start, end=end)
                with pytest.raises(NotFound):
                    service().ledger_trial_balance(actor=actor, start=start, end=end)
                with pytest.raises(NotFound):
                    service().ledger_income_statement(actor=actor, start=start, end=end)
                with pytest.raises(NotFound):
                    service().ledger_cash_flow(actor=actor, start=start, end=end)
                with pytest.raises(NotFound):
                    service().ledger_account_statement(actor=actor, account_id=cash_account.sysid, start=start, end=end)
        _grant_ledger_read(clinic, "finance")
        with clinic.as_user(clinic.a.finance) as actor:
            assert service().ledger_book(actor=actor).sysid == desk.book_id
            assert service().ledger_trial_balance(actor=actor, start=start, end=end).total_debit == tb.total_debit

    with subtests.test("invalid periods are rejected with InvalidInput"):
        with clinic.as_user(clinic.a.admin) as admin:
            with pytest.raises(InvalidInput) as err:
                service().ledger_entries(actor=admin, start=date(2026, 5, 10), end=date(2026, 5, 1))
            assert "end" in err.value.errors
            with pytest.raises(InvalidInput) as err:
                service().ledger_trial_balance(actor=admin, start=date(2025, 1, 1), end=date(2026, 1, 2))
            assert "end" in err.value.errors
            with pytest.raises(InvalidInput) as err:
                service().ledger_cash_flow(actor=admin, start="2026-05-01", end=date(2026, 5, 2))  # type: ignore[arg-type]
            assert "start" in err.value.errors


def test_accounting_pages_visibility_statements_and_validation(activity, subtests):
    clinic, _paid, _charge = activity
    _grant_ledger_read(clinic, "finance")
    today = clinic.today()
    start = today.replace(day=1)
    end = today

    with clinic.as_user(clinic.a.finance) as actor:
        entries = service().ledger_entries(actor=actor, start=start, end=end).items
        cash_account = next(item for item in service().ledger_accounts(actor=actor) if item.code == "1.1")
        reversal_entry = next(item for item in entries if item.reverses_id is not None)

    finance = client_for(clinic.a.finance)
    reception = client_for(clinic.a.reception)
    doctor = client_for(clinic.a.doctor)
    admin_b = client_for(clinic.b.admin)

    with subtests.test("the ledger is under Resultado only for who reads the book (#465)"):
        daily_url = url(clinic, "receipts_report")
        entries_url = url(clinic, "accounting_income_statement")
        fin_daily = finance.get(daily_url)
        assert fin_daily.status_code == 200
        fin_html = fin_daily.content.decode()
        assert entries_url in fin_html and "Fluxo de caixa" in fin_html
        assert "está no livro contábil" not in fin_html

        rec_daily = reception.get(daily_url)
        assert rec_daily.status_code == 200
        rec_html = rec_daily.content.decode()
        assert entries_url not in rec_html and "Fluxo de caixa" not in rec_html
        assert "está no livro contábil" not in rec_html

    with subtests.test("who does not read the book gets 404 on every accounting route"):
        routes = (
            url(clinic, "accounting_entries"),
            url(clinic, "accounting_entry", reversal_entry.sysid),
            url(clinic, "accounting_trial_balance"),
            url(clinic, "accounting_income_statement"),
            url(clinic, "accounting_cash_flow"),
            url(clinic, "accounting_statement"),
        )
        for client in (reception, doctor):
            for route in routes:
                assert client.get(route).status_code == 404, route
        # Cross-tenant isolation: org B cannot read org A's entries.
        assert admin_b.get(url(clinic, "accounting_entry", reversal_entry.sysid)).status_code == 404
        assert (
            admin_b.get(url(clinic, "accounting_entry", reversal_entry.sysid, organization=clinic.org_b)).status_code
            == 404
        )

    with subtests.test("entries, entry detail and the four statements render read-only with matching data"):
        entries_resp = finance.get(url(clinic, "accounting_entries"))
        assert entries_resp.status_code == 200
        entries_html = entries_resp.content.decode()
        entries_body = entries_html.split('<article class="print-page">', 1)[1]
        assert "Suprimento de caixa" in entries_body and "Sangria de caixa" in entries_body
        assert "Conta a receber" in entries_body and "Estorno" in entries_body
        assert 'method="post"' not in entries_body
        assert finance.post(url(clinic, "accounting_entries")).status_code == 405

        detail_resp = finance.get(url(clinic, "accounting_entry", reversal_entry.sysid))
        assert detail_resp.status_code == 200
        detail_body = detail_resp.content.decode().split('<article class="print-page">', 1)[1]
        assert "Ver lançamento estornado" in detail_body and "Partidas" in detail_body
        assert 'method="post"' not in detail_body
        assert finance.post(url(clinic, "accounting_entry", reversal_entry.sysid)).status_code == 405

        for route in ("accounting_trial_balance", "accounting_income_statement", "accounting_cash_flow"):
            resp = finance.get(url(clinic, route))
            body = resp.content.decode().split('<article class="print-page">', 1)[1]
            assert resp.status_code == 200 and 'method="post"' not in body, route
            assert finance.post(url(clinic, route)).status_code == 405, route

        empty_stmt = finance.get(url(clinic, "accounting_statement"))
        assert empty_stmt.status_code == 200 and "Escolha uma conta acima" in empty_stmt.content.decode()
        assert finance.post(url(clinic, "accounting_statement")).status_code == 405

        stmt_query = urlencode({"account": str(cash_account.sysid), "start": start.isoformat(), "end": end.isoformat()})
        stmt_resp = finance.get(f"{url(clinic, 'accounting_statement')}?{stmt_query}")
        assert stmt_resp.status_code == 200
        stmt_body = stmt_resp.content.decode().split('<article class="print-page">', 1)[1]
        assert cash_account.code in stmt_body and "Saldo anterior" in stmt_body and 'method="post"' not in stmt_body

    with subtests.test("inverted period, over 366 days or invalid date returns 400 on the field"):
        bad_queries = (
            urlencode({"start": (today + timedelta(days=2)).isoformat(), "end": today.isoformat()}),
            urlencode({"start": "2025-01-01", "end": "2026-01-02"}),
            urlencode({"start": "data-invalida", "end": today.isoformat()}),
        )
        for route in (
            "accounting_entries",
            "accounting_trial_balance",
            "accounting_income_statement",
            "accounting_cash_flow",
        ):
            for qs in bad_queries:
                resp = finance.get(f"{url(clinic, route)}?{qs}")
                assert resp.status_code == 400, (route, qs)
                assert resp.context["form"].errors, (route, qs)
        for qs in bad_queries:
            resp = finance.get(f"{url(clinic, 'accounting_statement')}?account={cash_account.sysid}&{qs}")
            assert resp.status_code == 400 and resp.context["form"].errors
        bad_account = finance.get(
            f"{url(clinic, 'accounting_statement')}?"
            f"{urlencode({'account': '00000000-0000-0000-0000-000000000000', 'start': start.isoformat(), 'end': end.isoformat()})}"
        )
        assert bad_account.status_code == 400 and "account" in bad_account.context["form"].errors
