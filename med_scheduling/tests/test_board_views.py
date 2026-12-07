"""The day as a board of hours (#135) and the page of a schedule in sub-tabs (#138), through the pages."""

import re
from datetime import UTC, date, datetime, time, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import Client
from django.urls import reverse

from ..service_api import AvailabilityRuleInput, SchedulingService
from .booking import SP, at, book, prepare, second_schedule

INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)", re.IGNORECASE)
UNSAFE = re.compile(r"\sstyle=|\son[a-z]+=", re.IGNORECASE)
CSS = Path(__file__).resolve().parents[1] / "static" / "med_scheduling" / "med_scheduling.css"
ITEM = re.compile(r'<li class="board-(?P<kind>[a-z]+) br-(?P<row>\d+) bs-(?P<span>\d+)(?P<rest>[^"]*)">')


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


def safe(response):
    assert response.status_code == 200, response.status_code
    html = without_icons(response.content.decode())
    assert not INLINE_SCRIPT.search(html) and not UNSAFE.search(html)
    return html


def day_page(ready, client=None, day=None):
    client = client or client_for(ready.a.reception)
    return safe(client.get(url(ready, "day"), {"date": (day or ready.monday).isoformat()}))


def items(html):
    """The items of the board in the order of the page: kind, first row, rows, the other classes and the markup."""
    found = []
    matches = list(ITEM.finditer(html))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else html.index("</ol>", match.end())
        found.append(
            (match["kind"], int(match["row"]), int(match["span"]), match["rest"].split(), html[match.end() : end])
        )
    return found


def free_links(html):
    return [unescape(href) for href in re.findall(r'<a class="board-free-link" href="([^"]+)"', html)]


def let_finance_read(ready):
    """Finance reads the schedule and does not write it."""
    with ready.as_user(ready.a.admin) as admin:
        service = SchedulingService()
        service.set_schedule_access(
            actor=admin,
            schedule_id=ready.schedule.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            reader_group_ids=(ready.a.groups["finance"],),
            writer_user_ids=(),
            expected_revision=service.schedule(actor=admin, schedule_id=ready.schedule.sysid).revision,
        )
    return client_for(ready.a.finance)


def set_grid(ready, *rules):
    with ready.as_user(ready.a.reception) as actor:
        service = SchedulingService()
        revision = service.schedule(actor=actor, schedule_id=ready.schedule.sysid).revision
        service.set_availability(actor=actor, schedule_id=ready.schedule.sysid, rules=rules, expected_revision=revision)


def block_monday(ready, start=0, end=24):
    first = datetime.combine(ready.monday, time(), tzinfo=SP)
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().add_block(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            starts_at=first + timedelta(hours=start),
            ends_at=first + timedelta(hours=end),
            reason="vacation",
            idempotency_key=f"block-{start}-{end}",
        )


# ------------------------------------------------------------------------------------- #135 the board


def test_each_appointment_takes_the_rows_of_its_time_and_length(ready):
    appointment = book(ready, 9)
    longer = book(ready, 10, duration_minutes=60, key="long")
    html = day_page(ready)
    # The axis: 08:00 to 12:00 by 15 minutes (16 rows), one label per hour, under the row of the heads.
    assert 'class="day-board board-step-15"' in html and 'class="board-axis bs-17"' in html
    assert re.findall(r'<span class="board-hour br-(\d+) bs-4">(\d\d:00)</span>', html) == [
        ("2", "08:00"),
        ("6", "09:00"),
        ("10", "10:00"),
        ("14", "11:00"),
    ]
    board = items(html)
    placed = {
        re.search(r'href="[^"]*/appointments/([0-9a-f-]+)/"', markup).group(1): (row, span)
        for kind, row, span, _rest, markup in board
        if kind == "appointment"
    }
    assert placed == {str(appointment.sysid): (5, 2), str(longer.sysid): (9, 4)}
    # The period is the band behind them, from its start to its end.
    assert [(row, span) for kind, row, span, _rest, _markup in board if kind == "band"] == [(1, 16)]
    # The free times fill the gaps: 08:00, 08:30, 09:30 and 11:00, 11:30, each 30 minutes long.
    assert [(row, span) for kind, row, span, _rest, _markup in board if kind == "free"] == [
        (1, 2),
        (3, 2),
        (7, 2),
        (13, 2),
        (15, 2),
    ]
    # Nothing crosses: one lane.
    assert "lanes-" not in html and " bl-" not in html


def test_a_free_time_opens_the_booking_with_the_schedule_the_day_and_the_time(ready):
    client = client_for(ready.a.reception)
    html = day_page(ready, client)
    first = free_links(html)[0]
    address = urlsplit(first)
    assert address.path == url(ready, "book")
    query = {name: values[0] for name, values in parse_qs(address.query).items()}
    assert query == {
        "schedule": str(ready.schedule.sysid),
        "day": ready.monday.isoformat(),
        "slot": at(ready, 8).astimezone(UTC).isoformat(),
    }
    # Nothing personal in the address: the schedule, the day and the time only.
    assert "Maria" not in first
    # The patient is chosen on the booking page, which keeps what the link brought.
    booking = safe(client.get(f"{first}&patient={ready.patient.sysid}"))
    picked = re.search(r'<input type="radio" name="slot" value="([^"]+)"[^>]*checked', booking)
    assert picked and datetime.fromisoformat(picked.group(1)) == at(ready, 8)
    assert "Marcar consulta às 08:00" in booking
    assert re.search(rf'<option value="{ready.schedule.sysid}" selected>', booking)


def test_a_fit_in_and_a_walk_in_period_show_on_the_board(ready):
    set_grid(
        ready,
        AvailabilityRuleInput(0, 8 * 60, 12 * 60, date(2026, 1, 1)),
        AvailabilityRuleInput(0, 14 * 60, 16 * 60, date(2026, 1, 1), mode="walk_in", capacity=5),
    )
    book(ready, 9)
    book(ready, 9, 15, key="fit", fit_in=True)
    html = day_page(ready)
    # The axis runs from 08:00 to 16:00, the walk-in period included.
    assert 'class="board-axis bs-33"' in html
    board = items(html)
    appointments = [(row, span, rest) for kind, row, span, rest, _markup in board if kind == "appointment"]
    # The fit-in (09:15–09:45) covers the time 09:30 too, so its card reaches 10:00 (#209).
    assert appointments == [(5, 2, ["bl-1"]), (6, 3, ["bl-2"])]
    assert re.search(r'Ocupa também <span class="board-taken"><time[^>]*>09:30</time></span>', html)
    assert 'class="board-items lanes-2"' in html and "Encaixe" in html
    (session,) = [(row, span, markup) for kind, row, span, _rest, markup in board if kind == "session"]
    assert session[:2] == (25, 8) and "Ordem de chegada · 14:00–16:00" in session[2] and "0 de 5 vagas" in session[2]
    (offer,) = re.findall(r'href="([^"]+)">Marcar neste período', session[2])
    assert parse_qs(urlsplit(unescape(offer)).query)["slot"] == [f"walk_in:{at(ready, 14).astimezone(UTC).isoformat()}"]


def test_a_blocked_day_offers_no_free_time(ready):
    set_grid(
        ready,
        AvailabilityRuleInput(0, 8 * 60, 12 * 60, date(2026, 1, 1)),
        AvailabilityRuleInput(0, 14 * 60, 16 * 60, date(2026, 1, 1), mode="walk_in"),
    )
    assert free_links(day_page(ready))
    block_monday(ready)
    html = day_page(ready)
    assert free_links(html) == [] and "Marcar neste período" not in html
    board = items(html)
    # The block shows over the periods it takes, clipped to the axis; the band says the period is blocked.
    blocks = [(row, span, markup) for kind, row, span, _rest, markup in board if kind == "block"]
    assert [item[:2] for item in blocks] == [(1, 32)] and "Bloqueio · Férias" in blocks[0][2]
    assert "Hora marcada · bloqueado" in html
    week = safe(client_for(ready.a.reception).get(url(ready, "week", ready.schedule.sysid), {"start": ready.monday}))
    monday = week[week.index(f'datetime="{ready.monday.isoformat()}"') :]
    assert url(ready, "book") not in monday[: monday.index("</tr>")]


def test_a_period_that_ended_offers_no_free_time(ready, monkeypatch):
    late = datetime.combine(ready.monday, time(13), tzinfo=SP)
    monkeypatch.setattr("django.utils.timezone.now", lambda: late)
    html = day_page(ready)
    assert free_links(html) == [] and "Hora marcada · encerrado" in html
    (band,) = [rest for kind, _row, _span, rest, _markup in items(html) if kind == "band"]
    assert "board-ended" in band


def test_a_day_without_periods_and_who_only_reads(ready):
    tuesday = ready.monday + timedelta(days=1)
    html = day_page(ready, day=tuesday)
    assert "Sem atendimento neste dia." in html and "board-axis" not in html and "<ol" not in html
    # Who reads the schedule and does not write it sees the free times, without a link or the tools of the day.
    reader = let_finance_read(ready)
    html = day_page(ready, reader)
    assert free_links(html) == [] and html.count('class="board-free-text"') == 8
    assert "Bloquear este dia" not in html and "Alterar este dia" not in html


def test_the_professional_opens_the_day_on_their_own_schedule(ready, subtests):
    """#208: "Minha agenda" by default for the person of a schedule; "Ver todas" and the days keep the choice."""
    doctor = client_for(ready.a.doctor)
    day = url(ready, "day")
    monday = ready.monday.isoformat()
    with subtests.test("a professional who reads only their own schedule has no choice to make"):
        html = day_page(ready, doctor)
        assert f'id="schedule-{ready.schedule.sysid}"' in html and 'class="segmented"' not in html
    other = second_schedule(ready)
    with subtests.test("the professional sees their column only, with the choice"):
        html = day_page(ready, doctor)
        assert f'id="schedule-{ready.schedule.sysid}"' in html and f'id="schedule-{other.sysid}"' not in html
        assert f'href="{day}?date={monday}&amp;agendas=mine" aria-current="true">Minha agenda</a>' in html
        assert f'href="{day}?date={monday}&amp;agendas=all">Ver todas</a>' in html
        following = (ready.monday + timedelta(days=1)).isoformat()
        assert f'href="?date={following}&amp;agendas=mine"' in html
    with subtests.test("Ver todas: every schedule the professional reads"):
        html = safe(doctor.get(day, {"date": monday, "agendas": "all"}))
        assert f'id="schedule-{ready.schedule.sysid}"' in html and f'id="schedule-{other.sysid}"' in html
        assert 'aria-current="true">Ver todas</a>' in html
    with subtests.test("who has no schedule of their own: every schedule, no choice"):
        html = day_page(ready)
        assert f'id="schedule-{ready.schedule.sysid}"' in html and f'id="schedule-{other.sysid}"' in html
        assert 'class="segmented"' not in html
    with subtests.test("Ver todas never widens the access: the other organization sees nothing of A"):
        outsider = client_for(ready.b.doctor)
        response = outsider.get(url(ready, "day", organization=ready.org_b), {"agendas": "all"})
        assert str(ready.schedule.sysid) not in response.content.decode()


def test_the_board_at_both_widths(ready):
    book(ready, 9)
    html = day_page(ready)
    css = CSS.read_text(encoding="utf-8")
    # On a phone (the default rules) the board is a list per schedule; the grid is from 640 px only.
    assert re.search(r"\.day-board \{ display: flex; flex-direction: column;", css)
    assert re.search(r"\.board-axis \{ display: none; \}", css)
    wide = css[css.index("@media (min-width: 40rem) {\n  .board-scroll") :]
    day_board_rule = re.search(r"\.day-board \{([^}]*)\}", wide)
    assert day_board_rule and "display: grid;" in day_board_rule.group(1) and "grid-template-rows: subgrid" in wide
    # On an empty day without .board-axis, the first schedule column must not fall into a fixed 3rem axis track.
    assert "grid-template-columns: 3rem" not in day_board_rule.group(1)
    assert re.search(r"\.day-board:has\(> \.board-axis\) \{ grid-template-columns: 3rem; \}", wide)
    # So a phone reads each schedule in time order: the items of a column come in the order of their rows.
    rows = [row for _kind, row, _span, _rest, _markup in items(html)]
    assert rows == sorted(rows)
    # Every placement the page uses has its rule in the stylesheet, and none is written in style=.
    for name in set(re.findall(r"\b(b[rsl]-\d+)\b", html)):
        assert f".{name} {{" in css, name
    # The wide board scrolls inside its own box, never the page.
    assert re.search(r"\.board-scroll \{ overflow-x: auto;", wide)
    assert 'class="board-scroll"' in html


def test_the_free_times_of_the_week_lead_to_the_booking(ready):
    html = safe(client_for(ready.a.reception).get(url(ready, "week", ready.schedule.sysid), {"start": ready.monday}))
    links = [unescape(href) for href in re.findall(r'<a class="slot-option" href="([^"]+)">', html)]
    assert len(links) == 8
    query = parse_qs(urlsplit(links[0]).query)
    assert query["schedule"] == [str(ready.schedule.sysid)] and query["day"] == [ready.monday.isoformat()]
    week = safe(let_finance_read(ready).get(url(ready, "week", ready.schedule.sysid), {"start": ready.monday}))
    assert 'class="slot-option"' not in week and ">08:00</time>" in week


def test_the_board_leads_to_blocking_the_day(ready):
    html = day_page(ready)
    (address,) = re.findall(r'<a href="([^"]+)">Bloquear este dia', html)
    address = unescape(address)
    block = url(ready, "schedule-block", ready.schedule.sysid)
    assert address == f"{block}?date={ready.monday.isoformat()}"
    page = safe(client_for(ready.a.reception).get(address))
    assert re.search(rf'name="block-day"[^>]*value="{ready.monday.isoformat()}"', page)


# ------------------------------------------------------------- #138, #238 the sub-tabs of the configuration


TABS = (
    ("settings-schedule", "Grade"),
    ("settings-schedule-types", "Tipos"),
    ("settings-schedule-online", "Marcação online"),
)


def test_each_sub_tab_has_its_address_and_says_it_is_the_current_one(ready, subtests):
    client = client_for(ready.a.reception)
    contents = {
        "settings-schedule": "Grade semanal",
        "settings-schedule-types": "Tipos atendidos nesta agenda",
        "settings-schedule-online": "Publicar esta agenda para agendamento online",
    }
    for name, label in TABS:
        with subtests.test(tab=name):
            html = safe(client.get(url(ready, name, ready.schedule.sysid)))
            nav = re.search(r'<nav class="link-tabs schedule-tabs"[^>]*>(.*?)</nav>', html, re.S).group(1)
            current = re.findall(r'<a href="([^"]+)" aria-current="page">([^<]+)</a>', nav)
            assert current == [(url(ready, name, ready.schedule.sysid), label)]
            # The reception does not manage access: no "Acesso".
            assert len(re.findall(r"<a href=", nav)) == 3
            assert contents[name] in html
            # Each sub-tab shows only its own part.
            assert sum(text in html for text in contents.values()) == 1
            assert f"<title>Agenda da Dra. Ana · {label} · Agendas" in html
            # In Configurações › Agendas, with the way back to the schedule in the routine.
            assert url(ready, "schedule", ready.schedule.sysid) in html and "Abrir a agenda" in html


def test_the_address_of_the_schedule_is_its_routine(ready):
    """#238: the schedule's own address shows its blocks and changed days; the configuration is apart."""
    client = client_for(ready.a.reception)
    page = url(ready, "schedule", ready.schedule.sysid)
    assert page.endswith(f"/schedules/{ready.schedule.sysid}/")
    html = safe(client.get(page))
    assert "Bloqueios" in html and "Dias alterados" in html and "Grade semanal" not in html
    assert '<form method="post"' not in html and 'name="periods-weekdays"' not in html
    configure = url(ready, "settings-schedule", ready.schedule.sysid)
    assert f'href="{configure}"' in html and "Configurar esta agenda" in html
    # The page takes no form.
    fields = {"block-day": ready.monday.isoformat(), "block-reason": "other"}
    assert client.post(page, fields).status_code == 405


def test_a_day_is_blocked_in_two_clicks_from_the_schedule(ready):
    client = client_for(ready.a.reception)
    schedule = url(ready, "schedule", ready.schedule.sysid)
    block = url(ready, "schedule-block", ready.schedule.sysid)
    # One: "Bloquear um dia", in the header of the schedule, opens the form with today filled.
    html = safe(client.get(schedule))
    assert re.search(rf'<a class="btn btn-secondary" href="{block}">\s*Bloquear um dia</a>', without_icons(html))
    html = safe(client.get(block))
    assert 'id="block-heading"' in html and html.count('<form method="post"') == 1
    assert f'href="{schedule}"' in html and "Cancelar" in html
    today = re.search(r'name="block-day"[^>]*value="([0-9-]+)"', html).group(1)
    assert not re.search(r'name="block-(start|end)"[^>]*required', html)
    # Two: "Bloquear", with the hours blank, blocks the whole day, and the schedule shows it.
    response = client.post(block, {"block-day": today, "block-reason": "vacation", "idempotency_key": "two-clicks"})
    assert response.status_code == 302 and response["Location"] == schedule
    first = datetime.combine(date.fromisoformat(today), time(), tzinfo=SP)
    with ready.as_user(ready.a.reception) as actor:
        (block,) = SchedulingService().blocks(
            actor=actor, schedule_id=ready.schedule.sysid, start=first, end=first + timedelta(days=1)
        )
    assert (block.starts_at, block.ends_at, block.reason) == (first, first + timedelta(days=1), "vacation")
    assert "Bloqueio incluído" in safe(client.get(schedule))


def test_a_block_with_one_hour_is_refused_on_its_page(ready):
    client = client_for(ready.a.reception)
    block = url(ready, "schedule-block", ready.schedule.sysid)
    fields = {"block-day": ready.monday.isoformat(), "block-reason": "other", "block-start": "08:00"}
    response = client.post(block, fields)
    html = without_icons(response.content.decode())
    assert response.status_code == 400 and "deixe os dois em branco" in html
    assert re.search(r'name="block-start"[^>]*value="08:00"', html) and "<h1>Bloquear um dia</h1>" in html


def test_who_does_not_read_the_schedule_gets_404_on_every_sub_tab(ready, subtests):
    stranger = client_for(ready.a.finance)  # Finance does not read this schedule.
    outsider = client_for(ready.b.reception)
    for name in (
        "schedule",
        "schedule-block",
        "settings-schedule",
        "settings-schedule-periods",
        "settings-schedule-slot",
        "settings-schedule-types",
        "settings-schedule-online",
    ):
        with subtests.test(tab=name):
            assert stranger.get(url(ready, name, ready.schedule.sysid)).status_code == 404
            foreign = url(ready, name, ready.schedule.sysid, organization=ready.org_b)
            assert outsider.get(foreign).status_code == 404


def test_who_only_reads_sees_the_sub_tabs_without_forms(ready, subtests):
    reader = let_finance_read(ready)
    for name in ("schedule", "settings-schedule", "settings-schedule-types", "settings-schedule-online"):
        with subtests.test(tab=name):
            html = safe(reader.get(url(ready, name, ready.schedule.sysid)))
            assert 'name="revision"' not in html and "Bloquear um dia" not in html
            assert "Configurar esta agenda" not in html and "Alterar o dia" not in html
    for name in ("schedule-block", "settings-schedule-periods", "settings-schedule-slot"):
        with subtests.test(page=name):
            assert reader.get(url(ready, name, ready.schedule.sysid)).status_code == 404
    block = url(ready, "schedule-block", ready.schedule.sysid)
    fields = {"block-day": ready.monday.isoformat(), "block-reason": "other"}
    assert reader.post(block, fields).status_code == 404


# ------------------------------------------------------------------------- #138 the settings


def practice_fields(ready, **values):
    with ready.as_user(ready.a.reception) as actor:
        practice = SchedulingService().practice(actor=actor)
    fields = {"name": practice.name, "timezone": "America/Sao_Paulo", "state": "", **values}
    return {
        "revision": practice.revision,
        "idempotency_key": "practice",
        **{f"practice-{name}": value for name, value in fields.items()},
    }


def test_the_settings_buttons_say_what_they_save(ready, subtests):
    """#238: one form per page, each with the primary button that says what it saves."""
    client = client_for(ready.a.reception)
    pages = {
        "settings-practice": "Salvar os dados do consultório",
        "settings-professional-new": "Cadastrar profissional",
        "settings-room-new": "Cadastrar sala",
        "settings-type-new": "Cadastrar tipo de atendimento",
    }
    for name, label in pages.items():
        with subtests.test(page=name):
            html = without_icons(safe(client.get(url(ready, name))))
            buttons = re.findall(r'<button type="submit" class="btn (btn-[a-z]+)">\s*([^<]+)</button>', html)
            assert buttons == [("btn-primary", label)] and html.count('<form method="post"') == 1
    html = safe(client.get(url(ready, "settings-practice")))
    assert re.search(r'<select name="practice-timezone"[^>]*>', html)
    assert re.search(r'<option value="America/Sao_Paulo" selected>', html)
    assert (
        re.search(r'<select name="practice-state"[^>]*>', html) and '<option value="SP">São Paulo (SP)</option>' in html
    )
    html = safe(client.get(url(ready, "settings-professional-new")))
    assert re.search(r'<select name="professional-council_state"[^>]*>', html)


def test_the_time_zone_and_the_uf_are_chosen_from_the_lists(ready, subtests):
    client = client_for(ready.a.reception)
    page = url(ready, "settings-practice")
    with subtests.test("a time zone out of the list is refused and nothing changes"):
        response = client.post(page, practice_fields(ready, timezone="Europe/Lisbon"))
        assert response.status_code == 400 and 'href="#id_practice-timezone"' in without_icons(
            response.content.decode()
        )
        response = client.post(page, practice_fields(ready, state="XX"))
        assert response.status_code == 400 and 'href="#id_practice-state"' in without_icons(response.content.decode())
        with ready.as_user(ready.a.reception) as actor:
            practice = SchedulingService().practice(actor=actor)
        assert (practice.timezone, practice.state) == ("America/Sao_Paulo", "")
    with subtests.test("one of the lists is saved"):
        response = client.post(page, practice_fields(ready, timezone="America/Recife", state="PE"))
        assert (response.status_code, response["Location"]) == (302, page)
        assert "Dados do consultório salvos" in safe(client.get(page))
        with ready.as_user(ready.a.reception) as actor:
            practice = SchedulingService().practice(actor=actor)
        assert (practice.timezone, practice.state) == ("America/Recife", "PE")


# ---------------------------------------------------------------------- #209 the duration of the times


def test_an_appointment_longer_than_the_time_holds_every_time_it_covers(ready):
    """A 45-minute appointment at 10:00 on a grid of 30 minutes: 10:00 and 10:30 taken, 11:00 free."""
    appointment = book(ready, 10, duration_minutes=45, key="long")
    html = day_page(ready)
    board = items(html)
    (card,) = [entry for entry in board if entry[0] == "appointment"]
    # The axis is by 15 minutes from 08:00: the card starts at 10:00 (row 9) and reaches 11:00 (4 rows).
    assert (card[1], card[2]) == (9, 4) and str(appointment.sysid) in card[4]
    assert re.search(r'Ocupa também <span class="board-taken"><time[^>]*>10:30</time></span>', card[4])
    free = [unescape(markup) for kind, _row, _span, _rest, markup in board if kind == "free"]
    assert any("11:00" in markup for markup in free)
    assert not any("10:30" in markup for markup in free)


def slot_fields(ready, minutes, revision=None):
    if revision is None:
        with ready.as_user(ready.a.reception) as actor:
            revision = SchedulingService().schedule(actor=actor, schedule_id=ready.schedule.sysid).revision
    return {"revision": revision, "slot-slot_minutes": minutes}


def offered_times(ready):
    with ready.as_user(ready.a.reception) as actor:
        slots = SchedulingService().available_slots(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            appointment_type_id=ready.kind.sysid,
            start_date=ready.monday,
            end_date=ready.monday,
            duration_minutes=15,
        )
    return [slot.starts_at.astimezone(SP).strftime("%H:%M") for slot in slots]


def test_the_duration_of_the_times_changes_on_its_page(ready, subtests):
    client = client_for(ready.a.reception)
    grid = url(ready, "settings-schedule", ready.schedule.sysid)
    page = url(ready, "settings-schedule-slot", ready.schedule.sysid)
    booked = book(ready, 9)
    with subtests.test("the grid leads to the page of the field, with what it changes"):
        assert page in safe(client.get(grid)) and 'name="slot-slot_minutes"' not in safe(client.get(grid))
        html = safe(client.get(page))
        field = re.search(r'<input[^>]*name="slot-slot_minutes"[^>]*>', html).group(0)
        assert 'value="30"' in field and 'min="5"' in field and 'max="60"' in field
        assert "o tipo de atendimento define quanto a consulta ocupa" in html and f'href="{grid}"' in html
    with subtests.test("15 minutes offers times 15 minutes apart"):
        response = client.post(page, slot_fields(ready, 15))
        assert response.status_code == 302 and response["Location"] == grid
        assert offered_times(ready)[:4] == ["08:00", "08:15", "08:30", "08:45"]
        assert "Horários de 15 minutos." in safe(client.get(grid))
    with subtests.test("the appointments booked before keep their time"):
        with ready.as_user(ready.a.reception) as actor:
            again = SchedulingService().appointment(actor=actor, appointment_id=booked.sysid).appointment
        assert (again.starts_at, again.ends_at) == (booked.starts_at, booked.ends_at)
        assert "09:00" not in offered_times(ready) and "09:15" not in offered_times(ready)
    for minutes in (4, 61):
        with subtests.test("out of 5 to 60 is refused on the field", minutes=minutes):
            response = client.post(page, slot_fields(ready, minutes))
            assert response.status_code == 400 and 'href="#id_slot-slot_minutes"' in response.content.decode()
            with ready.as_user(ready.a.reception) as actor:
                assert SchedulingService().schedule(actor=actor, schedule_id=ready.schedule.sysid).slot_minutes == 15
    with subtests.test("a stale revision is refused and saves nothing"):
        response = client.post(page, slot_fields(ready, 20, revision=1), follow=True)
        assert "A agenda mudou desde que a página abriu" in response.content.decode()
        assert response.redirect_chain[-1][0] == grid
        with ready.as_user(ready.a.reception) as actor:
            assert SchedulingService().schedule(actor=actor, schedule_id=ready.schedule.sysid).slot_minutes == 15


def test_who_does_not_manage_the_schedule_neither_sees_nor_changes_the_duration(ready, subtests):
    grid = url(ready, "settings-schedule", ready.schedule.sysid)
    page = url(ready, "settings-schedule-slot", ready.schedule.sysid)
    reader = let_finance_read(ready)
    with subtests.test("who only reads"):
        html = safe(reader.get(grid))
        assert 'name="slot-slot_minutes"' not in html and page not in html
        assert reader.get(page).status_code == 404
        assert reader.post(page, slot_fields(ready, 15)).status_code == 404
    with subtests.test("organization B"):
        other = client_for(ready.b.admin)
        address = url(ready, "settings-schedule-slot", ready.schedule.sysid, organization=ready.org_b)
        assert other.get(address).status_code == 404
        assert other.post(address, slot_fields(ready, 15)).status_code == 404
    with ready.as_user(ready.a.reception) as actor:
        assert SchedulingService().schedule(actor=actor, schedule_id=ready.schedule.sysid).slot_minutes == 30


def test_on_a_phone_the_day_jumps_to_each_schedule(ready):
    """#221: the schedules of the day come one under the other on a phone; a list above opens each one."""
    assert "board-jump" not in day_page(ready)  # One schedule: nothing to jump to.
    second_schedule(ready)
    html = day_page(ready)
    jump = html.split('<nav class="board-jump', 1)[1].split("</nav>", 1)[0]
    targets = re.findall(r'href="#(schedule-[0-9a-f-]+)"', jump)
    assert len(targets) == 2 and all(f'id="{target}"' in html for target in targets)
    # From 640 px the schedules stand side by side and the list leaves; no script either way.
    css = CSS.read_text(encoding="utf-8")
    assert ".board-jump { display: none; }" in css.split("@media (min-width: 40rem) {")[-1]
