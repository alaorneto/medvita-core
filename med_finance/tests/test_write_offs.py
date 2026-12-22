"""Write-offs (#468): the balance that will not be received leaves the open charges and is never counted as received."""

from datetime import UTC, datetime, timedelta

import pytest

from skeleton.contrib.ledger.service_api import LedgerService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..models import CashDesk
from ..service_api import FinanceService
from .test_online_payments import APP, online
from .test_payments import charge_of, open_desk, pay, ready  # noqa: F401 - ready is a fixture
from .test_views import assert_safe, client_for, url

REASON = "Glosa aceita da operadora"


def service():
    return FinanceService()


def read(clinic, charge, user=None):
    with clinic.as_user(user or clinic.a.reception) as actor:
        return service().charge(actor=actor, charge_id=charge.sysid).charge


def write_off(clinic, charge, key="w", *, user=None, revision=None, reason=REASON, **values):
    revision = read(clinic, charge).revision if revision is None else revision
    with clinic.as_user(user or clinic.a.reception) as actor:
        return service().write_off_charge(
            actor=actor,
            charge_id=charge.sysid,
            reason=reason,
            expected_revision=revision,
            idempotency_key=key,
            **values,
        )


def reverse(clinic, row, reason="Recurso aceito", revision=None):
    with clinic.as_user(clinic.a.reception) as actor:
        return service().reverse_write_off(
            actor=actor, write_off_id=row.sysid, reason=reason, expected_revision=revision or row.revision
        )


def balance(clinic, key):
    with clinic.as_user(clinic.a.admin) as actor:
        tomorrow = (datetime.now(UTC) + timedelta(days=1)).date()
        return LedgerService().balance(actor=actor, as_of=tomorrow, account_key=key).balance


def title_of(clinic, charge):
    with clinic.as_user(clinic.a.reception) as actor:
        (title,) = LedgerService().titles_for_source(
            actor=actor, table_key="med_finance.charge", record_id=charge.sysid
        )
    return title


def published(monkeypatch):
    from skeleton.service_api.events import EventService

    events = []
    original = EventService.publish
    monkeypatch.setattr(EventService, "publish", lambda self, **kw: events.append(kw) or original(self, **kw))
    return events


def test_the_rest_of_a_partly_paid_charge_is_written_off_and_never_received(ready, monkeypatch):  # noqa: F811
    charge = charge_of(ready)
    session = open_desk(ready)
    pay(ready, charge, 20000, "p", method="pix")
    events = published(monkeypatch)
    row = write_off(ready, charge)
    assert write_off(ready, charge, revision=1).sysid == row.sysid  # the same key gives the same write-off
    assert (row.amount, row.reason, row.written_off_by_id, row.status) == (
        5000,
        REASON,
        ready.a.reception.pk,
        "registered",
    )
    info = read(ready, charge)
    assert (info.status, info.paid_total, info.written_off_total, info.balance) == ("written_off", 20000, 5000, 0)
    assert [event["event_type"] for event in events] == ["med_finance.charge_written_off"]
    assert REASON not in str(events)
    title = title_of(ready, charge)
    assert (title.status, title.balance) == ("settled", 0)

    today = ready.today()
    with ready.as_user(ready.a.reception) as actor:
        assert service().charges(actor=actor, outstanding=True).items == ()
        assert service().receivables(actor=actor).total == 0
        assert service().patient_balance(actor=actor, patient_id=charge.patient_id) == 0
        summary = service().daily_summary(actor=actor, date=today)
        report = service().receipts_report(actor=actor, start=today, end=today)
        desk = service().session_report(actor=actor, session_id=session.sysid)
        assert len(service().payments(actor=actor, charge_id=charge.sysid)) == 1
    assert (summary.received, summary.open_due_total, report.net) == (20000, 0, 20000)
    assert sum(item.amount for item in desk.by_method) == 20000
    # The book: no money account moved, and the revenue ends in what was received.
    assert balance(ready, "med_finance.pix") == 20000
    assert balance(ready, "med_finance.bank") == 0
    with ready.as_user(ready.a.admin) as actor:
        statement = service().ledger_income_statement(actor=actor, start=today, end=today)
        flow = service().ledger_cash_flow(actor=actor, start=today, end=today)
    assert (statement.revenue, statement.expense) == (20000, 0)
    assert sum(month.realized_in for month in flow.months) == 0 and sum(month.forecast_in for month in flow.months) == 0


def test_a_partial_write_off_leaves_the_rest_to_receive(ready, monkeypatch):  # noqa: F811
    charge = charge_of(ready)
    open_desk(ready)
    row = write_off(ready, charge, amount=5000)
    info = read(ready, charge)
    assert (info.status, info.balance, info.written_off_total) == ("open", 20000, 5000)
    with pytest.raises(InvalidInput):
        pay(ready, charge, 20001, "above")
    with ready.as_user(ready.a.reception) as actor:
        assert service().patient_balance(actor=actor, patient_id=charge.patient_id) == 20000
        assert service().receivables(actor=actor).total == 20000
        with pytest.raises(Conflict) as error:
            service().cancel_charge(
                actor=actor, charge_id=charge.sysid, reason="Engano", expected_revision=info.revision
            )
    assert error.value.code == "has_write_offs"
    events = published(monkeypatch)
    # The payment of the rest closes it: nothing left to pay, and still not "Paga".
    payment = pay(ready, charge, 20000, "rest")
    assert "med_finance.charge_paid" in [event["event_type"] for event in events]
    assert read(ready, charge).status == "written_off"
    with ready.as_user(ready.a.reception) as actor:
        service().reverse_payment(
            actor=actor, payment_id=payment.sysid, reason="Engano", expected_revision=payment.revision
        )
    assert (read(ready, charge).status, read(ready, charge).balance) == ("open", 20000)
    reverse(ready, row)
    assert (read(ready, charge).status, read(ready, charge).balance) == ("open", 25000)


def test_an_online_payment_of_the_rest_counts_the_write_off(ready):  # noqa: F811
    charge = charge_of(ready)
    write_off(ready, charge, amount=5000)
    with pytest.raises(InvalidInput):
        online(ready, charge, 25000, "all")
    online(ready, charge, 20000, "rest")
    assert (read(ready, charge).status, read(ready, charge).paid_total) == ("written_off", 20000)
    with ready.as_system() as actor, pytest.raises(NotFound):
        service().cancel_charge_by_origin(actor=actor, origin_app=APP, origin_key="none", reason="Prazo")


def test_the_reversal_gives_the_balance_back(ready, monkeypatch):  # noqa: F811
    charge = charge_of(ready)
    open_desk(ready)
    pay(ready, charge, 20000, "p")
    row = write_off(ready, charge)
    with pytest.raises(Conflict) as error:
        reverse(ready, row, revision=row.revision + 5)
    assert error.value.code == "stale_revision"
    with pytest.raises(InvalidInput):
        reverse(ready, row, reason=" ")
    events = published(monkeypatch)
    undone = reverse(ready, row)
    assert (undone.status, undone.reverse_reason, undone.reversed_by_id, undone.amount) == (
        "reversed",
        "Recurso aceito",
        ready.a.reception.pk,
        5000,
    )
    assert [event["event_type"] for event in events] == ["med_finance.charge_write_off_reversed"]
    info = read(ready, charge)
    assert (info.status, info.balance, info.written_off_total) == ("partially_paid", 5000, 0)
    assert title_of(ready, charge).balance == 5000
    assert balance(ready, "med_finance.write_offs") == 0
    with pytest.raises(Conflict) as error:
        reverse(ready, undone)
    assert error.value.code == "reversed"
    assert write_off(ready, charge, "again").amount == 5000
    with ready.as_user(ready.a.reception) as actor:
        assert [item.status for item in service().write_offs(actor=actor, charge_id=charge.sysid)] == [
            "reversed",
            "registered",
        ]


def test_refusals_write_nothing(ready, subtests):  # noqa: F811
    charge = charge_of(ready)
    for name, values in {
        "above the balance": {"amount": 25001},
        "zero": {"amount": 0},
        "no reason": {"reason": "  "},
        "long reason": {"reason": "x" * 201},
    }.items():
        with subtests.test(name), pytest.raises(InvalidInput):
            write_off(ready, charge, f"bad-{name}", **values)
    with subtests.test("stale revision"), pytest.raises(Conflict) as error:
        write_off(ready, charge, "stale", revision=read(ready, charge).revision + 1)
    assert error.value.code == "stale_revision"
    revision = read(ready, charge).revision
    with subtests.test("who does not reach the desk"), pytest.raises((NotFound, Forbidden)):
        write_off(ready, charge, "doctor", user=ready.a.doctor, revision=revision)
    with subtests.test("another organization"), ready.as_user(ready.b.reception, ready.b.organization) as actor:
        with pytest.raises(NotFound):
            service().write_off_charge(
                actor=actor, charge_id=charge.sysid, reason=REASON, expected_revision=revision, idempotency_key="b"
            )
        with pytest.raises(NotFound):
            service().write_offs(actor=actor, charge_id=charge.sysid)
    info = read(ready, charge)
    assert (info.status, info.written_off_total, info.revision) == ("open", 0, revision)
    with ready.as_user(ready.a.reception) as actor:
        service().cancel_charge(actor=actor, charge_id=charge.sysid, reason="Engano", expected_revision=revision)
    with subtests.test("cancelled charge"), pytest.raises(Conflict) as error:
        write_off(ready, charge, "cancelled")
    assert error.value.code == "not_open"


def test_a_desk_set_up_before_gets_the_account_from_who_manages_the_book(ready):  # noqa: F811
    charge = charge_of(ready)
    with ready.as_system():
        desk = CashDesk.objects.get()
        accounts = {name: value for name, value in desk.payment_accounts.items() if name != "write_offs"}
        CashDesk.objects.filter(pk=desk.pk).update(payment_accounts=accounts)
    with pytest.raises(Conflict) as error:
        write_off(ready, charge, "before")
    assert error.value.code == "write_offs_not_enabled"
    reception, admin = client_for(ready.a.reception), client_for(ready.a.admin)
    refused = reception.post(
        url(ready, "charge_write_off", charge.sysid),
        {"revision": read(ready, charge).revision, "idempotency_key": "k", "amount": "50,00", "reason": REASON},
    )
    assert refused.status_code == 400 and "Configurações › Financeiro › Caixas" in refused.content.decode()
    enable = url(ready, "settings_desk_write_offs", desk.pk)
    assert reception.post(enable).status_code == 404
    assert "Ativar a baixa de saldo" in assert_safe(admin.get(url(ready, "settings_desks")))
    assert admin.post(enable).status_code == 302
    assert "Ativar a baixa de saldo" not in assert_safe(admin.get(url(ready, "settings_desks")))
    with ready.as_user(ready.a.admin) as actor:
        assert service().enable_write_offs(actor=actor, desk_id=desk.pk).write_offs is True
    assert write_off(ready, charge, "after").amount == 25000


def test_the_charge_page_writes_off_and_reverses(ready):  # noqa: F811
    charge = charge_of(ready)
    open_desk(ready)
    pay(ready, charge, 20000, "p")
    client = client_for(ready.a.reception)
    page = assert_safe(client.get(url(ready, "charge", charge.sysid)))
    target = url(ready, "charge_write_off", charge.sysid)
    assert target in page
    form = assert_safe(client.get(target))
    assert 'value="50,00"' in form
    data = {"revision": read(ready, charge).revision, "idempotency_key": "page", "amount": "50,01", "reason": REASON}
    refused = client.post(target, data)
    assert refused.status_code == 400 and "O valor passa o saldo da conta." in refused.content.decode()
    assert client.post(target, {**data, "amount": "50,00", "reason": ""}).status_code == 400
    assert client.post(target, {**data, "amount": "50,00"}).status_code == 302
    page = assert_safe(client.get(url(ready, "charge", charge.sysid)))
    assert "Encerrada com baixa" in page and REASON in page and "Baixado" in page and target not in page
    assert "Cancelar a conta" not in page
    assert client.get(target).status_code == 302  # nothing left to write off
    with ready.as_user(ready.a.reception) as actor:
        (row,) = service().write_offs(actor=actor, charge_id=charge.sysid)
    undo = url(ready, "write_off_reverse", row.sysid)
    assert "Estornar a baixa" in assert_safe(client.get(f"{undo}?charge={charge.sysid}"))
    fields = {"revision": row.revision, "charge": charge.sysid, "confirmed": "1"}
    assert client.post(undo, {**fields, "reason": ""}).status_code == 400
    assert client.post(undo, {**fields, "reason": "Recurso aceito"}).status_code == 302
    page = assert_safe(client.get(url(ready, "charge", charge.sysid)))
    assert "Estornada" in page and "Recurso aceito" in page and target in page
    for user in (ready.a.doctor,):
        assert client_for(user).get(target).status_code == 404
        assert client_for(user).post(undo, {**fields, "reason": "x"}).status_code == 404
