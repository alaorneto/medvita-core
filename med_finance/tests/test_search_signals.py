"""Unit tests for finance search resolution (#392) and due context signals (#394)."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from skeleton.service_api import InvalidInput
from skeleton.system.search_providers import HitBadge, Signal
from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

from ..search import (
    CHARGE_CONCEPT,
    SUPPLIER_CONCEPT,
    charge_due_signal,
    patient_due_signal,
    resolve_charges,
    resolve_suppliers,
    supplier_due_signal,
)
from ..service_api import ChargeItemInput, FinanceService, PatientDueInfo, SupplierDueInfo
from .helpers import add_price, new_patient, prepare


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FinanceService().setup_payables(
            actor=admin, writer_group_ids=(clinic.a.groups["finance"],), idempotency_key="payables"
        )
    add_price(clinic, "C1", 20000)
    return clinic


def service():
    return FinanceService()


def test_signal_builders_cases_never_carry_money_amounts():
    today = date(2026, 12, 17)
    pid, sid = uuid4(), uuid4()

    assert patient_due_signal(PatientDueInfo(pid, "overdue", today - timedelta(days=2))) == Signal(
        HitBadge("Conta vencida", "danger"), 55
    )
    assert patient_due_signal(PatientDueInfo(pid, "due_today", today)) == Signal(
        HitBadge("Conta vence hoje", "warning"), 45
    )
    assert patient_due_signal(PatientDueInfo(pid, "open", today + timedelta(days=5))) == Signal(
        HitBadge("Conta em aberto", "warning"), 40
    )

    assert charge_due_signal(SimpleNamespace(status="open", due_date=today - timedelta(days=1)), on=today) == Signal(
        HitBadge("Vencida há 1 dia", "danger"), 55
    )
    assert charge_due_signal(
        SimpleNamespace(status="partially_paid", due_date=today - timedelta(days=3)), on=today
    ) == Signal(HitBadge("Vencida há 3 dias", "danger"), 55)
    assert charge_due_signal(SimpleNamespace(status="open", due_date=today), on=today) == Signal(
        HitBadge("Vence hoje", "warning"), 45
    )
    assert charge_due_signal(SimpleNamespace(status="open", due_date=today + timedelta(days=1)), on=today) is None
    assert charge_due_signal(SimpleNamespace(status="paid", due_date=today - timedelta(days=5)), on=today) is None

    assert supplier_due_signal(SupplierDueInfo(sid, "overdue", today - timedelta(days=1))) == Signal(
        HitBadge("Pagamento vencido", "danger"), 55
    )
    assert supplier_due_signal(SupplierDueInfo(sid, "due_today", today)) == Signal(
        HitBadge("Pagamento vence hoje", "warning"), 45
    )


def test_finance_batch_methods_and_resolvers_contracts(ready, subtests):
    today = date(2026, 12, 17)
    p_overdue = new_patient(ready, ready.a, full_name="Paciente Vencido")
    p_today = new_patient(ready, ready.a, full_name="Paciente Hoje")
    p_future = new_patient(ready, ready.a, full_name="Paciente Futuro")

    with ready.as_user(ready.a.reception) as actor:
        c_overdue = (
            service()
            .create_charge(
                actor=actor,
                patient_id=p_overdue.sysid,
                items=(ChargeItemInput(code="C1"),),
                due_date=today - timedelta(days=2),
                idempotency_key="c-over",
            )
            .charge
        )
        c_today = (
            service()
            .create_charge(
                actor=actor,
                patient_id=p_today.sysid,
                items=(ChargeItemInput(code="C1"),),
                due_date=today,
                idempotency_key="c-today",
            )
            .charge
        )
        service().create_charge(
            actor=actor,
            patient_id=p_future.sysid,
            items=(ChargeItemInput(code="C1"),),
            due_date=today + timedelta(days=5),
            idempotency_key="c-future",
        )

    with ready.as_user(ready.a.finance) as actor:
        category = service().expense_categories(actor=actor)[0].code
        s_overdue = service().add_supplier(actor=actor, name="Fornecedor Vencido", idempotency_key="s-over")
        s_today = service().add_supplier(actor=actor, name="Fornecedor Hoje", idempotency_key="s-today")
        s_future = service().add_supplier(actor=actor, name="Fornecedor Futuro", idempotency_key="s-future")
        service().create_bill(
            actor=actor,
            supplier_id=s_overdue.sysid,
            description="Conta vencida",
            category=category,
            amount=5000,
            issue_date=today - timedelta(days=10),
            due_date=today - timedelta(days=1),
            idempotency_key="b-over",
        )
        service().create_bill(
            actor=actor,
            supplier_id=s_today.sysid,
            description="Conta hoje",
            category=category,
            amount=5000,
            issue_date=today,
            due_date=today,
            idempotency_key="b-today",
        )
        service().create_bill(
            actor=actor,
            supplier_id=s_future.sysid,
            description="Conta futura",
            category=category,
            amount=5000,
            issue_date=today,
            due_date=today + timedelta(days=5),
            idempotency_key="b-future",
        )

    with subtests.test("charges_by_id and patients_due"):
        with ready.as_user(ready.a.finance) as actor:
            got = service().charges_by_id(actor=actor, charge_ids=(c_today.sysid, uuid4(), c_overdue.sysid))
            ids = (p_overdue.sysid, p_today.sysid, p_future.sysid, uuid4())
            due = service().patients_due(actor=actor, patient_ids=ids, on=today)
            assert service().patients_due(actor=actor, patient_ids=ids[::-1], on=today) == due[::-1]
            resolved = resolve_charges(actor=actor, refs=(c_overdue.sysid, uuid4()))
        assert [c.sysid for c in got] == [c_today.sysid, c_overdue.sysid]
        assert [(d.patient_id, d.state) for d in due] == [
            (p_overdue.sysid, "overdue"),
            (p_today.sysid, "due_today"),
            (p_future.sysid, "open"),
        ]
        assert set(resolved) == {c_overdue.sysid}
        assert resolved[c_overdue.sysid].concept == CHARGE_CONCEPT

    with subtests.test("suppliers_by_id and suppliers_due"):
        with ready.as_user(ready.a.finance) as actor:
            got = service().suppliers_by_id(actor=actor, supplier_ids=(s_today.sysid, uuid4(), s_overdue.sysid))
            ids = (s_overdue.sysid, s_today.sysid, s_future.sysid, uuid4())
            due = service().suppliers_due(actor=actor, supplier_ids=ids, on=today)
            assert service().suppliers_due(actor=actor, supplier_ids=ids[::-1], on=today) == due[::-1]
            resolved = resolve_suppliers(actor=actor, refs=(s_overdue.sysid, uuid4()))
        assert [s.sysid for s in got] == [s_today.sysid, s_overdue.sysid]
        assert [(d.supplier_id, d.state) for d in due] == [
            (s_overdue.sysid, "overdue"),
            (s_today.sysid, "due_today"),
        ]
        assert set(resolved) == {s_overdue.sysid}
        assert resolved[s_overdue.sysid].concept == SUPPLIER_CONCEPT

    with subtests.test("authorization and A/B isolation"):
        with ready.as_user(ready.a.doctor) as actor:
            assert service().charges_by_id(actor=actor, charge_ids=(c_overdue.sysid,)) == ()
            assert service().patients_due(actor=actor, patient_ids=(p_overdue.sysid,), on=today) == ()
        with ready.as_user(ready.a.reception) as actor:
            assert service().suppliers_by_id(actor=actor, supplier_ids=(s_overdue.sysid,)) == ()
            assert service().suppliers_due(actor=actor, supplier_ids=(s_overdue.sysid,), on=today) == ()
        with ready.as_user(ready.b.admin, ready.org_b) as actor:
            assert service().charges_by_id(actor=actor, charge_ids=(c_overdue.sysid,)) == ()
            assert service().patients_due(actor=actor, patient_ids=(p_overdue.sysid,), on=today) == ()
            assert service().suppliers_by_id(actor=actor, supplier_ids=(s_overdue.sysid,)) == ()
            assert service().suppliers_due(actor=actor, supplier_ids=(s_overdue.sysid,), on=today) == ()

    with subtests.test("invalid inputs, disabled and mismatched actor"):
        with ready.as_user(ready.a.finance) as actor:
            with pytest.raises(InvalidInput):
                service().charges_by_id(actor=actor, charge_ids=tuple(uuid4() for _ in range(51)))
            with pytest.raises(InvalidInput):
                service().suppliers_by_id(actor=actor, supplier_ids=tuple(uuid4() for _ in range(51)))
            with pytest.raises(InvalidInput):
                service().patients_due(actor=actor, patient_ids=tuple(uuid4() for _ in range(21)), on=today)
            with pytest.raises(InvalidInput):
                service().suppliers_due(actor=actor, supplier_ids=tuple(uuid4() for _ in range(21)), on=today)
            with pytest.raises(InvalidInput):
                service().patients_due(actor=actor, patient_ids=(p_overdue.sysid,), on="bad")
        assert_unavailable_when_disabled(
            ready.caller(
                lambda actor: service().patients_due(actor=actor, patient_ids=(p_overdue.sysid,), on=today),
                ready.a.finance,
            ),
            disabled=lambda: ready.app_disabled("med_finance"),
        )
        with ready.as_user(ready.a.finance):
            assert_rejects_other_actor(
                lambda: service().patients_due(actor=ready.a.reception, patient_ids=(p_overdue.sysid,), on=today)
            )
