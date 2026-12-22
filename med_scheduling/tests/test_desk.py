"""The desk flows (#129, #130, #131): the reception board, booking and rescheduling, and the appointment page."""

import re
from datetime import datetime, time, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from ..reception_views import _waited, desk_state
from ..service_api import CHECK_IN_UNDO_MINUTES, AppointmentActionInfo, SchedulingService
from .booking import SP, at, prepare, second_schedule
from .helpers import arrival_clock

# The decorative icons before a label (#144) are left out of markup comparisons.
ICON = re.compile(r"<svg\b[^>]*>.*?</svg>", re.S)


def without_icons(html):
    return ICON.sub("", html)


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args, organization=None):
    return reverse(f"med_scheduling:{name}", args=((organization or ready.org_a).pk, *args))


def page(client, address, **query):
    response = client.get(address, query)
    assert response.status_code == 200, response.status_code
    return without_icons(response.content.decode())


def content(html):
    """The page from its heading on: the app's own part, without the shell of the core."""
    return html[html.index("<h1") :]


def row_of(ready, appointment_id, user=None):
    with ready.as_user(user or ready.a.reception) as actor:
        return SchedulingService().appointment(actor=actor, appointment_id=appointment_id)


def fit_in(ready, starts_at, key):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().book(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            starts_at=starts_at,
            fit_in=True,
            idempotency_key=key,
        )


def step(ready, name, appointment):
    with ready.as_user(ready.a.reception) as actor:
        current = SchedulingService().appointment(actor=actor, appointment_id=appointment.sysid).appointment
        with arrival_clock(name, current):
            return getattr(SchedulingService(), name)(
                actor=actor, appointment_id=appointment.sysid, expected_revision=current.revision
            )


@pytest.fixture
def afternoon(ready, monkeypatch):
    """Today at 15:00 on the practice's clock, fixed: the reception and the service read the same clock."""
    today = timezone.localdate(timezone=SP)
    fixed = datetime.combine(today, time(15), tzinfo=SP)
    clock = SimpleNamespace(now=fixed)
    monkeypatch.setattr("django.utils.timezone.now", lambda: clock.now)
    return clock


# ------------------------------------------------------------------------ the desk state, pure


def fake(status, starts_at, *, arrived_at=None, mode="booked"):
    return SimpleNamespace(
        status=status, starts_at=starts_at, ends_at=starts_at + timedelta(minutes=30), mode=mode, arrived_at=arrived_at
    )


def test_the_wait_and_the_delay_follow_the_clock(monkeypatch):
    now = datetime(2026, 11, 24, 15, 0, tzinfo=SP)
    monkeypatch.setattr("django.utils.timezone.now", lambda: now)
    late = desk_state(fake("confirmed", now - timedelta(minutes=5)), now, writable=True)
    assert late["late"] and late["no_show"] and late["check_in"] and not late["confirm"]
    ahead = desk_state(fake("scheduled", now + timedelta(minutes=5)), now, writable=True)
    assert not ahead["late"] and not ahead["no_show"] and ahead["confirm"] and ahead["check_in"]
    walk_in = desk_state(fake("scheduled", now - timedelta(minutes=5), mode="walk_in"), now, writable=True)
    assert not walk_in["late"]  # A walk-in has no time to be late for.
    waiting = desk_state(
        fake("arrived", now - timedelta(hours=1), arrived_at=now - timedelta(minutes=12)), now, writable=True
    )
    assert waiting["waited"] == "há 12 min" and waiting["undo"] is False and not waiting["late"]
    fresh = desk_state(
        fake("arrived", now, arrived_at=now - timedelta(minutes=CHECK_IN_UNDO_MINUTES)), now, writable=True
    )
    assert fresh["undo"] is True
    assert desk_state(fake("arrived", now, arrived_at=now), now, writable=False)["undo"] is False
    reader = desk_state(fake("scheduled", now - timedelta(minutes=5)), now, writable=False)
    assert not (reader["confirm"] or reader["check_in"] or reader["no_show"])
    assert (_waited(0), _waited(59), _waited(75)) == ("há menos de 1 min", "há 59 min", "há 1 h 15 min")


# ------------------------------------------------------------------------ the reception (#129)


def test_the_reception_board_says_who_with_whom_and_since_when(ready, afternoon, subtests):
    now = afternoon.now
    late = fit_in(ready, now - timedelta(minutes=30), "late")
    ahead = fit_in(ready, now + timedelta(hours=2), "ahead")
    waiting = fit_in(ready, now - timedelta(hours=1), "waiting")
    afternoon.now = now - timedelta(minutes=12)
    step(ready, "check_in", waiting)
    afternoon.now = now
    client = client_for(ready.a.reception)
    reception = url(ready, "reception")
    with subtests.test("one table: time, patient with the kind, wait, professional and state"):
        html = page(client, reception)
        assert 'http-equiv="refresh"' not in html
        board = content(html)
        assert board.count("<table") == 1 and "Consultas de hoje" in board and "<h1>Recepção de hoje, " in html
        assert "Dra. Ana" in board and "Maria Paciente Secreta" in board and "encaixe" in board
        assert 'class="cell-person"' in board and ">14:30</time>" in board and ">17:00</time>" in board
    with subtests.test("the wait, the place in the line and the delay"):
        assert "chegou às 14:48" in board and "12 min" in board and "desk-wait-long" not in board
        assert "É a próxima" in board and "1 esperando · 2 ainda vêm" in board
        assert board.count("Atrasada 30 min<") == 1  # Who is still expected after the start.
    with subtests.test("the chips count and filter, each one a link"):
        chips = re.search(r'<nav class="filter-chips"[^>]*>(.*?)</nav>', board, re.S).group(1)
        said = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", chips))
        for label in ("Todas 3", "Esperando 1", "Em atendimento 0", "Ainda vêm 2"):
            assert label in said, said
        assert f'href="{reception}?show=waiting#board"' in chips
        waiting_only = content(page(client, reception, show="waiting"))
        assert url(ready, "appointment", waiting.sysid) in waiting_only
        assert url(ready, "appointment", ahead.sysid) not in waiting_only
        late_only = content(page(client, reception, show="late"))
        assert url(ready, "appointment", late.sysid) in late_only
        assert url(ready, "appointment", ahead.sysid) not in late_only
        assert url(ready, "appointment", waiting.sysid) not in late_only
    with subtests.test("by the longest wait, or by the time"):
        order = [board.index(url(ready, "appointment", item.sysid)) for item in (waiting, late, ahead)]
        assert order == sorted(order)
        by_time = content(page(client, reception, order="time"))
        order = [by_time.index(url(ready, "appointment", item.sysid)) for item in (waiting, late, ahead)]
        assert order == sorted(order)  # 14:00, 14:30, 17:00
        assert '<option value="time" selected>' in by_time
    with subtests.test("no reload by itself: a link to refresh, the live status for the script"):
        assert f'href="{reception}" data-reception-refresh>Atualizar</a>' in html and ">15:00</time>" in html
        assert "Ao vivo · atualizado às 15:00" in html and "data-live-on" in html
        assert re.search(r'<script src="[^"]*med_scheduling\.js" defer></script>', html)
        assert 'aria-live="polite"' in html and "data-reception-board" in html
        assert "1 esperando, 1 atrasados e 0 em atendimento, de 3 hoje." in html
    with subtests.test("the day line, closed"):
        assert '<details class="day-timeline" id="linha-do-dia">' in board and "Agora · 15:00" in board
    with subtests.test("confirm, arrive and no-show from the board"):
        assert f'action="{url(ready, "transition", ahead.sysid, "confirm")}"' in board
        assert f'action="{url(ready, "check-in", late.sysid)}"' in board
        no_show = url(ready, "transition", late.sysid, "mark_no_show")
        assert f'href="{no_show}?next=reception"' in board
        # Not before the start: the appointment still ahead has no "Marcar falta".
        assert url(ready, "transition", ahead.sysid, "mark_no_show") not in board
        asked = page(client, no_show, next="reception")
        assert 'name="next" value="reception"' in asked
        response = client.post(
            no_show, {"revision": row_of(ready, late.sysid).appointment.revision, "next": "reception"}
        )
        assert (response.status_code, response["Location"]) == (302, reception)
        assert row_of(ready, late.sysid).appointment.status == "no_show"
        response = client.post(
            url(ready, "transition", ahead.sysid, "confirm"),
            {"revision": row_of(ready, ahead.sysid).appointment.revision, "next": "reception"},
        )
        assert (response.status_code, response["Location"]) == (302, reception)
        assert row_of(ready, ahead.sysid).appointment.status == "confirmed"


def test_an_arrival_is_undone_from_the_board_within_the_window(ready, afternoon, subtests):
    appointment = fit_in(ready, afternoon.now + timedelta(minutes=20), "soon")
    step(ready, "confirm", appointment)
    client = client_for(ready.a.reception)
    reception = url(ready, "reception")
    undo = url(ready, "undo-check-in", appointment.sysid)

    def revision():
        return row_of(ready, appointment.sysid).appointment.revision

    with subtests.test("offered right after the arrival, and back to confirmed"):
        client.post(url(ready, "check-in", appointment.sysid), {"revision": revision(), "next": "reception"})
        board = content(page(client, reception))
        assert f'action="{undo}"' in board and "Desfazer chegada" in board
        response = client.post(undo, {"revision": revision(), "next": "reception"}, follow=True)
        assert response.redirect_chain[-1][0] == reception
        assert "Chegada desfeita: a consulta voltou a ficar confirmada." in without_icons(response.content.decode())
        detail = row_of(ready, appointment.sysid)
        assert (detail.appointment.status, detail.arrived_at) == ("confirmed", None)
    with subtests.test("not after the window"):
        client.post(url(ready, "check-in", appointment.sysid), {"revision": revision(), "next": "reception"})
        afternoon.now += timedelta(minutes=CHECK_IN_UNDO_MINUTES, seconds=1)
        assert f'action="{undo}"' not in content(page(client, reception))
        response = client.post(undo, {"revision": revision(), "next": "reception"}, follow=True)
        assert "para desfazer a chegada terminou" in without_icons(response.content.decode())
        assert row_of(ready, appointment.sysid).appointment.status == "arrived"
    with subtests.test("a GET does nothing"):
        assert client.get(undo).status_code == 405
    with subtests.test("who cannot register the arrival does not undo it"):
        with ready.as_user(ready.a.admin) as admin:
            current = SchedulingService().schedule(actor=admin, schedule_id=ready.schedule.sysid)
            SchedulingService().set_schedule_access(
                actor=admin,
                schedule_id=ready.schedule.sysid,
                writer_group_ids=(ready.a.groups["reception"],),
                reader_group_ids=(ready.a.groups["finance"],),
                expected_revision=current.revision,
            )
        afternoon.now -= timedelta(minutes=CHECK_IN_UNDO_MINUTES)
        reader = client_for(ready.a.finance)
        assert "Desfazer chegada" not in content(page(reader, reception))
        assert reader.post(undo, {"revision": revision()}).status_code == 404
        outsider = client_for(ready.b.reception)
        assert (
            outsider.post(url(ready, "undo-check-in", appointment.sysid, organization=ready.org_b)).status_code == 404
        )
        assert row_of(ready, appointment.sysid).appointment.status == "arrived"


def fit_in_at(ready, schedule, starts_at, key):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            starts_at=starts_at,
            fit_in=True,
            idempotency_key=key,
        )


def test_the_professional_opens_the_desk_on_their_own_schedule(ready, afternoon, subtests):
    """#208: "Minha agenda" by default for the person of a schedule; "Ver todas" shows what they read."""
    other = second_schedule(ready)
    mine = fit_in(ready, afternoon.now + timedelta(hours=1), "mine")
    theirs = fit_in_at(ready, other, afternoon.now + timedelta(hours=1), "theirs")
    reception = url(ready, "reception")
    doctor = client_for(ready.a.doctor)
    with subtests.test("the professional: their schedule, with the choice"):
        html = content(page(doctor, reception))
        assert url(ready, "appointment", mine.sysid) in html and url(ready, "appointment", theirs.sysid) not in html
        assert '<nav class="segmented" aria-label="Agendas mostradas"' in html
        assert f'href="{reception}?agendas=mine" aria-current="true">Minha agenda</a>' in html
        assert f'href="{reception}?agendas=all">Ver todas</a>' in html
        # The counts and the refresh keep the choice.
        assert f'href="{reception}?agendas=mine&amp;show=waiting#board"' in html
        assert f'href="{reception}?agendas=mine" data-reception-refresh>' in html
    with subtests.test("Ver todas: every schedule the professional reads"):
        html = content(page(doctor, reception, agendas="all"))
        assert url(ready, "appointment", mine.sysid) in html and url(ready, "appointment", theirs.sysid) in html
        assert f'href="{reception}?agendas=all" aria-current="true">Ver todas</a>' in html
    with subtests.test("an unknown choice is the default one"):
        html = content(page(doctor, reception, agendas="others"))
        assert url(ready, "appointment", theirs.sysid) not in html
    with subtests.test("who has no schedule of their own sees every schedule, with no choice"):
        html = content(page(client_for(ready.a.reception), reception))
        assert url(ready, "appointment", mine.sysid) in html and url(ready, "appointment", theirs.sysid) in html
        assert "Agendas mostradas" not in html
        html = content(page(client_for(ready.a.reception), reception, agendas="mine"))
        assert url(ready, "appointment", theirs.sysid) in html


def test_the_desk_says_whether_the_professional_was_told_of_the_arrival(ready, afternoon):
    """#208: the arrival notifies the person of the professional; the row says so, or that nobody was told."""
    other = second_schedule(ready)
    told = fit_in(ready, afternoon.now + timedelta(minutes=20), "told")
    untold = fit_in_at(ready, other, afternoon.now + timedelta(minutes=20), "untold")
    step(ready, "check_in", told)
    step(ready, "check_in", untold)
    board = content(page(client_for(ready.a.reception), url(ready, "reception")))
    rows = {match: board[board.index(url(ready, "appointment", match.sysid)) :] for match in (told, untold)}
    told_row = rows[told][: rows[told].index("</tr>")]
    untold_row = rows[untold][: rows[untold].index("</tr>")]
    assert "Profissional avisado" in told_row and "Avise o profissional" not in told_row
    assert "Avise o profissional" in untold_row and "Profissional avisado" not in untold_row


# ------------------------------------------------------------------------ booking (#130)


def test_the_booking_patient_is_searched_on_the_patients_route_and_chosen_by_sysid(ready):
    """#147, #378: the term goes by POST to the patients app's route; the page only carries the sysid."""
    client = client_for(ready.a.reception)
    query = {"schedule": ready.schedule.sysid, "day": ready.monday.isoformat(), "slot": at(ready, 10).isoformat()}
    html = without_icons(page(client, url(ready, "book"), **query, q="Maria"))
    live = reverse("med_patients:live-patients", args=(ready.org_a.pk,))
    pick = re.search(r'<form method="post"[^>]*data-book-form[^>]*>(.*?)</form>', html, re.S).group(1)
    assert f'data-combobox-source="{live}"' in pick and 'name="patient"' in pick
    # What the page carried goes back with the choice; a ``q`` in the address is ignored.
    for name in ("schedule", "day"):
        assert f'name="{name}" value="{query[name]}"' in pick
    assert re.search(r'name="slot" value="[^"]+" checked', pick)
    assert "Maria" not in html and 'value="Maria"' not in html
    with ready.as_user(ready.a.reception) as actor:
        assert SchedulingService().appointments(actor=actor, patient_id=ready.patient.sysid).items == ()


def test_the_booking_without_a_patient_offers_to_register(ready):
    """#462: the newcomer is registered on the booking page; the complete form stays one link away."""
    client = client_for(ready.a.reception)
    query = {"schedule": ready.schedule.sysid, "day": ready.monday.isoformat(), "slot": at(ready, 10).isoformat()}
    assert "Paciente novo" in page(client, url(ready, "book"), **query)
    asked = {**query, "appointment_type": ready.kind.sysid, "step": "new"}
    html = without_icons(client.post(url(ready, "book"), asked).content.decode())
    assert 'name="new-full_name"' in html and 'name="new-phone"' in html
    link = re.search(r'href="([^"]*/apps/med_patients/new/\?next=[^"]+)"', html).group(1).replace("&amp;", "&")
    (back,) = parse_qs(urlsplit(link).query)["next"]
    assert back.startswith(url(ready, "book") + "?")
    carried = {name: values[0] for name, values in parse_qs(urlsplit(back).query).items()}
    assert carried["schedule"] == str(ready.schedule.sysid) and carried["day"] == ready.monday.isoformat()
    assert datetime.fromisoformat(carried["slot"]) == at(ready, 10)
    # The patients app sends the person back with the patient created: the booking opens on it.
    back_page = page(client, back + f"&patient={ready.patient.sysid}")
    assert re.search(r'name="slot" value="[^"]+" checked', back_page)
    assert f'<option value="{ready.schedule.sysid}" selected>' in back_page


def test_the_booking_shows_the_next_days_and_says_the_day_and_the_time_on_the_button(ready):
    client = client_for(ready.a.reception)
    query = {
        "patient": ready.patient.sysid,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
    }
    html = page(client, url(ready, "book"), **query)
    # The grid is on Mondays: the days without anything free are left out, not walked one by one (#462).
    days = re.findall(r'<h3 id="offer-([\d-]+)">', html)
    assert days[:2] == [ready.monday.isoformat(), (ready.monday + timedelta(days=7)).isoformat()]
    assert re.search(r"data-slot-submit[^>]*><span data-slot-text>Marcar consulta</span></button>", html)
    said = f"Marcar para {ready.monday:%d/%m} às 10:00"
    assert f'data-submit-label="{said}"' in html
    picked = page(client, url(ready, "book"), **query, slot=at(ready, 10).isoformat())
    assert re.search(rf"data-slot-submit[^>]*><span data-slot-text>{said}</span></button>", picked)
    # The time of a fit-in folds with the box (optional script); the server still checks it.
    assert "data-fit-in-toggle" in html and re.search(
        r'<div class="field-span-4" data-fit-in-only>.*?name="fit_in_time"', html, re.S
    )


def test_the_waitlist_says_when_someone_leaves_it(ready):
    with ready.as_user(ready.a.reception) as actor:
        entry = SchedulingService().add_to_waitlist(
            actor=actor,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            preferred_period="any",
            earliest_date=ready.monday,
            idempotency_key="leave",
        )
    client = client_for(ready.a.reception)
    response = client.post(url(ready, "waitlist-cancel", entry.sysid), {"revision": entry.revision}, follow=True)
    assert "Paciente tirado da lista de espera." in without_icons(response.content.decode())


# ------------------------------------------------------------------------ the appointment page (#131)


def attend_and_collect(*_args, **_kwargs):
    return (
        AppointmentActionInfo("med_records.attend", "Atender", "med_records:attend", 10),
        AppointmentActionInfo("med_finance.collect", "Receber", "med_finance:collect", 20),
    )


def test_the_appointment_page_has_one_main_action_and_the_rest_under_more_actions(ready, monkeypatch, subtests):
    from .booking import book

    appointment = book(ready, 9)
    client = client_for(ready.a.reception)
    address = url(ready, "appointment", appointment.sysid)
    with subtests.test("who, with whom and what"):
        html = content(page(client, address))
        assert "Dra. Ana" in html and "Agenda da Dra. Ana" in html and ">Consulta<" in html
        patient = reverse("med_patients:detail", args=(ready.org_a.pk, ready.patient.sysid))
        assert f'<a href="{patient}">Maria Paciente Secreta</a>' in html
    with subtests.test("scheduled for another day: confirming is the main action, the last one; the rest is folded"):
        assert html.count("btn-primary") == 1 and "Registrar chegada" not in html
        assert re.search(r'class="btn btn-primary">Confirmar<', html)
        menu = re.search(r'<div class="more-menu-panel">(.*?)</div>', html, re.S).group(1)
        assert "Mudar para teleconsulta" in menu and "Cancelar consulta" in menu and "Marcar falta" not in menu
        assert html.index("Mais ações") < html.index(">Remarcar<") < html.index(">Confirmar<")
    step(ready, "check_in", appointment)
    with subtests.test("arrived, without the records app: starting the care is the main action"):
        monkeypatch.setattr(SchedulingService, "appointment_actions", lambda *a, **k: ())
        html = content(page(client, address))
        assert html.count("btn-primary") == 1 and re.search(r'class="btn btn-primary">Iniciar atendimento<', html)
    with subtests.test("arrived, with Atender: no Iniciar atendimento, and the actions are sent by POST"):
        monkeypatch.setattr(SchedulingService, "appointment_actions", attend_and_collect)
        html = content(page(client, address))
        assert "Iniciar atendimento" not in html and html.count("btn-primary") == 1
        attend = reverse("med_records:attend", args=(ready.org_a.pk, appointment.sysid))
        collect = reverse("med_finance:collect", args=(ready.org_a.pk, appointment.sysid))
        assert re.search(
            rf'<form method="post" action="{attend}"><input type="hidden" name="csrfmiddlewaretoken"[^>]*><button type="submit" class="btn btn-primary">Atender</button></form>',
            html,
        )
        assert re.search(rf'<form method="post" action="{collect}">.*?class="btn btn-secondary">Receber<', html)
        assert f'href="{attend}"' not in html and f'href="{collect}"' not in html
    with subtests.test("the arrival can be undone for a few minutes"):
        assert f'action="{url(ready, "undo-check-in", appointment.sysid)}"' in html


def test_an_unknown_appointment_is_not_found(ready):
    assert client_for(ready.a.reception).get(url(ready, "appointment", uuid4())).status_code == 404
