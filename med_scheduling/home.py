"""What the scheduling app puts in the menu and on the organization's home (#460).

The menu entry "Agenda" and the boxes of the day: the patient in turn and the day's list for who
attends, who waits and what to resolve for the front desk, the clinic's day for who manages. Who is
who comes from ``SchedulingService.agenda_use`` (the access of the person, never the name of a
role), so somebody who attends and owns the clinic gets both, each box once.

``visible`` runs with the page and only reads facts kept for the request; every ``context`` runs in
the deferred request of its box, with the person's own access and a fixed number of reads. Orders,
regions and slots are the contract of docs/extension-points.md.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.urls import reverse
from django.utils import timezone as dj_timezone
from django.utils.translation import gettext, gettext_lazy, ngettext

ROWS_TEMPLATE = "skeleton/web/components/action-list.html"
UPCOMING = ("scheduled", "confirmed")
# Up to 20 schedules, as the day of the service: a home shows a clinic, not a list without end.
MAX_SCHEDULES = 20
# How far the front desk looks for the first free time of each schedule.
FIRST_FREE_DAYS = 7
# The highlight on top takes the first two actions of the appointment below this order: the steps of
# the patient in turn (Atender 10, Chamar 15, Ver evolução 16), never the desk's (Receber 20...).
TURN_ACTION_ORDER = 20
TURN_CHIPS = 4
# The boxes that draw a table, which is its own card: the core leaves out the frame.
TABLE_BOXES = ("clinic_today",)


def _service() -> Any:
    from .service_api import SchedulingService

    return SchedulingService()


def _use(actor: Any) -> Any:
    return _service().agenda_use(actor=actor)


def _organization_id() -> Any:
    from skeleton.tenancy.context import current_context

    return current_context().organization_id


def _zone(actor: Any) -> ZoneInfo:
    from applications.med_patients.service_api import clinic_timezone

    return ZoneInfo(clinic_timezone(actor=actor).name)


def _today(actor: Any) -> date:
    from applications.med_patients.service_api import clinic_today

    return clinic_today(actor=actor)


# ------------------------------------------------------------------------------- menu


def menu_visible(*, actor: Any) -> bool:
    """Who attends, books or configures the agenda, or manages the access: only presentation.

    Who only reads the schedules (the finance, #213) reaches them from the charges, and the direct
    address answers as before.
    """
    from skeleton.service_api import NotFound
    from skeleton.service_api.access import AccessService

    # The menu of every page asks this (#464): who manages or attends is known without reading the schedules.
    if "access.manage" in AccessService().capabilities(actor=actor):
        return True
    if _service().my_professional(actor=actor) is not None or _use(actor).desk_schedule_ids:
        return True
    try:
        return _service().practice(actor=actor).writable  # The reception before the first schedule.
    except NotFound:
        return False


# ------------------------------------------------------------------------------- the day, read once


def _day(actor: Any, day: date, schedule_ids: tuple[UUID, ...]) -> tuple[Any, ...]:
    """The agendas of a day, kept for the request: the heading and the boxes of a page share them."""
    from skeleton.service_api import request_memo

    ids = tuple(sorted(schedule_ids, key=str))[:MAX_SCHEDULES]
    if not ids:
        return ()
    return request_memo(
        "med_scheduling.home_day",
        (actor.pk, day, ids),
        lambda: _service().day(actor=actor, date=day, schedule_ids=ids),
    )


def _rows(agendas: Any) -> list[Any]:
    return sorted(
        (row for agenda in agendas for row in agenda.appointments if row.status != "cancelled"),
        key=lambda row: (row.starts_at, row.code),
    )


def _patients(actor: Any, rows: list[Any]) -> dict[UUID, Any]:
    from applications.med_patients.service_api import PatientService
    from skeleton.service_api import Forbidden, NotFound

    ids = tuple(dict.fromkeys(row.patient_id for row in rows))
    found: dict[UUID, Any] = {}
    for first in range(0, len(ids), 200):
        try:
            items = PatientService().summaries(actor=actor, patient_ids=ids[first : first + 200])
        except (Forbidden, NotFound):
            return {}
        found.update((item.sysid, item) for item in items)
    return found


def _kinds(actor: Any) -> dict[UUID, str]:
    from skeleton.service_api import Forbidden, NotFound

    try:
        return {item.sysid: item.name for item in _service().appointment_types(actor=actor, active_only=False)}
    except (Forbidden, NotFound):
        return {}


def _people(actor: Any) -> dict[UUID, str]:
    from skeleton.service_api import Forbidden, NotFound

    try:
        return {item.sysid: item.display_name for item in _service().professionals(actor=actor, active_only=False)}
    except (Forbidden, NotFound):
        return {}


def _schedule_label(schedule: Any, people: dict[UUID, str]) -> str:
    return people.get(schedule.professional_id, "") or schedule.name


def _clock(moment: datetime, zone: ZoneInfo) -> str:
    return f"{moment.astimezone(zone):%H:%M}"


def _name(patient: Any) -> str:
    return patient.display_name if patient is not None else gettext("Paciente")


def _minutes(since: datetime, now: datetime) -> int:
    return max(int((now - since).total_seconds() // 60), 0)


def _span(minutes: int) -> str:
    if minutes < 60:
        return gettext("%(minutes)d min") % {"minutes": minutes}
    return gettext("%(hours)d h %(minutes)02d min") % {"hours": minutes // 60, "minutes": minutes % 60}


def _day_url(day: date, **query: str) -> str:
    from urllib.parse import urlencode

    address = reverse("med_scheduling:day", args=(_organization_id(),))
    return f"{address}?{urlencode({'date': day.isoformat(), **query})}"


def _appointment_url(row: Any) -> str:
    return reverse("med_scheduling:appointment", args=(_organization_id(), row.sysid))


def _counts(rows: list[Any]) -> dict[str, int]:
    return {
        "all": len(rows),
        "done": sum(row.status == "completed" for row in rows),
        "waiting": sum(row.status == "arrived" for row in rows),
        "inside": sum(row.status == "in_progress" for row in rows),
        "expected": sum(row.status in UPCOMING for row in rows),
        "missed": sum(row.status == "no_show" for row in rows),
    }


# ------------------------------------------------------------------------------- the heading


def heading(*, actor: Any) -> Any:
    """ "Bom dia, Dra. Ana" with the day in numbers, for who attends or is at the front desk."""
    from applications.med_patients.service_api import clinic_greeting, day_text, person_greeting
    from skeleton.system.dashboard_widgets import HomeHeading

    use = _use(actor)
    if not use.attends and not use.front_desk:
        return None
    today = _today(actor)
    if use.attends:
        counts = _counts(_rows(_day(actor, today, use.own_schedule_ids)))
        title = f"{clinic_greeting(actor=actor)}, {use.display_name}"
        if not counts["all"]:
            summary = gettext("nenhum paciente na sua agenda hoje.")
        else:
            parts = [
                ngettext("%(count)d atendido", "%(count)d atendidos", counts["done"]) % {"count": counts["done"]}
                if counts["done"]
                else "",
                ngettext("%(count)d em atendimento", "%(count)d em atendimento", counts["inside"])
                % {"count": counts["inside"]}
                if counts["inside"]
                else "",
                ngettext("%(count)d esperando", "%(count)d esperando", counts["waiting"]) % {"count": counts["waiting"]}
                if counts["waiting"]
                else "",
                ngettext("%(count)d por vir", "%(count)d por vir", counts["expected"]) % {"count": counts["expected"]}
                if counts["expected"]
                else "",
                ngettext("%(count)d falta", "%(count)d faltas", counts["missed"]) % {"count": counts["missed"]}
                if counts["missed"]
                else "",
            ]
            total = ngettext("%(count)d paciente hoje", "%(count)d pacientes hoje", counts["all"]) % {
                "count": counts["all"]
            }
            summary = f"{total}: {', '.join(part for part in parts if part)}."
        return HomeHeading(title, f"{day_text(today)} · {summary}")
    agendas = _day(actor, today, use.desk_schedule_ids)
    total = len(_rows(agendas))
    summary = gettext("%(appointments)s em %(schedules)s.") % {
        "appointments": ngettext("%(count)d consulta", "%(count)d consultas", total) % {"count": total},
        "schedules": ngettext("%(count)d agenda", "%(count)d agendas", len(agendas)) % {"count": len(agendas)},
    }
    return HomeHeading(person_greeting(actor=actor), f"{day_text(today)} · {summary}")


# ------------------------------------------------------------------------------- the highlight on top


def now_visible(*, actor: Any) -> bool:
    use = _use(actor)
    return use.attends or use.front_desk


def in_turn(agendas: Any) -> Any | None:
    """The patient the professional is with or sees next: in the room, or who waits and is called first.

    Among who waits, the call order of the walk-in session (priority first) against the longest wait
    of the ones with a time: a priority patient comes first.
    """
    rows = _rows(agendas)
    inside = next((row for row in rows if row.status == "in_progress"), None)
    if inside is not None:
        return inside
    waiting = [
        (not session.waiting[0].is_priority, session.waiting[0].appointment)
        for agenda in agendas
        for session in agenda.sessions
        if session.waiting
    ]
    waiting += [(True, row) for row in rows if row.status == "arrived" and row.mode != "walk_in"]
    if not waiting:
        return None
    return min(waiting, key=lambda item: (item[0], item[1].arrived_at or item[1].starts_at, item[1].code))[1]


def _turn_actions(request: Any, actor: Any, row: Any, *, limit: int) -> list[dict[str, Any]]:
    """The first actions of the appointment that are the professional's, as the appointment page draws them."""
    from skeleton.service_api import Forbidden, NotFound

    from .interface_slots import contribution_of
    from .views import _drawn_actions

    try:
        actions = _service().appointment_actions(actor=actor, appointment_id=row.sysid)
    except (NotFound, Forbidden):
        return []
    own = []
    for action in actions:
        contribution = contribution_of(action.code)
        if contribution is not None and contribution.order < TURN_ACTION_ORDER:
            own.append(action)
    drawn = _drawn_actions(request, _organization_id(), row.sysid, own)
    return [
        {"label": item["label"], "url": item["url"], "method": item["method"]} for item in drawn if item["enabled"]
    ][:limit]


def turn_rows(request: Any, row: Any) -> list[dict[str, Any]]:
    """What the other apps say of a patient before the visit, one row each, with the page it leads to."""
    from skeleton.web.slots import resolve_slot

    from .interface_slots import TURN_HIGHLIGHTS

    rows = []
    for item in resolve_slot(request, TURN_HIGHLIGHTS, appointment_id=row.sysid, patient_id=row.patient_id):
        for highlight, url in zip(item.data, item.urls, strict=True):
            rows.append(
                {
                    "label": str(highlight.label),
                    "value": f"{highlight.value} {highlight.unit}".strip(),
                    "detail": str(highlight.detail),
                    "tone": highlight.tone,
                    "url": url,
                }
            )
    return rows


def _turn_highlights(request: Any, row: Any) -> tuple[list[str], list[dict[str, Any]]]:
    """What the other apps say of the patient in turn: neutral ones as text, the others as chips."""
    from skeleton.system.search_providers import HitBadge

    texts, chips = [], []
    for item in turn_rows(request, row):
        text = f"{item['label']}: {item['value']}" if item["label"] else item["value"]
        if item["tone"] == "neutral":
            texts.append(text)
        elif len(chips) < TURN_CHIPS:
            chips.append({"code": HitBadge(text[:40], item["tone"]), "text": text})
    return texts, chips


def _attending_now(request: Any, actor: Any, use: Any) -> dict[str, Any] | None:
    from applications.med_patients.service_api import age_on

    today, now, zone = _today(actor), dj_timezone.now(), _zone(actor)
    agendas = _day(actor, today, use.own_schedule_ids)
    row = in_turn(agendas)
    following = row is None
    if following:  # Nobody here yet: the next one still expected, without any clinical reading.
        row = next((item for item in _rows(agendas) if item.status in UPCOMING and item.mode != "walk_in"), None)
        if row is None:
            return None
    patient = _patients(actor, [row]).get(row.patient_id)
    age = age_on(patient.birth_date, today) if patient is not None else None
    title = _name(patient)
    if age is not None:
        title = ngettext("%(name)s, %(age)d ano", "%(name)s, %(age)d anos", age) % {"name": title, "age": age}
    parts = [_kinds(actor).get(row.appointment_type_id, "")]
    texts: list[str] = []
    chips: list[dict[str, Any]] = []
    if following:
        eyebrow = gettext("Próximo paciente")
        moment = _clock(row.starts_at, zone)
        parts.append(
            gettext("marcado para %(time)s, ainda não chegou") % {"time": moment}
            if row.starts_at >= now
            else gettext("era às %(time)s, ainda não chegou") % {"time": moment}
        )
    else:
        eyebrow = gettext("Agora · %(time)s") % {"time": _clock(now, zone)}
        if row.status == "in_progress":
            parts.append(gettext("em atendimento"))
        elif row.arrived_at is not None:
            parts.append(
                gettext("chegou às %(time)s, espera há %(wait)s")
                % {"time": _clock(row.arrived_at, zone), "wait": _span(_minutes(row.arrived_at, now))}
            )
        texts, chips = _turn_highlights(request, row)
    actions = _turn_actions(request, actor, row, limit=2)
    page = {"label": gettext("Ver a consulta"), "url": _appointment_url(row), "icon": "calendar"}
    return {
        "eyebrow": eyebrow,
        "title": title,
        "detail": " · ".join(part for part in (*parts, *texts) if part),
        "chips": chips,
        "primary": actions[0] if actions else page,
        "secondary": actions[1] if len(actions) > 1 else (page if actions else None),
    }


def _desk_now(actor: Any, use: Any) -> dict[str, Any]:
    from .reception_views import WAIT_ALERT_MINUTES

    today, now, zone = _today(actor), dj_timezone.now(), _zone(actor)
    agendas = _day(actor, today, use.desk_schedule_ids)
    rows = _rows(agendas)
    waits: dict[UUID, int] = {}  # A patient arrived for two appointments waits once (#205).
    for row in rows:
        if row.status == "arrived":
            minutes = _minutes(row.arrived_at, now) if row.arrived_at else 0
            waits[row.patient_id] = max(minutes, waits.get(row.patient_id, 0))
    late = sum(minutes > WAIT_ALERT_MINUTES for minutes in waits.values())
    if waits:
        title = ngettext("%(count)d paciente esperando", "%(count)d pacientes esperando", len(waits)) % {
            "count": len(waits)
        }
        if late:
            title = gettext("%(waiting)s, %(late)d há mais de %(minutes)d min") % {
                "waiting": title,
                "late": late,
                "minutes": WAIT_ALERT_MINUTES,
            }
    else:
        title = gettext("Ninguém esperando agora")
    coming = next(
        (row for row in rows if row.status in UPCOMING and row.mode != "walk_in" and row.starts_at >= now), None
    )
    if coming is None:
        detail = gettext("Não há mais chegadas previstas para hoje.")
    else:
        people = _people(actor)
        schedule = next(agenda.schedule for agenda in agendas if agenda.schedule.sysid == coming.schedule_id)
        detail = gettext("A próxima chegada prevista é às %(time)s: %(patient)s, com %(professional)s.") % {
            "time": _clock(coming.starts_at, zone),
            "patient": _name(_patients(actor, [coming]).get(coming.patient_id)),
            "professional": people.get(coming.professional_id, "") or _schedule_label(schedule, people),
        }
    organization_id = _organization_id()
    return {
        "eyebrow": gettext("Agora · %(time)s") % {"time": _clock(now, zone)},
        "title": title,
        "detail": detail,
        "primary": {
            "label": gettext("Abrir a recepção"),
            "url": reverse("med_scheduling:reception", args=(organization_id,)),
        },
        "secondary": {
            "label": gettext("Marcar consulta"),
            "url": reverse("med_scheduling:book", args=(organization_id,)),
            "icon": "calendar",
        },
    }


def now_context(*, request: Any, actor: Any) -> dict[str, Any] | None:
    """The patient in turn for who attends; the waiting room for the front desk. One highlight, never both."""
    use = _use(actor)
    if use.attends:
        found = _attending_now(request, actor, use)
        if found is not None or not use.front_desk:
            return found
    return _desk_now(actor, use)


# ------------------------------------------------------------------------------- lists of the day


def attends(*, actor: Any) -> bool:
    return _use(actor).attends


def front_desk(*, actor: Any, organization_id: Any = None) -> bool:
    return _use(actor).front_desk


def _state(row: Any, now: datetime) -> Any:
    from skeleton.system.search_providers import HitBadge

    from .templatetags.med_scheduling_labels import TONES, scheduling_label

    if row.status in UPCOMING and row.mode != "walk_in" and row.starts_at < now:
        return HitBadge((gettext("Atrasada %(time)s") % {"time": _span(_minutes(row.starts_at, now))})[:40], "warning")
    return HitBadge(scheduling_label(row.status, "status")[:40], TONES.get(("status", row.status), "neutral"))


def my_day_context(*, request: Any, actor: Any) -> dict[str, Any]:
    """The day of who attends, by time, without the patient on top; a teleconsultation next has its way in."""
    use, today, now, zone = _use(actor), _today(actor), dj_timezone.now(), _zone(actor)
    agendas = _day(actor, today, use.own_schedule_ids)
    turn = in_turn(agendas)
    rows = [row for row in _rows(agendas) if turn is None or row.sysid != turn.sysid]
    patients, kinds = _patients(actor, rows), _kinds(actor)
    remote = next(
        (row for row in rows if row.modality == "telehealth" and row.status in UPCOMING and row.ends_at > now), None
    )
    items = []
    for row in rows:
        name = _name(patients.get(row.patient_id))
        moment = gettext("Ordem de chegada") if row.mode == "walk_in" else _clock(row.starts_at, zone)
        parts = [kinds.get(row.appointment_type_id, "")]
        if row.modality == "telehealth":
            parts.append(gettext("teleconsulta"))
        item = {
            "title": f"{moment} · {name}",
            "detail": " · ".join(part for part in parts if part),
            "url": _appointment_url(row),
            "badge": _state(row, now),
        }
        if remote is not None and row.sysid == remote.sysid:
            actions = _turn_actions(request, actor, row, limit=1)
            if actions:
                item["action"] = {**actions[0], "subject": name}
        items.append(item)
    if items:
        return {"rows": items, "more": {"label": gettext("Ver a agenda do dia"), "url": _day_url(today)}}
    return {
        "rows": [],
        "empty": gettext("Não há mais ninguém na sua agenda hoje.")
        if turn is not None
        else gettext("Nenhum paciente na sua agenda hoje."),
    }


def tomorrow_context(*, request: Any, actor: Any) -> dict[str, Any]:
    use, zone = _use(actor), _zone(actor)
    day = _today(actor) + timedelta(days=1)
    rows = _rows(_day(actor, day, use.own_schedule_ids))
    if not rows:
        return {"rows": [], "empty": gettext("Nenhum paciente marcado para amanhã.")}
    remote = sum(row.modality == "telehealth" for row in rows)
    parts = [
        gettext("Das %(start)s às %(end)s")
        % {"start": _clock(rows[0].starts_at, zone), "end": _clock(max(row.ends_at for row in rows), zone)}
    ]
    if remote:
        parts.append(ngettext("%(count)d teleconsulta", "%(count)d teleconsultas", remote) % {"count": remote})
    title = ngettext("%(count)d paciente", "%(count)d pacientes", len(rows)) % {"count": len(rows)}
    return {"rows": [{"title": title, "detail": " · ".join(parts), "url": _day_url(day)}]}


def first_free_context(*, request: Any, actor: Any) -> dict[str, Any]:
    """The first free time of each schedule the front desk books in, in the next days, with the way to book it."""
    from applications.med_patients.service_api import day_text

    from .views import _book_url

    use, today, zone = _use(actor), _today(actor), _zone(actor)
    ids = tuple(sorted(use.desk_schedule_ids, key=str))[:MAX_SCHEDULES]
    agendas = _service().days(
        actor=actor, start_date=today, end_date=today + timedelta(days=FIRST_FREE_DAYS - 1), schedule_ids=ids
    )
    people = _people(actor)
    first: dict[UUID, tuple[Any, Any, date]] = {}
    schedules: dict[UUID, Any] = {}
    for agenda in agendas:  # By day, then by name.
        schedules.setdefault(agenda.schedule.sysid, agenda.schedule)
        if agenda.free and agenda.schedule.sysid not in first:
            first[agenda.schedule.sysid] = (agenda.schedule, agenda.free[0], agenda.day)
    rows = []
    for key, schedule in schedules.items():
        label = _schedule_label(schedule, people)
        if key not in first:
            rows.append({"title": label, "detail": gettext("Sem horário livre nos próximos 7 dias")})
            continue
        _schedule, slot, day = first[key]
        names = {today: gettext("Hoje"), today + timedelta(days=1): gettext("Amanhã")}
        rows.append(
            {
                "title": label,
                "detail": f"{names.get(day) or day_text(day)}, {_clock(slot.starts_at, zone)}",
                "action": {
                    "label": gettext("Marcar"),
                    "url": _book_url(_organization_id(), key, day, slot.starts_at.isoformat()),
                    "icon": "calendar",
                    "subject": label,
                },
            }
        )
    return {"rows": rows, "empty": gettext("Nenhuma agenda com horários.")}


def manages(*, actor: Any, organization_id: Any = None) -> bool:
    return _use(actor).manages


def clinic_today_context(*, request: Any, actor: Any) -> dict[str, Any]:
    """The clinic's day in one row per schedule: numbers only, never a patient."""
    today = _today(actor)
    people = _people(actor)
    rows = [
        {
            "name": _schedule_label(agenda.schedule, people),
            "url": reverse("med_scheduling:schedule", args=(_organization_id(), agenda.schedule.sysid)),
            "free": len(agenda.free),
            **_counts(_rows((agenda,))),
        }
        for agenda in _service().day(actor=actor, date=today)
    ]
    return {"rows": rows, "day_url": _day_url(today, agendas="all")}


# ------------------------------------------------------------------------------- rows of "Precisa de você"


def confirm_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The appointments of tomorrow nobody confirmed yet."""
    from applications.med_patients.service_api import day_text

    day = _today(actor) + timedelta(days=1)
    rows = [row for row in _rows(_day(actor, day, _use(actor).desk_schedule_ids)) if row.status in UPCOMING]
    pending = sum(row.status == "scheduled" for row in rows)
    if not pending:
        return None
    title = ngettext(
        "%(count)d consulta de amanhã sem confirmar", "%(count)d consultas de amanhã sem confirmar", pending
    ) % {"count": pending}
    return {
        "rows": [
            {
                "title": title,
                "detail": ngettext("De %(count)d marcada para %(day)s", "De %(count)d marcadas para %(day)s", len(rows))
                % {"count": len(rows), "day": day_text(day).lower()},
                "icon": "calendar",
                "tone": "warning",
                "action": {"label": gettext("Confirmar"), "url": _day_url(day, agendas="all"), "subject": title},
            }
        ]
    }


def reschedule_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The patients whose time a block took, or whose professional left: the page "A remarcar" has them all."""
    from applications.med_patients.service_api import day_text

    found = _service().rescheduling(actor=actor)
    if not found:
        return None
    zone = _zone(actor)
    first = found[0].appointment
    day = first.starts_at.astimezone(zone).date()
    people = len({item.appointment.patient_id for item in found})
    title = ngettext("%(count)d paciente para remarcar", "%(count)d pacientes para remarcar", people) % {
        "count": people
    }
    return {
        "rows": [
            {
                "title": title,
                "detail": gettext("O primeiro era %(day)s, às %(time)s")
                % {"day": day_text(day).lower(), "time": _clock(first.starts_at, zone)},
                "icon": "calendar",
                "tone": "warning",
                "action": {
                    "label": gettext("Remarcar"),
                    "url": reverse("med_scheduling:to-reschedule", args=(organization_id,)),
                    "subject": title,
                },
            }
        ]
    }


def open_slot_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The first free time of today somebody on the waitlist wants."""
    slot = _service().open_slot(actor=actor, date=_today(actor))
    if slot is None:
        return None
    title = gettext("Vaga aberta hoje às %(time)s") % {"time": _clock(slot.starts_at, _zone(actor))}
    return {
        "rows": [
            {
                "title": title,
                "detail": ngettext(
                    "%(count)d pessoa na lista de espera quer esse horário",
                    "%(count)d pessoas na lista de espera querem esse horário",
                    slot.waiting,
                )
                % {"count": slot.waiting},
                "icon": "calendar",
                "tone": "brand",
                "action": {
                    "label": gettext("Oferecer"),
                    "url": reverse("med_scheduling:waitlist", args=(organization_id,)),
                    "subject": title,
                },
            }
        ]
    }


# ------------------------------------------------------------------------------- the month


def month_context(*, request: Any, actor: Any, organization_id: Any) -> Any:
    """Appointments and absences of the month so far, against the same days of the month before."""
    from skeleton.system.slots import Highlight

    today = _today(actor)
    start = today.replace(day=1)
    before_end = start - timedelta(days=1)
    before = before_end.replace(day=1)
    service = _service()
    current = service.period_counts(actor=actor, start_date=start, end_date=today)
    previous = service.period_counts(actor=actor, start_date=before, end_date=min(before + (today - start), before_end))
    detail = ""
    if previous.booked:
        change = round((current.booked - previous.booked) * 100 / previous.booked)
        if change > 0:
            detail = gettext("%(change)d%% acima do mesmo período do mês anterior") % {"change": change}
        elif change < 0:
            detail = gettext("%(change)d%% abaixo do mesmo período do mês anterior") % {"change": -change}
        else:
            detail = gettext("Igual ao mesmo período do mês anterior")

    def missed(counts: Any) -> int:
        ended = counts.completed + counts.no_show
        return round(counts.no_show * 100 / ended) if ended else 0

    absences = ""
    if previous.completed + previous.no_show:
        absences = gettext("Eram %(rate)d%% no mesmo período do mês anterior") % {"rate": missed(previous)}
    return (
        Highlight(label=gettext("Consultas"), value=current.booked, detail=detail),
        Highlight(label=gettext("Faltas"), value=f"{missed(current)}%", detail=absences),
    )


# ------------------------------------------------------------------------------- registration


def register_menu() -> None:
    from skeleton.system.navigation_visibility import register_navigation_visibility

    register_navigation_visibility("med_scheduling", menu_visible)


def register_home() -> None:
    from skeleton.system.dashboard_widgets import DashboardWidget, register_dashboard_widget, register_home_heading
    from skeleton.system.slots import SlotContribution, contribute

    register_home_heading("med_scheduling", heading, order=10)
    for name, label, region, order, visible, context, template in (
        ("now", gettext_lazy("Agora"), "now", 10, now_visible, now_context, "home_now"),
        ("my_day", gettext_lazy("Meu dia"), "main", 10, attends, my_day_context, "home_rows"),
        ("clinic_today", gettext_lazy("Hoje na clínica"), "main", 40, manages, clinic_today_context, "home_clinic"),
        ("tomorrow", gettext_lazy("Amanhã"), "side", 20, attends, tomorrow_context, "home_rows"),
        (
            "first_free",
            gettext_lazy("Primeiro horário livre"),
            "side",
            30,
            front_desk,
            first_free_context,
            "home_rows",
        ),
    ):
        register_dashboard_widget(
            DashboardWidget(
                name=f"med_scheduling.{name}",
                owner_app="med_scheduling",
                label=label,
                template=f"med_scheduling/widgets/{template}.html",
                context=context,
                region=region,
                order=order,
                visible=visible,
                frame=name not in TABLE_BOXES,
            )
        )
    for name, label, order, context in (
        ("home_confirm", gettext_lazy("Confirmar amanhã"), 200, confirm_context),
        ("home_reschedule", gettext_lazy("Remarcar"), 210, reschedule_context),
        ("home_open_slot", gettext_lazy("Vaga aberta"), 230, open_slot_context),
    ):
        contribute(
            SlotContribution(
                slot="med_patients.home_pending",
                name=f"med_scheduling.{name}",
                owner_app="med_scheduling",
                label=label,
                order=order,
                visible=front_desk,
                context=context,
                template=ROWS_TEMPLATE,
            )
        )
    contribute(
        SlotContribution(
            slot="med_patients.home_month",
            name="med_scheduling.home_month",
            owner_app="med_scheduling",
            label=gettext_lazy("Consultas do mês"),
            order=10,
            visible=manages,
            context=month_context,
        )
    )
