"""The desk of the day (#319, #462): who waits, who left without paying and who still comes, in one list.

The reception of today says in each row how many people are ahead and gives the next step; the one of another
day is for confirming: the phone, the state of the reminder and "Confirmar". What the other apps know of a row
(what is owed, the reminder) and what they do with it come in one batch for the whole list, never per row.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone as dj_timezone
from django.utils.http import urlencode
from django.utils.translation import gettext, ngettext
from django.views.decorators.http import require_http_methods

from applications.med_patients.service_api import PatientService
from skeleton.service_api import Forbidden, NotFound, match_text, parse_query

from .service_api import CHECK_IN_UNDO_MINUTES
from .templatetags.med_scheduling_labels import phone_text
from .views import (
    WALK_IN,
    _agenda_scope,
    _context,
    _drawn_actions,
    _kind_names,
    _patient_names,
    _phones,
    _practice_or_none,
    _professionals_of,
    _reception_url,
    _room_names,
    _service,
    _session_cards,
    _too_early_for_no_show,
    _uuid_or_none,
    _with_patients,
    day_heading,
    practice_page,
)

UPCOMING = ("scheduled", "confirmed")
# The filters of the desk, in the address: today's and the ones of another day.
RECEPTION_FILTERS = ("waiting", "late", "in_progress", "to_pay", "upcoming")
COMING_FILTERS = ("unconfirmed", "undelivered", "confirmed", "all")
# How far ahead the desk confirms, from the day after today.
COMING_DAYS = 60


def _waited(minutes: int) -> str:
    if minutes < 1:
        return gettext("há menos de 1 min")
    if minutes < 60:
        return gettext("há %(minutes)d min") % {"minutes": minutes}
    return gettext("há %(hours)d h %(minutes)02d min") % {"hours": minutes // 60, "minutes": minutes % 60}


def desk_state(row: Any, now: datetime, *, writable: bool) -> dict[str, Any]:
    """What the reception board says and offers for an appointment with a time, at ``now``.

    ``late``: still expected after its start. ``waited``: how long an arrived patient waits.
    ``undo``: the arrival can still be taken back (``CHECK_IN_UNDO_MINUTES``). ``no_show`` is
    offered only after the start, as the service and the appointment page want.
    """
    arrived = row.status == "arrived" and row.arrived_at is not None
    # The arrival is of the day of the appointment, on the clock of the page (#205).
    on_the_day = dj_timezone.localtime(row.starts_at).date() == dj_timezone.localtime(now).date()
    return {
        "late": row.status in UPCOMING and row.mode != WALK_IN and row.starts_at < now,
        "waited": _waited(int((now - row.arrived_at).total_seconds() // 60)) if arrived else "",
        "undo": writable and arrived and now <= row.arrived_at + timedelta(minutes=CHECK_IN_UNDO_MINUTES),
        "confirm": writable and row.status == "scheduled",
        "check_in": writable and row.status in UPCOMING and on_the_day,
        "no_show": writable and row.status in UPCOMING and not _too_early_for_no_show(row),
    }


# The board draws the actions of other apps (#177) only from the arrival on: before it, the row's
# own steps (confirm, arrival, no-show) are what the desk does.
DESK_ACTION_STATUSES = ("arrived", "in_progress", "completed")
# What still needs the desk (#319); a completed one stays only while something is owed (#462).
DESK_STATUSES = ("scheduled", "confirmed", "arrived", "in_progress")
RECEPTION_ORDERS = ("wait", "time")
# A patient waiting longer than this is flagged on the board and counted apart (#319).
WAIT_ALERT_MINUTES = 15
STATE_TIMELINE = {
    "completed": "done",
    "arrived": "waiting",
    "in_progress": "running",
    "scheduled": "reserved",
    "confirmed": "reserved",
}


def _batches(ids: Any, size: int = 200) -> Any:
    wanted = tuple(dict.fromkeys(ids))
    return (wanted[first : first + size] for first in range(0, len(wanted), size))


def desk_actions(request: HttpRequest, organization_id: UUID, rows: Any) -> dict[UUID, list[dict[str, Any]]]:
    """The actions of other apps on the rows of the desk ("Atender", "Receber"), asked once for all of them."""
    found: dict[UUID, list[dict[str, Any]]] = {}
    for ids in _batches(row.sysid for row in rows if row.status in DESK_ACTION_STATUSES):
        for item in _service().actions_by_appointment(actor=request.user, appointment_ids=ids):
            found[item.appointment_id] = _drawn_actions(request, organization_id, item.appointment_id, item.actions)
    return found


def row_marks(request: HttpRequest, rows: str, ids: Any) -> dict[UUID, list[Any]]:
    """What the other apps say of the rows (``register_row_marks``), by row."""
    found: dict[UUID, list[Any]] = {}
    for part in _batches(ids):
        for mark in _service().row_marks(actor=request.user, rows=rows, ids=part):
            found.setdefault(mark.row_id, []).append(mark)
    return found


def _mark(marks: list[Any], kind: str) -> Any:
    return next((mark for mark in marks if mark.kind == kind), None)


def _shown(item: dict[str, Any], show: str) -> bool:
    status = item["row"].status
    if show == "waiting":
        return status == "arrived"
    if show == "late":
        return item["desk"]["late"]
    if show == "in_progress":
        return status == "in_progress"
    if show == "to_pay":
        return item["to_pay"] is not None
    if show == "upcoming":
        return status in UPCOMING
    return status in DESK_STATUSES or item["to_pay"] is not None


def _desk_order(items: list[dict[str, Any]], order: str) -> list[dict[str, Any]]:
    """By the time, or (the default) the longest wait first, then who is in, who owes and who still comes."""
    if order == "time":
        return sorted(items, key=lambda item: (item["row"].starts_at, item["row"].code))
    rank = {"arrived": 0, "in_progress": 1, "completed": 2}
    return sorted(
        items,
        key=lambda item: (
            rank.get(item["row"].status, 3),
            item["row"].arrived_at or item["row"].starts_at,
            item["row"].starts_at,
            item["row"].code,
        ),
    )


def _local_time(moment: datetime, zone: ZoneInfo) -> time:
    local = moment.astimezone(zone)
    return time(local.hour, local.minute)


def _day_timeline(agendas: Any, labels: dict[UUID, str], zone: ZoneInfo, now: datetime) -> dict[str, Any] | None:
    """The day of each agenda in quarter hours (``day-timeline`` of the core, #1279), from 8h to 18h at least."""
    from skeleton.web.day_timeline import Block, Resource, day_timeline

    resources, first, last = [], 8, 18
    for agenda in agendas:
        blocks = []
        for row in agenda.appointments:
            state = STATE_TIMELINE.get(row.status)
            if state is None or row.mode == WALK_IN:
                continue
            start, end = row.starts_at.astimezone(zone), row.ends_at.astimezone(zone)
            first, last = min(first, start.hour), max(last, end.hour + (1 if end.minute else 0))
            blocks.append(Block(_local_time(row.starts_at, zone), _local_time(row.ends_at, zone), state))
        free = len(agenda.free)
        resources.append(
            Resource(
                labels.get(agenda.schedule.sysid, agenda.schedule.name),
                free_label=ngettext("%(count)d livre", "%(count)d livres", free) % {"count": free},
                blocks=blocks,
            )
        )
    if not resources:
        return None
    return day_timeline(start_hour=first, end_hour=min(last, 24), resources=resources, now=_local_time(now, zone))


def _reception_highlight(request: HttpRequest, practice: Any) -> dict[str, Any] | None:
    """What another app says of the day at the desk (#319): the first highlight of the first contribution."""
    from skeleton.web.slots import resolve_slot

    from .interface_slots import RECEPTION_HIGHLIGHTS

    for item in resolve_slot(request, RECEPTION_HIGHLIGHTS, practice_id=practice.sysid):
        if item.data:
            highlight = item.data[0]
            return {"label": highlight.label, "value": highlight.value, "hint": highlight.detail, "url": item.url}
    return None


def _coverages(request: HttpRequest, rows: Any) -> dict[UUID, Any]:
    """The health plan card each appointment was booked with, in one read for every 200."""
    found: dict[UUID, Any] = {}
    for ids in _batches(row.coverage_id for row in rows if row.coverage_id is not None):
        try:
            items = PatientService().coverages_by_id(actor=request.user, coverage_ids=ids)
        except (Forbidden, NotFound):
            return {}
        found.update((item.sysid, item) for item in items)
    return found


def _paid_by(row: Any, coverages: dict[UUID, Any], day: date) -> tuple[str, bool]:
    """Who pays, in the words of a row ("particular", the health plan), and whether the card has expired."""
    from .models import PaymentKind

    card = coverages.get(row.coverage_id) if row.payment_kind == "insurance" else None
    if card is not None:
        return card.insurer_name, card.valid_until is not None and card.valid_until < day
    return str(PaymentKind(row.payment_kind).label).lower() if row.payment_kind else "", False


def _kind_text(item: dict[str, Any], paid_by: str) -> str:
    row = item["row"]
    return ", ".join(
        part
        for part in (
            item["kind"],
            paid_by,
            gettext("encaixe") if row.is_fit_in else "",
            gettext("teleconsulta") if row.modality == "telehealth" else "",
        )
        if part
    )


def _matching(items: list[dict[str, Any]], term: str) -> list[dict[str, Any]]:
    """The rows whose patient's name or appointment code answers the search, by the core's common engine."""
    query = parse_query(term, config="simple")
    return [
        item
        for item in items
        if match_text(query, [item["patient"].display_name if item["patient"] else "", item["row"].code]).score
    ]


def _coming_day(request: HttpRequest, today: date) -> date:
    """The day of the desk: today, or a coming one in the address; anything else is today."""
    try:
        day = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        return today
    return day if today < day <= today + timedelta(days=COMING_DAYS) else today


def _delays(agendas: Any, labels: dict[UUID, str], now: datetime) -> list[str]:
    """Which schedules run late: how long past the time of the next patient who already waits."""
    texts = []
    for agenda in agendas:
        late = [
            int((now - row.starts_at).total_seconds() // 60)
            for row in agenda.appointments
            if row.status == "arrived" and row.mode != WALK_IN and row.starts_at < now
        ]
        if late and max(late) >= WAIT_ALERT_MINUTES:
            texts.append(
                gettext("%(name)s com %(minutes)d min de atraso")
                % {"name": labels[agenda.schedule.sysid], "minutes": max(late)}
            )
    return texts


@require_http_methods(["GET", "POST"])
@practice_page
def reception_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The desk of today, or of a coming day (``date``) to confirm who comes.

    ``show`` filters by situation (the chips), ``agenda`` by one schedule and ``order`` sorts; every choice is in
    the address, so back and a shared link work. A POST only searches by name: the term never goes in the
    address. The page never reloads itself: the optional script swaps the board of today in place.
    """
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    today, now = dj_timezone.localdate(), dj_timezone.now()
    day = _coming_day(request, today)
    coming = day != today
    base = reverse("med_scheduling:reception", args=(organization_id,))
    show, order = request.GET.get("show", ""), request.GET.get("order", "")
    show = show if show in (COMING_FILTERS if coming else RECEPTION_FILTERS) else ""
    order = order if order in RECEPTION_ORDERS and not coming else ""
    dated = {"date": day.isoformat()} if coming else {}
    scope = _agenda_scope(request, base, **dated, **({"show": show} if show else {}))
    agendas = _service().day(actor=request.user, date=day, schedule_ids=scope["ids"])
    picked = _uuid_or_none(request.GET.get("agenda", ""))
    if picked not in {agenda.schedule.sysid for agenda in agendas}:
        picked = None
    state = {
        **dated,
        "agendas": scope["query"].get("agendas", ""),
        "agenda": str(picked or ""),
        "show": show,
        "order": order,
    }

    def address(fragment: str = "#board", **changes: str) -> str:
        query = {key: value for key, value in {**state, **changes}.items() if value}
        return f"{base}?{urlencode(query)}{fragment}" if query else f"{base}{fragment}"

    zone = ZoneInfo(practice.timezone)
    people = {key: item.display_name for key, item in _professionals_of(request).items()}
    labels = {
        agenda.schedule.sysid: people.get(agenda.schedule.professional_id, "") or agenda.schedule.name
        for agenda in agendas
    }
    term = request.POST.get("q", "").strip()[:100] if request.method == "POST" else ""
    values = {
        "today": today,
        "day": day,
        "now": now.astimezone(zone),
        "scope": scope,
        "mine": scope["scope"] == "mine",
        "query": term,
        "coming": coming,
        "heading": day_heading(day, today),
        "days": [
            {"label": gettext("Hoje"), "url": _reception_url(organization_id), "current": not coming},
            {
                "label": gettext("Amanhã"),
                "url": _reception_url(organization_id, (today + timedelta(days=1)).isoformat()),
                "current": day == today + timedelta(days=1),
            },
        ],
        "show": show,
        "agenda_options": [(str(key), label) for key, label in labels.items()] if len(labels) > 1 else [],
        "agenda": str(picked or ""),
        "order": order or "wait",
        "all_url": address(show=""),
        "refresh_url": address(""),
        "kept": {key: value for key, value in state.items() if value and key not in ("order", "agenda")},
    }
    build = _coming_board if coming else _today_board
    values.update(
        build(request, organization_id, practice, agendas, day=day, now=now, zone=zone, people=people, labels=labels)
    )
    items = values.pop("rows")
    in_agenda = [item for item in items if picked is None or item["schedule_id"] == picked]
    if coming:
        show = show or ("unconfirmed" if any(item["row"].status == "scheduled" for item in in_agenda) else "all")
        shown = [item for item in in_agenda if _coming_shown(item, show)]
        chips = _coming_chips(in_agenda, show, address)
    else:
        shown = [item for item in in_agenda if _shown(item, show)]
        chips = _today_chips(in_agenda, show, address)
    if term:
        # A search is of the whole day: who looks for a person does not know in which filter they are.
        shown = _matching([item for item in in_agenda if coming or item["row"].status != "cancelled"], term)
    shown = (
        sorted(shown, key=lambda item: (item["row"].starts_at, item["row"].code))
        if coming
        else _desk_order(shown, order)
    )
    actions = {} if coming else desk_actions(request, organization_id, [item["row"] for item in shown])
    for item in shown:
        item["actions"] = actions.get(item["row"].sysid, [])
        _with_amount(item)
    values.update(show=show, chips=chips, items=shown, any_row=bool(in_agenda), columns=5 if values["mine"] else 6)
    template = "med_scheduling/reception_day.html" if coming else "med_scheduling/reception.html"
    return render(request, template, _context(request, organization_id, "reception", practice=practice, **values))


def _with_amount(item: dict[str, Any]) -> None:
    """ "Receber R$ 250,00": the amount an app says is owed goes in the words of that app's own action."""
    mark = item.get("to_pay")
    if mark is None or not mark.detail:
        return
    owner = mark.code.split(".", 1)[0]
    for action in item["actions"]:
        if action["code"].split(".", 1)[0] == owner:
            action["label"] = f"{action['label']} {mark.detail}"
            break


def _chip(label: str, count: int, url: str, current: bool) -> dict[str, Any]:
    return {"label": label, "url": url, "current": current, "count": count}


def _today_chips(items: list[dict[str, Any]], show: str, address: Any) -> list[dict[str, Any]]:
    """Up to four chips, each with how many rows it leaves (a list with more filters takes a field, core rule)."""
    names = {"": gettext("Todas"), "waiting": gettext("Esperando"), "in_progress": gettext("Em atendimento")}
    names |= {"to_pay": gettext("Para receber"), "upcoming": gettext("Ainda vêm"), "late": gettext("Atrasadas")}
    keys = ["", "waiting", "to_pay" if any(item["to_pay"] for item in items) else "in_progress", "upcoming"]
    if show and show not in keys:
        keys[2] = show
    return [_chip(names[key], sum(_shown(item, key) for item in items), address(show=key), show == key) for key in keys]


def _coming_shown(item: dict[str, Any], show: str) -> bool:
    if show == "unconfirmed":
        return item["row"].status == "scheduled"
    if show == "confirmed":
        return item["row"].status == "confirmed"
    if show == "undelivered":
        return item["reminder"] is not None and item["reminder"].tone == "danger"
    return True


def _coming_chips(items: list[dict[str, Any]], show: str, address: Any) -> list[dict[str, Any]]:
    names = {
        "unconfirmed": gettext("Falta confirmar"),
        "undelivered": gettext("Mensagem não entregue"),
        "confirmed": gettext("Confirmadas"),
        "all": gettext("Todas"),
    }
    chips = []
    for key, label in names.items():
        count = sum(_coming_shown(item, key) for item in items)
        if key != "undelivered" or count or show == key:  # Only when an app says what happened to the messages.
            chips.append(_chip(label, count, address(show=key), show == key))
    return chips


def _today_board(
    request: HttpRequest,
    organization_id: UUID,
    practice: Any,
    agendas: Any,
    *,
    day: date,
    now: datetime,
    zone: ZoneInfo,
    people: dict[UUID, str],
    labels: dict[UUID, str],
) -> dict[str, Any]:
    kind_names = _kind_names(request)
    professionals = _professionals_of(request)
    rows = [row for agenda in agendas for row in agenda.appointments]
    names = _patient_names(request, [row.patient_id for row in rows])
    timed = [row for row in rows if row.mode != WALK_IN and row.status != "cancelled"]
    phones = _phones(request, [row.patient_id for row in timed if row.status in UPCOMING])
    coverages = _coverages(request, timed)
    marks = row_marks(request, "appointment", [row.sysid for row in timed if row.status == "completed"])
    rooms = _room_names(request) if any(row.room_id for row in timed) else {}
    counts = dict.fromkeys(("all", "waiting", "late", "in_progress", "upcoming"), 0)
    waiting: set[UUID] = set()
    long_wait: set[UUID] = set()
    items = []
    for agenda in agendas:
        # Who waits for this professional, in the order the home and the queue call them: the arrival.
        line = [row for row in agenda.appointments if row.status == "arrived" and row.mode != WALK_IN]
        place = {row.sysid: index for index, row in enumerate(sorted(line, key=lambda row: (row.arrived_at, row.code)))}
        booked = [row for row in agenda.appointments if row.mode != WALK_IN and row.status != "cancelled"]
        for item in _with_patients(request, booked, zone, names, kind_names):
            row = item["row"]
            item["desk"] = desk_state(row, now, writable=agenda.schedule.writable)
            item["writable"] = agenda.schedule.writable
            item["professional"] = people.get(row.professional_id, "") or labels[agenda.schedule.sysid]
            item["schedule_id"] = agenda.schedule.sysid
            item["to_pay"] = _mark(marks.get(row.sysid, []), "payment")
            item["ahead"] = place.get(row.sysid)
            paid_by, expired = _paid_by(row, coverages, day)
            facts = [_kind_text(item, paid_by)]
            if row.status == "arrived" and row.arrived_at is not None:
                minutes = int((now - row.arrived_at).total_seconds() // 60)
                item["wait"] = {"minutes": max(minutes, 0), "long": minutes > WAIT_ALERT_MINUTES}
                facts.append(gettext("chegou às %(time)s") % {"time": f"{row.arrived_at.astimezone(zone):%H:%M}"})
                # check_in notifies the person linked to the professional of the appointment (#208).
                linked = professionals.get(row.professional_id) if row.professional_id else None
                item["notice"] = "sent" if linked is not None and linked.user_id else "none"
            elif row.status == "in_progress" and row.room_id in rooms:
                facts.append(rooms[row.room_id])
            elif row.status in UPCOMING:
                facts.append(phone_text(phones.get(row.patient_id, "")))
                item["late_minutes"] = int((now - row.starts_at).total_seconds() // 60) if item["desk"]["late"] else 0
            item["expired_card"] = expired and row.status in DESK_STATUSES
            item["facts"] = " · ".join(part for part in facts if part)
            items.append(item)
        for row in agenda.appointments:  # The numbers of the heading take the walk-in appointments too.
            if row.status == "cancelled":
                continue
            counts["all"] += 1
            if row.status == "arrived":
                waiting.add(row.patient_id)  # A patient arrived for two appointments waits once (#205).
                if row.arrived_at is not None and now - row.arrived_at > timedelta(minutes=WAIT_ALERT_MINUTES + 1):
                    long_wait.add(row.patient_id)
            counts["in_progress"] += row.status == "in_progress"
            counts["upcoming"] += row.status in UPCOMING
            counts["late"] += row.status in UPCOMING and row.mode != WALK_IN and row.starts_at < now
    counts["waiting"] = len(waiting)
    queues = [
        card
        for agenda in agendas
        for card in _session_cards(agenda.sessions, agenda.schedule, organization_id, zone, names, kind_names)
    ]
    queue_actions(request, organization_id, queues)
    summary = gettext("%(waiting)s esperando, %(late)s atrasados e %(in_progress)s em atendimento, de %(all)s hoje.")
    return {
        "rows": items,
        "facts": _desk_facts(counts, len(long_wait), _delays(agendas, labels, now)),
        "highlight": _reception_highlight(request, practice),
        "summary": summary % counts,
        "timeline": _day_timeline(agendas, labels, zone, now),
        "queues": queues,
        "to_reschedule": len(_service().rescheduling(actor=request.user)),
        "undo_minutes": CHECK_IN_UNDO_MINUTES,
    }


def _desk_facts(counts: dict[str, int], long_wait: int, delays: list[str]) -> str:
    """The line under the title: who waits, for how long, who still comes and who runs late."""
    if not counts["all"]:
        return gettext("Nenhuma consulta hoje.")
    waits = ngettext("%(count)d esperando", "%(count)d esperando", counts["waiting"]) % {"count": counts["waiting"]}
    if not counts["waiting"]:
        waits = gettext("Ninguém esperando")
    elif long_wait:
        waits = gettext("%(waits)s, %(count)d há mais de 15 min") % {"waits": waits, "count": long_wait}
    coming = ngettext("%(count)d ainda vem", "%(count)d ainda vêm", counts["upcoming"]) % {"count": counts["upcoming"]}
    return " · ".join([waits, *([coming] if counts["upcoming"] else []), *delays])


def _coming_board(
    request: HttpRequest,
    organization_id: UUID,
    practice: Any,
    agendas: Any,
    *,
    day: date,
    now: datetime,
    zone: ZoneInfo,
    people: dict[UUID, str],
    labels: dict[UUID, str],
) -> dict[str, Any]:
    """Who comes on another day: the phone, the state of the reminder and "Confirmar" in the row."""
    kind_names = _kind_names(request)
    rows = [row for agenda in agendas for row in agenda.appointments if row.status in UPCOMING]
    names = _patient_names(request, [row.patient_id for row in rows])
    phones = _phones(request, [row.patient_id for row in rows])
    marks = row_marks(request, "appointment", [row.sysid for row in rows])
    coverages = _coverages(request, rows)
    items = []
    for agenda in agendas:
        booked = [row for row in agenda.appointments if row.status in UPCOMING]
        for item in _with_patients(request, booked, zone, names, kind_names):
            row = item["row"]
            paid_by, expired = _paid_by(row, coverages, day)
            item |= {
                "writable": agenda.schedule.writable,
                "professional": people.get(row.professional_id, "") or labels[agenda.schedule.sysid],
                "schedule_id": agenda.schedule.sysid,
                "phone": phones.get(row.patient_id, ""),
                "facts": _kind_text(item, paid_by),
                "expired_card": expired,
                "reminder": _mark(marks.get(row.sysid, []), "reminder"),
            }
            items.append(item)
    confirmed = sum(item["row"].status == "confirmed" for item in items)
    numbers = {
        "appointments": ngettext("%(count)d consulta", "%(count)d consultas", len(items)) % {"count": len(items)},
        "schedules": ngettext("%(count)d agenda", "%(count)d agendas", len(agendas)) % {"count": len(agendas)},
        "confirmed": ngettext("%(count)d confirmada", "%(count)d confirmadas", confirmed) % {"count": confirmed},
        "missing": len(items) - confirmed,
    }
    facts = gettext("%(appointments)s em %(schedules)s: %(confirmed)s e %(missing)d sem confirmar.") % numbers
    return {
        "rows": items,
        "facts": facts if items else gettext("Nenhuma consulta marcada neste dia."),
        "reminders": any(item["reminder"] is not None for item in items),
    }


def queue_actions(request: HttpRequest, organization_id: UUID, cards: list[dict[str, Any]]) -> None:
    """The place of who waits in each walk-in session and the actions of other apps ("Chamar") on them."""
    waiting = [item for card in cards for item in card["waiting"]]
    actions = desk_actions(request, organization_id, [item["row"] for item in waiting])
    for card in cards:
        for index, item in enumerate(card["waiting"]):
            item["ahead"] = index
            item["actions"] = actions.get(item["row"].sysid, [])


@practice_page
def queue_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID, day: str) -> HttpResponse:
    """The walk-in sessions of a schedule on one day, each with its queue; who cannot read the schedule gets 404."""
    practice = _practice_or_none(request)
    try:
        when = date.fromisoformat(day)
    except ValueError:
        raise Http404 from None
    try:
        schedule = _service().schedule(actor=request.user, schedule_id=schedule_id)
        sessions = _service().queue(actor=request.user, schedule_id=schedule_id, date=when)
    except (NotFound, Forbidden):
        raise Http404 from None
    if practice is None:
        raise Http404
    zone = ZoneInfo(practice.timezone)
    kind_names = _kind_names(request)
    names = _patient_names(
        request,
        [
            entry.appointment.patient_id
            for session in sessions
            for group in (session.waiting, session.expected, session.in_progress, session.finished)
            for entry in group
        ],
    )
    queues = _session_cards(sessions, schedule, organization_id, zone, names, kind_names)
    queue_actions(request, organization_id, queues)
    today = dj_timezone.localdate()

    def address(other: date) -> str:
        return reverse("med_scheduling:queue", args=(organization_id, schedule_id, other.isoformat()))

    return render(
        request,
        "med_scheduling/queue.html",
        _context(
            request,
            organization_id,
            "reception",
            schedule=schedule,
            day=when,
            heading=day_heading(when, today),
            facts=" · ".join([schedule.name, *(f"{card['hours']}, {card['occupancy']}" for card in queues)]),
            arrive_url=next((card["arrive_url"] for card in queues if card["arrive_url"]), ""),
            previous_url=address(when - timedelta(days=1)),
            following_url=address(when + timedelta(days=1)),
            today_url=address(today),
            is_today=when == today,
            many=len(queues) > 1,
            queues=queues,
        ),
    )
