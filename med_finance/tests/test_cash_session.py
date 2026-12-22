"""Cash sessions: opening, supplies and withdrawals posted to the ledger, closing with the difference."""

from datetime import UTC, datetime, time, timedelta
from unittest import mock

import pytest

from skeleton.contrib.ledger.service_api import LedgerService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..service_api import FinanceService
from .helpers import prepare


def service():
    return FinanceService()


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def open_session(ready, user=None, amount=10000, key="open"):
    with ready.as_user(user or ready.a.reception) as actor:
        return service().open_session(actor=actor, opening_amount=amount, idempotency_key=key)


def move(ready, session, kind, amount, key, user=None):
    with ready.as_user(user or ready.a.reception) as actor:
        return service().add_movement(
            actor=actor, session_id=session.sysid, kind=kind, amount=amount, reason="Troco", idempotency_key=key
        )


def test_a_movement_is_posted_on_the_clinic_day(ready, subtests):
    """22:30 in São Paulo is 01:30 UTC of the next day: the entry takes the clinic's day, not the UTC one (#341)."""
    session = open_session(ready)
    today = ready.today()
    moments = {
        "22:30 in the clinic, the next day in UTC": datetime.combine(
            today + timedelta(days=1), time(1, 30), tzinfo=UTC
        ),
        "noon in the clinic": datetime.combine(today, time(15), tzinfo=UTC),
    }
    for name, moment in moments.items():
        with mock.patch("django.utils.timezone.now", return_value=moment):
            movement = move(ready, session, "supply", 100, name)
        with ready.as_user(ready.a.admin) as actor:
            entries = service().ledger_entries(actor=actor, start=today, end=today + timedelta(days=1))
        (entry,) = (item for item in entries.items if item.source_id == movement.sysid)
        with subtests.test(name):
            assert entry.date == today


def test_open_move_and_close(ready, subtests):
    session = open_session(ready)
    assert open_session(ready).sysid == session.sysid
    with pytest.raises(Conflict) as error:
        open_session(ready, key="second")
    assert error.value.code == "session_already_open"
    supply = move(ready, session, "supply", 5000, "s1")
    assert move(ready, session, "supply", 5000, "s1").sysid == supply.sysid
    move(ready, session, "withdrawal", 3000, "w1")
    with pytest.raises(Conflict) as error:
        move(ready, session, "withdrawal", 100000, "w2")
    assert error.value.code == "insufficient_cash"
    for kind, amount in (("gift", 10), ("supply", 0), ("supply", -5)):
        with subtests.test(kind=kind, amount=amount), pytest.raises(InvalidInput):
            move(ready, session, kind, amount, f"bad-{kind}-{amount}")
    with ready.as_user(ready.a.reception) as actor:
        report = service().session_report(actor=actor, session_id=session.sysid)
        assert (report.supplies, report.withdrawals, report.expected_cash) == (5000, 3000, 12000)
        closed = service().close_session(
            actor=actor, session_id=session.sysid, counted_amount=11500, expected_revision=session.revision
        )
    assert (closed.expected_amount, closed.difference, closed.status) == (12000, -500, "closed")
    with pytest.raises(Conflict) as error:
        move(ready, session, "supply", 100, "late")
    assert error.value.code == "session_closed"
    assert open_session(ready, key="next").sysid != session.sysid


def test_movements_are_posted_to_the_ledger(ready):
    session = open_session(ready)
    supply = move(ready, session, "supply", 5000, "s1")
    with ready.as_user(ready.a.reception) as actor:
        (entry,) = LedgerService().entries_for_source(
            actor=actor, table_key="med_finance.cashmovement", record_id=supply.sysid
        )
    assert entry.sysid == supply.ledger_entry_id and entry.total == 5000


def test_who_receives_at_the_desk_closes_it_whoever_opened_it(ready):
    """#196: the finance team checks and closes the session the reception opened."""
    session = open_session(ready)
    with ready.as_user(ready.a.finance) as finance:
        closed = service().close_session(
            actor=finance, session_id=session.sysid, counted_amount=9500, expected_revision=session.revision
        )
    assert (closed.status, closed.opened_by_id, closed.closed_by_id) == (
        "closed",
        ready.a.reception.pk,
        ready.a.finance.pk,
    )
    assert (closed.expected_amount, closed.difference) == (10000, -500) and closed.closed_at is not None
    with ready.as_user(ready.a.reception) as actor, pytest.raises(Conflict) as error:
        service().close_session(
            actor=actor, session_id=session.sysid, counted_amount=0, expected_revision=closed.revision
        )
    assert error.value.code == "session_closed"


def test_who_only_reads_the_desk_does_not_close_it(ready):
    session = open_session(ready)
    grant_desk_reading(ready)
    with ready.as_user(ready.a.doctor) as reader:
        assert service().current_session(actor=reader).sysid == session.sysid  # Reads the desk.
        with pytest.raises(Forbidden):
            service().close_session(actor=reader, session_id=session.sysid, counted_amount=0, expected_revision=1)
    with ready.as_user(ready.b.reception, ready.org_b) as outsider, pytest.raises(NotFound):
        service().close_session(actor=outsider, session_id=session.sysid, counted_amount=0, expected_revision=1)
    with ready.as_user(ready.a.reception) as actor:
        assert service().current_session(actor=actor).status == "open"


def test_no_access_to_the_desk_reads_no_session(ready):
    session = open_session(ready)
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises(NotFound):
        service().current_session(actor=doctor)
    with ready.as_user(ready.b.reception, ready.org_b) as outsider, pytest.raises(NotFound):
        service().session_report(actor=outsider, session_id=session.sysid)


def grant_desk_reading(ready):
    """The professionals read the desk of A (the setup's "só consultam"), without changing it."""
    from skeleton.service_api.access import AccessService

    with ready.as_user(ready.a.admin) as admin:
        (desk,) = service().desks(actor=admin)
        AccessService().grant_record_access(
            actor=admin,
            table_key="med_finance.cashdesk",
            record_id=desk.sysid,
            action="read",
            group_id=ready.a.groups["professionals"],
        )


# ------------------------------------------------------------------------------------ the pages (#196)


def page_client(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def close_url(ready, session):
    from django.urls import reverse

    return reverse("med_finance:session_close", args=(ready.org_a.pk, session.sysid))


def desk_url(ready):
    from django.urls import reverse

    return reverse("med_finance:desk", args=(ready.org_a.pk,))


def test_the_finance_team_closes_through_the_page_the_session_the_reception_opened(ready):
    from django.urls import reverse

    session = open_session(ready)
    client = page_client(ready.a.finance)
    desk = client.get(desk_url(ready)).content.decode()
    assert close_url(ready, session) in desk and "Você só consulta este caixa" not in desk
    assert "Conferir" in client.get(close_url(ready, session)).content.decode()
    sent = {"counted_amount": "95,00", "note": "", "revision": session.revision}
    check = client.post(close_url(ready, session), sent)
    assert check.status_code == 200 and "Faltaram R$ 5,00" in check.content.decode().replace("&nbsp;", " ")
    closed = client.post(close_url(ready, session), {**sent, "confirmed": "1"})
    session_url = reverse("med_finance:session", args=(ready.org_a.pk, session.sysid))
    assert closed.status_code == 302 and closed["Location"] == session_url
    with ready.as_user(ready.a.finance) as finance:
        report = service().session_report(actor=finance, session_id=session.sysid)
    assert (report.session.status, report.session.closed_by_id, report.session.difference) == (
        "closed",
        ready.a.finance.pk,
        -500,
    )
    page = client.get(session_url).content.decode()
    closer = page.split("e fechado em", 1)[1].split("</p>", 1)[0]
    # The core draws the name alone, without the person's identifier.
    assert "finance-a" in closer and "Pessoa indisponível" not in closer
    assert "reception-a" in page.split("aberto em", 1)[1].split("e fechado em", 1)[0]


def test_a_closed_session_is_not_closed_again_and_the_page_says_so(ready):
    session = open_session(ready)
    with ready.as_user(ready.a.reception) as actor:
        closed = service().close_session(
            actor=actor, session_id=session.sysid, counted_amount=10000, expected_revision=session.revision
        )
    client = page_client(ready.a.finance)
    for step in ({}, {"confirmed": "1"}):
        response = client.post(
            close_url(ready, session), {"counted_amount": "1,00", "revision": closed.revision, **step}, follow=True
        )
        assert response.status_code == 200 and "Este caixa já foi fechado" in response.content.decode()
    with ready.as_user(ready.a.reception) as actor:
        report = service().session_report(actor=actor, session_id=session.sysid)
    assert (report.session.counted_amount, report.session.closed_by_id) == (10000, ready.a.reception.pk)


def test_who_only_reads_the_desk_sees_no_close_and_the_address_refuses_it(ready):
    from django.urls import reverse

    session = open_session(ready)
    grant_desk_reading(ready)
    client = page_client(ready.a.doctor)
    desk = client.get(desk_url(ready))
    html = desk.content.decode()
    assert desk.status_code == 200 and "Fechar o caixa" not in html
    assert "Você só consulta este caixa" in html and "a Recepção e o Financeiro" in html
    # #239: no way to the pages of moving cash or closing, and their addresses refuse it.
    movement = reverse("med_finance:session_movement", args=(ready.org_a.pk, session.sysid))
    assert close_url(ready, session) not in html and movement not in html
    assert client.get(close_url(ready, session)).status_code == 404 and client.get(movement).status_code == 404
    moved = {"kind": "supply", "amount": "1,00", "reason": "Troco", "idempotency_key": "m"}
    assert client.post(movement, moved).status_code == 404
    sent = {"counted_amount": "100,00", "revision": session.revision}
    for step in ({}, {"confirmed": "1"}):
        assert client.post(close_url(ready, session), {**sent, **step}).status_code == 404
    with ready.as_user(ready.a.reception) as actor:
        assert service().current_session(actor=actor).status == "open"
