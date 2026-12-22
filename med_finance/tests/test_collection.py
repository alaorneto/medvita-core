"""Charging the patient and what the desk shows around it (#465): the services and their pages."""

import csv
import io
from datetime import date, timedelta

import pytest
from django.utils import timezone

from applications.med_patients.service_api import CoverageInput, PatientService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.jobs import run_pending_jobs
from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

from .. import extension
from ..service_api import (
    ChargeItemInput,
    FinanceService,
    PaymentConsequence,
    PaymentLink,
    SentNotice,
    register_charge_notices,
    register_payment_consequence,
    register_payment_link,
)
from .helpers import book, new_patient
from .test_scheduling_integration import complete
from .test_views import assert_safe, client_for, ready, url

__all__ = ["ready"]

PURPOSE = "med_patients.contact"
EMAIL = "ana.exemplo@example.test"


@pytest.fixture
def providers():
    with extension.isolated_providers():
        yield


def service():
    return FinanceService()


def reachable(ready, name="Ana Exemplo", **values):
    """A patient who agreed to be contacted, by e-mail."""
    values = {"email": EMAIL, "contact_preference": "email", "birth_date": date(1980, 1, 1), **values}
    patient = new_patient(ready, full_name=name, **values)
    with ready.as_user(ready.a.reception) as actor:
        PatientService().grant_consent(
            actor=actor,
            patient_id=patient.sysid,
            purpose=PURPOSE,
            collected_via="paper",
            idempotency_key=f"grant-{patient.sysid}",
        )
    return patient


def bill(ready, patient, *, days=0, amount=25000, key="bill", description="Consulta particular"):
    """A confirmed charge due ``days`` from today."""
    due = ready.today() + timedelta(days=days)
    with ready.as_user(ready.a.reception) as actor:
        return (
            service()
            .create_charge(
                actor=actor,
                patient_id=patient.sysid,
                items=(ChargeItemInput(description=description, unit_amount=amount),),
                due_date=due,
                idempotency_key=key,
            )
            .charge
        )


def receive(ready, charge, *, amount=10000, method="pix", key="pay"):
    with ready.as_user(ready.a.reception) as actor:
        if service().current_session(actor=actor) is None:
            service().open_session(actor=actor, opening_amount=5000, idempotency_key=f"open-{key}")
        payment = service().register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method=method,
            amount=amount,
            expected_revision=service().charge(actor=actor, charge_id=charge.sysid).charge.revision,
            idempotency_key=key,
        )
        (receipt,) = [
            item
            for item in service().receipts(actor=actor, charge_id=charge.sysid).items
            if item.payment_id == payment.sysid
        ]
        return payment, receipt


def close(ready, counted):
    with ready.as_user(ready.a.reception) as actor:
        session = service().current_session(actor=actor)
        return service().close_session(
            actor=actor, session_id=session.sysid, counted_amount=counted, expected_revision=session.revision
        )


# ------------------------------------------------------------------------------- the receivables


def test_the_overview_counts_what_is_late_soon_and_received(ready):
    patient = new_patient(ready)
    late = bill(ready, patient, days=-12, key="late")
    bill(ready, patient, days=-3, amount=9000, key="late-2")
    bill(ready, patient, days=0, amount=7000, key="today")
    bill(ready, patient, days=7, amount=5000, key="soon")
    bill(ready, patient, days=8, amount=1000, key="later")
    receive(ready, late)
    today = ready.today()
    with ready.as_user(ready.a.finance) as actor:
        found = service().charges_overview(actor=actor)
        ordered = service().charges(
            actor=actor, outstanding=True, end=today - timedelta(days=1), oldest_due_first=True, page_size=1
        )
        second = service().charges(
            actor=actor,
            outstanding=True,
            end=today - timedelta(days=1),
            oldest_due_first=True,
            page_size=1,
            cursor=ordered.next_cursor,
        )
    assert (found.overdue_total, found.overdue_count, found.oldest_due) == (24000, 2, today - timedelta(days=12))
    assert (found.soon_total, found.soon_count, found.due_today) == (12000, 2, 1)
    assert (found.received, found.received_count) == (10000, 1)
    assert [ordered.items[0].total, second.items[0].total, second.next_cursor] == [25000, 9000, None]
    with ready.as_user(ready.b.finance, ready.org_b) as other:
        empty = service().charges_overview(actor=other)
    assert (empty.overdue_count, empty.soon_count, empty.received_count, empty.oldest_due) == (0, 0, 0, None)


def test_the_receivables_take_the_ranges_of_the_page(ready):
    patient = new_patient(ready)
    for days in (-1, -7, -8, -30, -31, 2):
        bill(ready, patient, days=days, amount=1000, key=f"due{days}")
    with ready.as_user(ready.a.finance) as actor:
        report = service().receivables(actor=actor, ranges=(7, 30))
        assert [(item.name, item.count) for item in report.buckets] == [
            ("current", 1),
            ("1-7", 2),
            ("8-30", 2),
            ("30+", 1),
        ]
        assert [item.name for item in service().receivables(actor=actor).buckets][-1] == "90+"
        for ranges in ((), (30, 7), (7, 7), (0,), ("7",), [7]):
            with pytest.raises(InvalidInput):
                service().receivables(actor=actor, ranges=ranges)
    page = assert_safe(client_for(ready.a.finance).get(url(ready, "receivables")))
    assert "De 1 a 7 dias" in page and "Mais de 30 dias" in page and "?status=outstanding&amp;due_to=" in page


# ----------------------------------------------------------------------------------- the reminder


def test_the_reminder_leaves_once_with_the_link_and_no_health_data(ready, providers, mailoutbox):
    register_payment_link("med_finance.test", lambda *, actor, charge_id: PaymentLink("https://pay.example.test/ab12"))
    patient = reachable(ready)
    charge = bill(ready, patient, days=-12, description="Consulta de dermatologia")
    with ready.as_user(ready.a.reception) as actor:
        draft = service().reminder_draft(actor=actor, charge_id=charge.sysid)
        assert (draft.allowed, draft.reason, draft.channel) == (True, "", "email")
        assert charge.code in draft.text and "250,00" in draft.text and "https://pay.example.test/ab12" in draft.text
        assert "dermatologia" not in draft.text
        send = {"actor": actor, "charge_id": charge.sysid, "expected_revision": charge.revision}
        with pytest.raises(Conflict) as stale:
            service().send_reminder(**{**send, "expected_revision": charge.revision + 1}, idempotency_key="k")
        assert stale.value.code == "stale_revision"
        sent = service().send_reminder(**send, idempotency_key="k")
        assert service().send_reminder(**send, idempotency_key="k") == sent  # Two clicks, one notice.
        assert service().charge_notices(actor=actor, charge_ids=(charge.sysid,)) == (sent,)
        assert (sent.kind, sent.channel, sent.sent_by_id) == ("reminder", "email", ready.a.reception.pk)
    run_pending_jobs()
    assert [(message.to, message.body) for message in mailoutbox] == [([EMAIL], draft.text)]


def test_a_reminder_is_refused_with_the_reason(ready):
    silent = new_patient(ready, full_name="Sem Consentimento", email="b@example.test", contact_preference="email")
    caller = reachable(ready, "Prefere Telefone", contact_preference="phone", phone="61999990003")
    first, second = bill(ready, silent, key="one"), bill(ready, caller, key="two")
    with ready.as_user(ready.a.reception) as actor:
        for charge, reason in ((first, "no_consent"), (second, "phone")):
            draft = service().reminder_draft(actor=actor, charge_id=charge.sysid)
            assert (draft.allowed, draft.reason, bool(draft.phone)) == (False, reason, reason == "phone")
            with pytest.raises(Conflict) as refused:
                service().send_reminder(
                    actor=actor, charge_id=charge.sysid, expected_revision=charge.revision, idempotency_key=reason
                )
            assert (refused.value.code, str(refused.value.detail)) == ("cannot_notify", reason)
            assert service().charge_notices(actor=actor, charge_ids=(charge.sysid,)) == ()
        service().cancel_charge(
            actor=actor, charge_id=first.sysid, reason="Duplicada", expected_revision=first.revision
        )
        with pytest.raises(Conflict) as closed:
            service().reminder_draft(actor=actor, charge_id=first.sysid)
        assert closed.value.code == "not_open"


def test_who_charges_and_reads_the_notices(ready):
    charge = bill(ready, reachable(ready))

    def send(actor):
        return service().send_reminder(
            actor=actor, charge_id=charge.sysid, expected_revision=charge.revision, idempotency_key="k"
        )

    with ready.as_user(ready.a.doctor) as doctor, pytest.raises((NotFound, Forbidden)):
        send(doctor)
    with ready.as_user(ready.b.reception, ready.org_b) as other:
        with pytest.raises(NotFound):
            send(other)
        assert service().charge_notices(actor=other, charge_ids=(charge.sysid,)) == ()
    with ready.as_user(ready.a.reception) as actor:
        assert_rejects_other_actor(lambda: send(ready.a.admin))
        send(actor)
        with pytest.raises(InvalidInput):
            service().charge_notices(actor=actor, charge_ids=(charge.sysid,) * 51)
    with ready.as_user(ready.b.finance, ready.org_b) as other:
        assert service().charge_notices(actor=other, charge_ids=(charge.sysid,)) == ()
    assert_unavailable_when_disabled(
        ready.caller(send, ready.a.reception), disabled=lambda: ready.app_disabled("med_finance")
    )


def test_the_notices_of_another_app_show_with_the_ones_sent_here(ready, providers):
    asked = []

    def automatic(*, actor, charge_ids):
        asked.append(charge_ids)
        return tuple(SentNotice(item, timezone.now(), "whatsapp", "Automático") for item in charge_ids)

    def broken(*, actor, charge_ids):
        raise RuntimeError("provider")

    register_charge_notices("med_finance.auto", automatic)
    register_charge_notices("med_finance.broken", broken)
    charge = bill(ready, new_patient(ready), days=-2)
    with ready.as_user(ready.a.reception) as actor:
        (notice,) = service().charge_notices(actor=actor, charge_ids=(charge.sysid,))
    assert (notice.kind, notice.label, notice.sent_by_id) == ("external", "Automático", None)
    page = assert_safe(client_for(ready.a.reception).get(url(ready, "charges")))
    assert "por WhatsApp" in page and len(asked) == 2  # One read for the whole page.


# ------------------------------------------------------------ part of the balance written off (#468)


def write_off(ready, charge, amount, key="write-off"):
    with ready.as_user(ready.a.reception) as actor:
        return service().write_off_charge(
            actor=actor,
            charge_id=charge.sysid,
            amount=amount,
            reason="Desconto combinado depois",
            expected_revision=service().charge(actor=actor, charge_id=charge.sysid).charge.revision,
            idempotency_key=key,
        )


def test_what_was_written_off_is_not_charged_nor_counted(ready, subtests):
    """A charge of R$ 250,00 with R$ 100,00 paid and R$ 30,00 written off: R$ 120,00 is what is left everywhere."""
    late = bill(ready, reachable(ready), days=-3, key="late")
    soon = bill(ready, new_patient(ready, full_name="Bruno Demonstração"), days=2, amount=9000, key="soon")
    receive(ready, late)
    write_off(ready, late, 3000)
    write_off(ready, soon, 1000, key="soon-off")
    today = ready.today()
    with subtests.test("the counts"), ready.as_user(ready.a.finance) as actor:
        found = service().charges_overview(actor=actor)
        assert (found.overdue_total, found.overdue_count) == (12000, 1)
        assert (found.soon_total, found.soon_count, found.received) == (8000, 1, 10000)
        rows = service().receivables(actor=actor, as_of=today)
        assert rows.total == 20000
    with subtests.test("the text the patient receives"), ready.as_user(ready.a.reception) as actor:
        text = service().reminder_draft(actor=actor, charge_id=late.sysid).text
        assert "Falta pagar R$ 120,00 da conta" in text and "150,00" not in text and "baixa" not in text.lower()
    client = client_for(ready.a.reception)
    with subtests.test("the list"):
        page = assert_safe(client.get(url(ready, "charges"))).replace("\u00a0", " ")
        assert "<strong>R$ 120,00</strong>" in page and "pagou R$ 100,00 de R$ 250,00" in page
        assert "baixado R$ 30,00" in page and "Vencida há 3 dias" in page
    with subtests.test("the charge"):
        page = assert_safe(client.get(url(ready, "charge", late.sysid))).replace("\u00a0", " ")
        assert "Falta pagar R$ 120,00 de R$ 250,00 · Pago R$ 100,00 · Baixado R$ 30,00" in page
        assert 'value="120,00"' in page  # "Receber" comes with what is left.
        places = [page.index(f'id="{name}"') for name in ("pay-heading", "charge-write-offs", "write-off-heading")]
        assert places == sorted(places)
        assert "Uma conta com pagamento ou baixa não é cancelada" in page and "Cancelar conta" not in page
        assert client.get(url(ready, "charge_action", late.sysid, "cancel")).status_code == 404
        # Nothing was paid here: what was written off is enough to refuse it.
        assert client.get(url(ready, "charge_action", soon.sysid, "cancel")).status_code == 404


def test_a_charge_closed_by_a_write_off_is_neither_late_nor_received(ready, subtests):
    charge = bill(ready, reachable(ready), days=-3, key="late")
    receive(ready, charge)
    row = write_off(ready, charge, 15000)
    client = client_for(ready.a.reception)
    address = url(ready, "charges")
    for query, listed in (("", False), ("?show=paid", False), ("?show=all", True), ("?status=written_off", True)):
        with subtests.test(query=query):
            page = assert_safe(client.get(address + query))
            assert (charge.code in page) == listed
            if listed:
                assert "Encerrada com baixa" in page and "Vencida há" not in page
    with subtests.test("no reminder"):
        assert url(ready, "charge_remind", charge.sysid) not in assert_safe(client.get(address + "?show=all"))
        with ready.as_user(ready.a.reception) as actor, pytest.raises(Conflict) as refused:
            service().reminder_draft(actor=actor, charge_id=charge.sysid)
        assert refused.value.code == "not_open"
    with subtests.test("reversing it says what comes back and what stays"):
        page = assert_safe(client.get(f"{url(ready, 'write_off_reverse', row.sysid)}?charge={charge.sysid}"))
        page = page.replace("\u00a0", " ")
        assert "O que acontece" in page and f"R$ 150,00 voltam a ficar em aberto na conta {charge.code}." in page
        assert "Os pagamentos e os recibos da conta não mudam." in page and "Motivo do estorno" in page


# ------------------------------------------------------------------------------------ the pages


def test_the_charges_open_on_the_overdue_and_charge_in_one_step(ready, mailoutbox):
    late = bill(ready, reachable(ready), days=-12, key="late")
    soon = bill(ready, new_patient(ready, full_name="Bruno Demonstração"), days=3, key="soon")
    client = client_for(ready.a.reception)
    page = assert_safe(client.get(url(ready, "charges")))
    assert late.code in page and soon.code not in page
    assert "Vencida há 12 dias" in page and "Não avisada" in page
    assert soon.code in assert_safe(client.get(url(ready, "charges") + "?show=soon"))
    assert soon.code in assert_safe(client.post(url(ready, "charges"), {"q": "Bruno"}))  # The search sees them all.
    remind = url(ready, "charge_remind", late.sysid)
    assert f"{remind}?back=charges" in page
    asked = assert_safe(client.get(f"{remind}?back=charges"))
    assert "Olá, Ana." in asked and "Enviar cobrança" in asked and EMAIL not in asked
    data = {"revision": late.revision, "idempotency_key": "k", "back": "charges"}
    for _click in range(2):
        assert client.post(remind, data)["Location"] == url(ready, "charges")
    page = assert_safe(client.get(url(ready, "charges")))
    assert "por e-mail" in page and "Cobrança enviada por e-mail." in page
    run_pending_jobs()
    assert len(mailoutbox) == 1
    stale = client.post(remind, {**data, "revision": 99, "idempotency_key": "other"})
    assert stale.status_code == 400 and "O registro mudou" in stale.content.decode()
    assert client_for(ready.a.doctor).get(remind).status_code == 404
    assert client_for(ready.b.reception).get(url(ready, "charge_remind", late.sysid)).status_code in (403, 404)


def test_the_reminder_page_says_why_it_cannot_go(ready):
    charge = bill(ready, new_patient(ready, email="b@example.test", contact_preference="email"))
    page = assert_safe(client_for(ready.a.reception).get(url(ready, "charge_remind", charge.sysid)))
    assert "não autorizou receber avisos" in page and "Abrir os consentimentos" in page
    assert "Enviar cobrança" not in page


def test_the_receipt_just_received_leads_back_to_the_reception_and_is_sent(ready, mailoutbox):
    patient = reachable(ready)
    charge = bill(ready, patient)
    client = client_for(ready.a.reception)
    client.post(url(ready, "session_open"), {"opening_amount": "0", "idempotency_key": "o"})
    paid = client.post(
        url(ready, "charge_action", charge.sysid, "pay"),
        {"method": "pix", "amount": "100,00", "revision": charge.revision, "idempotency_key": "p"},
    )
    page = assert_safe(client.get(paid["Location"]))
    assert "recebido agora" in page and "Voltar à recepção" in page
    assert "Pagamento em parte da conta" in page and "não substitui a nota fiscal" in page
    printed = assert_safe(client.get(paid["Location"] + "print/"))
    assert "Pagamento em parte da conta" in printed
    other = assert_safe(client_for(ready.a.finance).get(paid["Location"]))
    assert "recebido agora" not in other and "Voltar à recepção" not in other
    send = paid["Location"] + "send/"
    asked = assert_safe(client.get(send))
    assert "Enviar recibo" in asked and "Consulta particular" not in asked
    for _click in range(2):
        assert client.post(send, {"idempotency_key": "k"})["Location"] == paid["Location"]
    run_pending_jobs()
    assert len(mailoutbox) == 1 and "Recibo" in mailoutbox[0].body
    assert "Enviar de novo" in assert_safe(client.get(paid["Location"]))
    # A receipt sent is not a reminder of the charge.
    assert "Nenhum aviso enviado ainda." in assert_safe(client.get(url(ready, "charge_remind", charge.sysid)))
    assert client_for(ready.a.doctor).post(send, {"idempotency_key": "z"}).status_code == 404


# ----------------------------------------------------------------------------------- the reversal


def test_the_reversal_says_only_what_applies(ready, providers):
    register_payment_consequence(
        "med_finance.test",
        lambda *, actor, payment_id: PaymentConsequence(
            ("A nota 41 é cancelada na prefeitura.",), ("Cancelar no aplicativo oficial até 31/12.",)
        ),
    )
    charge = bill(ready, new_patient(ready, full_name="Ana Exemplo"))
    payment, receipt = receive(ready, charge)
    with ready.as_user(ready.a.reception) as actor:
        check = service().reversal_check(actor=actor, payment_id=payment.sysid)
    assert (check.receipt_number, check.session_closed_on) == (receipt.number, None)
    assert check.effects == ("A nota 41 é cancelada na prefeitura.",)
    close(ready, 5000)
    client = client_for(ready.a.reception)
    address = f"{url(ready, 'payment_reverse', payment.sysid)}?charge={charge.sysid}"
    page = assert_safe(client.get(address))
    today = f"{ready.today():%d/%m}"
    for text in (
        "voltam a ficar em aberto",
        f"O recibo {receipt.number} é anulado",
        "A nota 41 é cancelada",
        f"O caixa de {today} já fechou e continua como está.",
        "Depois do estorno, falta você",
        "Cancelar no aplicativo oficial até 31/12.",
    ):
        assert text in page, text
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises((NotFound, Forbidden)):
        service().reversal_check(actor=doctor, payment_id=payment.sysid)
    with ready.as_user(ready.b.reception, ready.org_b) as other, pytest.raises(NotFound):
        service().reversal_check(actor=other, payment_id=payment.sysid)
    with ready.as_user(ready.a.reception) as actor:
        service().reverse_payment(
            actor=actor,
            payment_id=payment.sysid,
            reason="Engano",
            expected_revision=payment.revision,
            void_receipt=True,
        )
        with pytest.raises(Conflict) as again:
            service().reversal_check(actor=actor, payment_id=payment.sysid)
        assert again.value.code == "reversed"
        with pytest.raises(Conflict) as voided:
            service().receipt_draft(actor=actor, receipt_id=receipt.sysid)
        assert voided.value.code == "receipt_voided"
        closed = service().sessions(actor=actor).items[0]
    assert (closed.expected_amount, closed.difference) == (5000, 0)  # The closing stays as it was.


# ---------------------------------------------------------------------------------------- the desk


def test_the_desk_shows_the_closings_and_the_last_counted_cash(ready):
    client = client_for(ready.a.reception)
    receive(ready, bill(ready, new_patient(ready)), method="cash")
    session = close(ready, 14000)
    page = assert_safe(client.get(url(ready, "desk")))
    assert "Faltaram R$\u00a010,00" in page and "com R$\u00a0140,00 em dinheiro" in page
    listed = assert_safe(client.get(url(ready, "sessions")))
    assert url(ready, "session", session.sysid) in listed and "Faltaram" in listed
    closed = assert_safe(client.get(url(ready, "session", session.sysid)))
    assert "Como chegou ao esperado" in closed and "Caixa fechado" in closed
    daily = assert_safe(client.get(url(ready, "daily")))
    assert url(ready, "session", session.sysid) in daily and "Faltaram" in daily
    assert client_for(ready.a.doctor).get(url(ready, "sessions")).status_code == 404
    other = assert_safe(client_for(ready.b.reception).get(url(ready, "sessions", organization=ready.org_b)))
    assert "Nenhum caixa fechado ainda." in other


def test_closing_warns_of_the_appointments_without_a_charge(ready):
    patient = new_patient(ready, full_name="Téo Modelo")
    complete(ready, book(ready, patient))
    bill(ready, patient)
    client = client_for(ready.a.reception)
    client.post(url(ready, "session_open"), {"opening_amount": "50,00", "idempotency_key": "o"})
    with ready.as_user(ready.a.reception) as actor:
        session = service().current_session(actor=actor)
        check = service().closing_check(actor=actor, session_id=session.sysid, counted_amount=5000)
    assert (check.open_charges, check.open_total, len(check.unbilled)) == (1, 25000, 1)
    page = assert_safe(
        client.post(
            url(ready, "session_close", session.sysid), {"counted_amount": "40,00", "revision": session.revision}
        )
    )
    for text in ("1 atendimento de hoje sem conta", "Téo Modelo", "1 conta em aberto", "Faltaram"):
        assert text in page, text
    with ready.as_user(ready.a.reception) as actor:
        assert service().current_session(actor=actor) is not None  # Nothing closed yet.


def test_the_health_plan_appointments_are_left_out_and_exported_without_the_patient(ready):
    patient = new_patient(ready, full_name="Paciente Conveniado")
    with ready.as_user(ready.a.reception) as actor:
        PatientService().add_coverage(
            actor=actor,
            patient_id=patient.sysid,
            data=CoverageInput(insurer_name="=Plano Bom", plan_name="Ouro", card_number="998877"),
        )
    seen = complete(ready, book(ready, patient, payment_kind="insurance", readers=("finance",)))
    start = timezone.now() - timedelta(days=1)
    with ready.as_user(ready.a.reception) as actor:
        assert service().insured_count(actor=actor, start=start) == 1
        assert service().insured_count(actor=actor, start=start, patient_id=patient.sysid) == 1
        (row,) = service().insured_appointments(actor=actor, start=start)
        assert (row.code, row.professional_name) == (seen.code, "Dra. Ana")
        assert service().unbilled_appointments(actor=actor, start=start) == ()
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises(NotFound):
        service().insured_appointments(actor=doctor, start=start)
    with ready.as_user(ready.b.reception, ready.org_b) as other:
        assert service().insured_appointments(actor=other, start=start) == ()
    client = client_for(ready.a.reception)
    desk = assert_safe(client.get(url(ready, "desk")))
    assert "Exportar por operadora" in desk
    new = assert_safe(client.get(url(ready, "charge_new") + f"?patient={patient.sysid}"))
    assert "1 consulta por convênio" in new and "não vira conta aqui" in new
    exported = client.get(url(ready, "insured_csv"))
    text = exported.content.decode("utf-8-sig")
    lines = list(csv.reader(io.StringIO(text), delimiter=";"))
    assert len(lines) == 2 and seen.code in lines[1]
    assert not lines[1][0].startswith("=")
    assert "Conveniado" not in text and "998877" not in text and patient.code not in text
    assert "Conveniado" not in exported["Content-Disposition"]
    assert client_for(ready.a.doctor).get(url(ready, "insured_csv")).status_code == 404


def test_receiving_an_appointment_opens_its_charge_at_receive(ready):
    appointment = book(ready, new_patient(ready))
    client = client_for(ready.a.reception)
    collect = url(ready, "collect", appointment.sysid)
    first, second = client.post(collect), client.post(collect)
    assert first.status_code == second.status_code == 302
    assert first["Location"] == second["Location"] and first["Location"].endswith("#pay-heading")
    with ready.as_user(ready.a.reception) as actor:
        (charge,) = service().charges(actor=actor).items  # Two clicks, one charge.
    page = assert_safe(client.get(first["Location"]))
    assert page.index('id="pay-heading"') < page.index(">Pagamentos</h2>") < page.index(">Itens</h2>")
    desk = assert_safe(client.get(url(ready, "desk")))
    assert charge.code in desk and "Para receber hoje" in desk


def test_the_patient_section_shows_what_is_late(ready):
    patient = new_patient(ready)
    charge = bill(ready, patient, days=-12)
    page = assert_safe(client_for(ready.a.reception).get(url(ready, "patient_section", patient.sysid)))
    assert "Vencida há 12 dias" in page and f"{url(ready, 'charge', charge.sysid)}#pay-heading" in page
