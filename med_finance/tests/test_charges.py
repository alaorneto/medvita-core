"""Charges: draft, confirmation with a receivable title in the ledger, cancellation, origins and events."""

import pytest

from skeleton.contrib.ledger.service_api import LedgerService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..extension import isolated_origins
from ..service_api import ChargeItemInput, ChargeOrigin, FinanceService, register_charge_origin
from .helpers import add_price, new_patient, prepare

CPF = "52998224725"


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    return clinic


def create(ready, patient, *, key="charge", user=None, **values):
    values.setdefault("items", (ChargeItemInput(code="C1"),))
    with ready.as_user(user or ready.a.reception) as actor:
        return service().create_charge(actor=actor, patient_id=patient.sysid, idempotency_key=key, **values)


def test_confirmed_charge_becomes_a_title_without_personal_data(ready, monkeypatch):
    patient = new_patient(ready, full_name="Pagador Secreto")
    published = []
    from skeleton.service_api.events import EventService

    original = EventService.publish
    monkeypatch.setattr(EventService, "publish", lambda self, **kw: published.append(kw) or original(self, **kw))
    detail = create(
        ready,
        patient,
        items=(
            ChargeItemInput(code="C1"),
            ChargeItemInput(description="Curativo", unit_amount=3000, quantity=2, discount_amount=1000),
        ),
        payer_name="Responsável Secreto",
        payer_document=CPF,
    )
    charge = detail.charge
    assert charge.code.startswith("C") and charge.status == "open" and charge.total == 25000 + 5000
    assert [item.total for item in detail.items] == [25000, 5000]
    assert create(ready, patient).charge.sysid == charge.sysid
    with ready.as_user(ready.a.reception) as actor:
        (title,) = LedgerService().titles_for_source(
            actor=actor, table_key="med_finance.charge", record_id=charge.sysid
        )
        assert service().patient_balance(actor=actor, patient_id=patient.sysid) == 30000
    assert title.sysid == charge.ledger_title_id and title.amount == 30000 and title.party_ref == str(patient.sysid)
    assert "Secreto" not in repr(title) and CPF not in repr(title)
    (event,) = published
    assert event["event_type"] == "med_finance.charge_confirmed" and "Secreto" not in repr(event)


def test_draft_items_confirmation_and_validation(ready, subtests):
    patient = new_patient(ready)
    draft = create(ready, patient, key="draft", confirm=False).charge
    assert draft.status == "draft" and draft.ledger_title_id is None
    with ready.as_user(ready.a.reception) as actor:
        more = service().add_item(
            actor=actor,
            charge_id=draft.sysid,
            item=ChargeItemInput(description="Taxa", unit_amount=1000),
            expected_revision=draft.revision,
        )
        assert more.charge.total == 26000
        with pytest.raises(Conflict):
            service().add_item(
                actor=actor, charge_id=draft.sysid, item=ChargeItemInput(code="C1"), expected_revision=draft.revision
            )
        fewer = service().remove_item(
            actor=actor, charge_id=draft.sysid, item_id=more.items[1].sysid, expected_revision=more.charge.revision
        )
        confirmed = service().confirm_charge(
            actor=actor, charge_id=draft.sysid, expected_revision=fewer.charge.revision
        )
        assert confirmed.charge.status == "open" and confirmed.charge.total == 25000
        with pytest.raises(Conflict):
            service().confirm_charge(actor=actor, charge_id=draft.sysid, expected_revision=confirmed.charge.revision)
    cases = {
        "unknown code": {"items": (ChargeItemInput(code="NOPE"),)},
        "no items": {"items": ()},
        "bad discount": {"items": (ChargeItemInput(description="X", unit_amount=100, discount_amount=200),)},
        "bad payer": {"payer_document": "123"},
        "zero total": {"items": (ChargeItemInput(description="X", unit_amount=0),)},
        "unregistered origin": {"origin_app": "med_unknown", "origin_key": "x"},
    }
    for name, values in cases.items():
        with subtests.test(name), pytest.raises(InvalidInput):
            create(ready, patient, key=f"bad-{name}", **values)


def test_cancel(ready):
    patient = new_patient(ready)
    charge = create(ready, patient).charge
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(InvalidInput):
            service().cancel_charge(actor=actor, charge_id=charge.sysid, reason="", expected_revision=charge.revision)
        cancelled = service().cancel_charge(
            actor=actor, charge_id=charge.sysid, reason="Lançada por engano", expected_revision=charge.revision
        )
        assert cancelled.charge.status == "cancelled"
        (title,) = LedgerService().titles_for_source(
            actor=actor, table_key="med_finance.charge", record_id=charge.sysid
        )
        assert title.status == "cancelled"
        assert service().patient_balance(actor=actor, patient_id=patient.sysid) == 0


def test_origin_returns_the_same_charge(ready):
    patient = new_patient(ready)
    with isolated_origins() as origins:
        origins.clear()  # Start without the origins the installed apps registered.
        register_charge_origin(ChargeOrigin("med_scheduling", "Agenda"))
        first = create(ready, patient, key="o1", origin_app="med_scheduling", origin_key="appointment-1").charge
        again = create(ready, patient, key="o2", origin_app="med_scheduling", origin_key="appointment-1").charge
        assert again.sysid == first.sysid
        with ready.as_user(ready.a.reception) as actor:
            (found,) = service().charges_for_origin(
                actor=actor, origin_app="med_scheduling", origin_key="appointment-1"
            )
        assert found.sysid == first.sysid
        with pytest.raises(ValueError):
            register_charge_origin(ChargeOrigin("med_scheduling", "Outra"))


def test_authorization_and_isolation(ready):
    patient = new_patient(ready)
    charge = create(ready, patient).charge
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(NotFound):
            service().charge(actor=doctor, charge_id=charge.sysid)
        assert service().charges(actor=doctor).items == ()
    with ready.as_user(ready.b.reception, ready.org_b) as outsider, pytest.raises(NotFound):
        service().cancel_charge(actor=outsider, charge_id=charge.sysid, reason="x", expected_revision=charge.revision)
    with ready.as_user(ready.a.admin) as admin:
        from skeleton.service_api.access import AccessService

        (desk,) = service().desks(actor=admin)
        AccessService().grant_record_access(
            actor=admin,
            table_key="med_finance.cashdesk",
            record_id=desk.sysid,
            action="read",
            group_id=ready.a.groups["professionals"],
        )
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().charge(actor=doctor, charge_id=charge.sysid).writable is False
        with pytest.raises(Forbidden):
            service().cancel_charge(actor=doctor, charge_id=charge.sysid, reason="x", expected_revision=charge.revision)


# ------------------------------------------------------------------ prices over time (#212)


def at(moment):
    """The clock of the services on ``moment`` (the day of a charge is the local day it is created)."""
    from unittest import mock

    return mock.patch("django.utils.timezone.now", return_value=moment)


def test_the_price_in_force_is_chosen_by_the_day():
    """Unit: the latest change on or before the day; on the same day the last one recorded wins."""
    from datetime import date
    from types import SimpleNamespace

    from ..service_api import _price_on

    item = SimpleNamespace(amount=35000)
    changes = [
        SimpleNamespace(valid_from=date(2026, 12, 1), amount=38000),
        SimpleNamespace(valid_from=date(2026, 12, 1), amount=37000),
        SimpleNamespace(valid_from=date(2026, 12, 10), amount=40000),
        SimpleNamespace(valid_from=date(2026, 12, 10), amount=41000),
    ]
    assert _price_on(item, changes, date(2026, 11, 30))[:2] == (35000, None)
    assert _price_on(item, changes, date(2026, 12, 1))[:2] == (37000, date(2026, 12, 1))
    amount, since, upcoming = _price_on(item, changes, date(2026, 12, 9))
    assert (amount, since, upcoming.amount) == (37000, date(2026, 12, 1), 41000)
    assert _price_on(item, changes, date(2026, 12, 10))[:2] == (41000, date(2026, 12, 10))


def test_a_new_price_holds_from_its_day_and_old_charges_keep_theirs(ready):
    from datetime import timedelta

    from django.utils import timezone

    patient = new_patient(ready)
    now = timezone.now()
    today = ready.today()  # The clinic's day (#217), the one a charge takes.
    with ready.as_user(ready.a.finance) as actor:
        item = service().add_price_item(
            actor=actor, code="consulta", description="Consulta médica", amount=35000, idempotency_key="consulta"
        )
    with at(now - timedelta(days=1)):
        yesterday = create(ready, patient, key="yesterday", items=(ChargeItemInput(code="consulta"),)).charge
    with ready.as_user(ready.a.finance) as actor:
        changed = service().change_price(
            actor=actor, item_id=item.sysid, amount=38000, valid_from=today, idempotency_key="reajuste"
        )
        assert (changed.amount, changed.valid_from, changed.next_amount) == (38000, today, None)
        # The same key records nothing again.
        service().change_price(
            actor=actor, item_id=item.sysid, amount=38000, valid_from=today, idempotency_key="reajuste"
        )
        scheduled = service().change_price(
            actor=actor,
            item_id=item.sysid,
            amount=40000,
            valid_from=today + timedelta(days=3),
            idempotency_key="futuro",
        )
        assert (scheduled.amount, scheduled.next_amount, scheduled.next_valid_from) == (
            38000,
            40000,
            today + timedelta(days=3),
        )
        history = service().price_history(actor=actor, item_id=item.sysid)
    assert [(row.amount, row.in_force) for row in history] == [(40000, False), (38000, True), (35000, False)]
    assert history[-1].valid_from is None
    fresh = create(ready, patient, key="today", items=(ChargeItemInput(code="consulta"),)).charge
    assert (yesterday.total, fresh.total) == (35000, 38000)
    with ready.as_user(ready.a.reception) as actor:
        assert service().charge(actor=actor, charge_id=yesterday.sysid).charge.total == 35000
        assert service().price_for(actor=actor, code="consulta").amount == 38000
    # The future price holds only from its day on.
    with at(now + timedelta(days=3)):
        later = create(ready, patient, key="later", items=(ChargeItemInput(code="consulta"),)).charge
        with ready.as_user(ready.a.reception) as actor:
            assert service().price_for(actor=actor, code="consulta").amount == 40000
    assert later.total == 40000


def test_a_price_change_is_refused_when_wrong(ready):
    from datetime import timedelta

    today = ready.today()  # The clinic's day (#217), the one a charge takes.
    with ready.as_user(ready.a.finance) as actor:
        item = service().add_price_item(
            actor=actor, code="consulta", description="Consulta", amount=35000, idempotency_key="consulta"
        )
        for amount in (-1, 1.5, "380"):
            with pytest.raises(InvalidInput) as refused:
                service().change_price(
                    actor=actor, item_id=item.sysid, amount=amount, valid_from=today, idempotency_key=f"a{amount}"
                )
            assert "amount" in refused.value.errors
        service().change_price(
            actor=actor, item_id=item.sysid, amount=38000, valid_from=today + timedelta(days=5), idempotency_key="f"
        )
        # Before the latest vigency: refused, and nothing recorded.
        with pytest.raises(InvalidInput) as refused:
            service().change_price(
                actor=actor, item_id=item.sysid, amount=39000, valid_from=today, idempotency_key="past"
            )
        assert "valid_from" in refused.value.errors
        with pytest.raises(InvalidInput):
            service().change_price(
                actor=actor, item_id=item.sysid, amount=39000, valid_from="2026-12-01", idempotency_key="text"
            )
        assert len(service().price_history(actor=actor, item_id=item.sysid)) == 2
    # Who only reads the prices does not change them; another organization does not see the item.
    with ready.as_user(ready.a.reception) as actor:
        assert service().price_item(actor=actor, item_id=item.sysid).amount == 35000
        with pytest.raises(Forbidden):
            service().change_price(
                actor=actor, item_id=item.sysid, amount=1, valid_from=today + timedelta(days=9), idempotency_key="r"
            )
        with pytest.raises(Forbidden):
            service().update_price_item(
                actor=actor, item_id=item.sysid, changes=(("is_active", False),), expected_revision=item.revision
            )
    with ready.as_user(ready.b.finance, ready.org_b) as outsider:
        with pytest.raises(NotFound):
            service().price_history(actor=outsider, item_id=item.sysid)
        with pytest.raises(NotFound):
            service().change_price(actor=outsider, item_id=item.sysid, amount=1, valid_from=today, idempotency_key="b")


def test_a_deactivated_item_comes_back_and_its_code_is_never_taken_twice(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.finance) as actor:
        item = service().add_price_item(
            actor=actor, code="consulta", description="Consulta", amount=35000, idempotency_key="consulta"
        )
        off = service().update_price_item(
            actor=actor, item_id=item.sysid, changes=(("is_active", False),), expected_revision=item.revision
        )
        assert service().price_for(actor=actor, code="consulta") is None
        # The code stays the item's, active or not: the conflict says which code.
        with pytest.raises(Conflict) as repeated:
            service().add_price_item(
                actor=actor, code="consulta", description="Outra", amount=38000, idempotency_key="again"
            )
        assert repeated.value.code == "duplicate_code"
        assert str(repeated.value.detail) == "Já existe um item com o código consulta."
        assert [row.code for row in service().price_items(actor=actor, active_only=False)] == ["C1", "consulta"]
    with pytest.raises(InvalidInput):
        create(ready, patient, key="off", items=(ChargeItemInput(code="consulta"),))
    with ready.as_user(ready.a.finance) as actor:
        on = service().update_price_item(
            actor=actor, item_id=item.sysid, changes=(("is_active", True),), expected_revision=off.revision
        )
        assert on.is_active and service().price_for(actor=actor, code="consulta").amount == 35000
    assert create(ready, patient, key="on", items=(ChargeItemInput(code="consulta"),)).charge.total == 35000
