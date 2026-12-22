"""Pages of the scheduling app: every read and write goes through SchedulingService (and PatientService).

Hours and the current day are the ones of the practice's clock: every page runs with the practice's
time zone active (``practice_page``), whatever the reader's own. A schedule or appointment the actor
cannot read answers 404; a patient the actor cannot read shows as "Paciente não disponível" with its
code only.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone as dj_timezone
from django.utils.formats import date_format
from django.utils.http import urlencode
from django.utils.translation import gettext, gettext_noop, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from applications.med_patients.service_api import PatientService, clinic_page
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.confirm import Confirmation, confirmation_step

from . import forms as scheduling_forms
from .interface_slots import APPOINTMENT_ACTIONS, contribution_of, page_code
from .service_api import (
    ARRIVED_ELSEWHERE,
    CHECK_IN_UNDO_MINUTES,
    WARNINGS,
    AvailabilityRuleInput,
    DayWindowInput,
    ScheduleTypeInput,
    SchedulingService,
)
from .transitions import LIVE, actions_from

TRANSITION_LABELS = {
    "confirm": gettext("Confirmar"),
    "check_in": gettext("Registrar chegada"),
    "start": gettext("Iniciar atendimento"),
    "complete": gettext("Concluir"),
    "mark_no_show": gettext("Marcar falta"),
}
# What each transition says when it is done (#160).
TRANSITION_DONE = {
    "confirm": gettext("Consulta confirmada."),
    "check_in": gettext("Chegada registrada."),
    "start": gettext("Atendimento iniciado."),
    "complete": gettext("Consulta concluída."),
    "mark_no_show": gettext("Falta registrada."),
}
# The icon of each transition (#144): a suite concept, or a core action icon drawn by name.
TRANSITION_ICONS = {
    "confirm": ("", "check"),
    "check_in": ("arrival", ""),
    "start": ("encounter", ""),
    "complete": ("", "check-circle"),
    "mark_no_show": ("no_show", ""),
}
# Transitions that end the appointment: they ask first (#119); the others stay one click.
FINAL_TRANSITIONS = {
    "complete": (
        gettext("Concluir a consulta"),
        gettext("A consulta passa a concluída e sai da fila. A situação não volta atrás."),
    ),
    "mark_no_show": (
        gettext("Marcar falta"),
        gettext("A consulta fica registrada como falta do paciente e o horário não volta para a agenda."),
    ),
}
WALK_IN = "walk_in"
# The field of the booking page each refusal of the service is about.
BOOKING_FIELDS = {
    "slot_unavailable": "slot",
    "mode_mismatch": "slot",
    "session_full": "slot",
    "room_unavailable": "slot",
    "type_not_allowed": "appointment_type",
}


def confirmation_page(
    request: HttpRequest, confirmation: Confirmation, *, error: Any = "", status: int = 200
) -> HttpResponse:
    """The confirmation page of an action, again, with the reason it was refused (#119).

    The core's ``confirmation_step`` shows it on GET; a POST refused by the service (revision, state)
    shows it once more with the message, from the same ``Confirmation`` and the same template.
    """
    return render(
        request,
        confirmation.template,
        {
            "title": confirmation.title,
            "message": confirmation.message,
            "submit_label": confirmation.submit_label,
            "cancel_url": confirmation.cancel_url,
            "subject_label": confirmation.subject,
            "eyebrow": confirmation.eyebrow,
            # A list goes back as one input per item, as the core does (the warnings confirmed, #205).
            "hidden": [
                (name, item)
                for name, value in sorted(confirmation.hidden.items())
                for item in (value if isinstance(value, list | tuple) else (value,))
            ],
            "reason_label": confirmation.reason_label,
            "reason_required": confirmation.reason_required,
            # What changes and does not come back, in the core's amber box (#1279, Core 07 of #320).
            "consequences": confirmation.consequences,
            "error": error,
            **confirmation.context,
        },
        status=status,
    )


def _service() -> SchedulingService:
    return SchedulingService()


def conflict_text(error: Conflict, *, stale: str | None = None) -> str:
    """The message of a conflict; ``stale`` names what changed when it was not an appointment."""
    if error.code == "stale_revision" and stale:
        return stale
    if error.code in ("plan_conflicts", "plan_changed", "undo_expired"):
        # The service says which appointments, or which day, hold the change; or how long the undo lasts.
        return str(error.detail)
    texts = {
        "stale_revision": gettext("A consulta mudou desde que a página abriu. Atualize a página e tente de novo."),
        "slot_unavailable": gettext("O horário não está livre."),
        "type_not_allowed": gettext("Esta agenda não atende este tipo de atendimento neste período ou neste modo."),
        "mode_mismatch": gettext(
            "O período escolhido atende de outro modo: com hora marcada escolha um horário; "
            "na ordem de chegada escolha o período."
        ),
        "session_full": gettext(
            "O período de ordem de chegada está lotado. Para incluir o paciente mesmo assim, marque “Encaixe”."
        ),
        "room_unavailable": gettext("A sala já está ocupada neste horário."),
        "invalid_transition": gettext("Esta mudança não é permitida na situação atual."),
        "patient_inactive": gettext("O paciente não está ativo."),
        "not_today": gettext("A chegada só é registrada no dia da consulta."),
        "processing_restricted": gettext("O tratamento dos dados deste paciente está restrito."),
        "already_set_up": gettext("A agenda já foi configurada nesta organização."),
        "integrity_conflict": gettext("Já existe um registro com esses dados."),
    }
    return texts.get(error.code, gettext("A operação conflita com o estado atual."))


def _schedule_changed() -> str:
    return gettext("A agenda mudou desde que a página abriu. Confira como ela ficou e salve de novo.")


def _messages_of(error: InvalidInput) -> str:
    return " ".join(text for texts in error.errors.values() for text in texts)


def _revision(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("revision", ""))
    except ValueError:
        return 0


def _key(request: HttpRequest) -> str:
    return (request.POST.get("idempotency_key") or "")[:150] or uuid.uuid4().hex


def _uuid_or_404(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise Http404 from None


def _uuid_or_none(value: str) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _practice_or_none(request: HttpRequest) -> Any:
    """The practice the actor reads, read once per request (every write to it ends in a redirect)."""
    if not hasattr(request, "_med_scheduling_practice"):
        try:
            practice = _service().practice(actor=request.user)
        except (NotFound, Forbidden):
            practice = None
        request._med_scheduling_practice = practice
    return request._med_scheduling_practice


def practice_page(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """A tenant page on the clinic's clock (``clinic_page`` of the patients app, #217).

    The date filters of the templates and ``localdate()`` follow the active time zone. A practice
    has one clock, and the hours typed in the forms are read on it, so the page activates the
    practice's zone (this app's provider of the clinic's zone), whatever the reader's own; with no
    practice readable, the organization's default and then the instance's, as every page of the
    suite.
    """
    return clinic_page()(view)


def _day_param(request: HttpRequest, name: str = "date") -> date:
    value = request.GET.get(name)
    if not value:
        return dj_timezone.localdate()
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Http404 from None


def _patient_names(request: HttpRequest, patient_ids: list[UUID]) -> dict[UUID, Any]:
    """The patients of a page the actor reads, by id: one read for every 200 of them."""
    ids = tuple(dict.fromkeys(patient_ids))
    found: dict[UUID, Any] = {}
    for first in range(0, len(ids), 200):
        try:
            items = PatientService().summaries(actor=request.user, patient_ids=ids[first : first + 200])
        except (Forbidden, NotFound):
            return {}
        found.update((item.sysid, item) for item in items)
    return found


def _context(request: HttpRequest, organization_id: UUID, section: str, **values: Any) -> dict[str, Any]:
    return {"organization_id": organization_id, "section": section, **values}


def _kind_names(request: HttpRequest) -> dict[UUID, str]:
    """The name of each kind of appointment, read once per page (inactive kinds keep theirs).

    The kind is shown by its name only (#317): colour on the agenda's screens is the state.
    """
    try:
        kinds = _service().appointment_types(actor=request.user, active_only=False)
    except (Forbidden, NotFound):
        return {}
    return {kind.sysid: kind.name for kind in kinds}


def _active_kinds(request: HttpRequest) -> tuple[Any, ...]:
    try:
        return _service().appointment_types(actor=request.user)
    except (Forbidden, NotFound):
        return ()


def _all_kinds(request: HttpRequest) -> tuple[Any, ...]:
    """Every kind of the practice, the inactive ones too: a period may still list one."""
    try:
        return _service().appointment_types(actor=request.user, active_only=False)
    except (Forbidden, NotFound):
        return ()


def _kinds_of(request: HttpRequest, schedule_id: UUID, kinds: tuple[Any, ...]) -> list[dict[str, Any]]:
    """The kinds a schedule takes, by name: the kind, how the schedule takes it and the duration there."""
    by_id = {kind.sysid: kind for kind in kinds}
    taken = _service().schedule_types(actor=request.user, schedule_id=schedule_id)
    return [
        {"kind": by_id[item.appointment_type_id], "taken": item, "minutes": item.duration_minutes}
        for item in taken
        if item.appointment_type_id in by_id
    ]


def _with_patients(
    request: HttpRequest,
    rows: Any,
    zone: ZoneInfo,
    names: dict[UUID, Any] | None = None,
    kind_names: dict[UUID, str] | None = None,
) -> list[dict[str, Any]]:
    """The items of a list of appointments.

    ``names`` are the patients already read for the page; without them the ones of the rows are read.
    ``kind_names`` (from ``_kind_names``, read once per page) write the kind by its name.
    """
    rows = list(rows)
    if names is None:
        names = _patient_names(request, [row.patient_id for row in rows])
    kind_names = kind_names or {}
    return [
        {
            "row": row,
            "patient": names.get(row.patient_id),
            "local": row.starts_at.astimezone(zone),
            "kind": kind_names.get(row.appointment_type_id, ""),
        }
        for row in rows
    ]


def _timed(rows: Any) -> list[Any]:
    """The appointments with a time of their own: the walk-in ones are shown in their sessions."""
    return [row for row in rows if row.mode != WALK_IN]


def _span(start: datetime, end: datetime, zone: ZoneInfo) -> str:
    """The hours of a period on the practice's clock; a period that ends at midnight ends at 24:00."""
    first, last = start.astimezone(zone), end.astimezone(zone)
    closing = "24:00" if (last.hour, last.minute) == (0, 0) and last.date() > first.date() else f"{last:%H:%M}"
    return f"{first:%H:%M}–{closing}"


def _occupancy(capacity: int | None, taken: int, planned: int, open_minutes: int) -> str:
    """How much of a walk-in period is taken, in the words every page uses."""
    if capacity is not None:
        return ngettext("%(taken)d de %(capacity)d vaga", "%(taken)d de %(capacity)d vagas", capacity) % {
            "taken": taken,
            "capacity": capacity,
        }
    return ngettext(
        "%(taken)d paciente · %(planned)d de %(open)d min",
        "%(taken)d pacientes · %(planned)d de %(open)d min",
        taken,
    ) % {"taken": taken, "planned": planned, "open": open_minutes}


def _session_cards(
    sessions: Any,
    schedule: Any,
    organization_id: UUID,
    zone: ZoneInfo,
    names: dict[UUID, Any],
    kind_names: dict[UUID, str],
) -> list[dict[str, Any]]:
    """The walk-in sessions of a schedule for a page: hours, occupancy and the groups of the queue.

    ``arrive_url`` opens the booking page on the session with the arrival ticked ("Chegou agora"),
    for whoever writes the schedule, while the period of today has not ended.
    """
    today, now = dj_timezone.localdate(), dj_timezone.now()

    def items(entries: Any) -> list[dict[str, Any]]:
        return [
            {
                "entry": entry,
                "row": entry.appointment,
                "patient": names.get(entry.appointment.patient_id),
                "kind": kind_names.get(entry.appointment.appointment_type_id, ""),
                "arrived": entry.arrived_at.astimezone(zone) if entry.arrived_at else None,
            }
            for entry in entries
        ]

    cards = []
    for session in sessions:
        arrive_url = ""
        if schedule.writable and session.day == today and session.ends_at > now:
            arrive_url = "{}?{}".format(
                reverse("med_scheduling:book", args=(organization_id,)),
                urlencode(
                    {
                        "schedule": schedule.sysid,
                        "day": session.day.isoformat(),
                        "slot": scheduling_forms.BookForm.walk_in_value(session.starts_at),
                        "arrived": "on",
                    }
                ),
            )
        cards.append(
            {
                "session": session,
                "schedule": schedule,
                "id": f"{schedule.sysid.hex}-{session.starts_at.astimezone(zone):%Y%m%d%H%M}",
                "empty": not (session.waiting or session.expected or session.in_progress or session.finished),
                "day": session.day.isoformat(),
                "hours": _span(session.starts_at, session.ends_at, zone),
                "occupancy": _occupancy(session.capacity, session.taken, session.planned_minutes, session.open_minutes),
                "waiting": items(session.waiting),
                "expected": items(session.expected),
                "in_progress": items(session.in_progress),
                "finished": items(session.finished),
                "arrive_url": arrive_url,
                # The arrival is registered only on the day of the session (#205).
                "today": session.day == today,
            }
        )
    return cards


def _after(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Where a change of an appointment goes back to: the page that posted it says so (``next``)."""
    target = request.POST.get("next", "")
    if target == "reception":
        return redirect("med_scheduling:reception", organization_id)
    if target == "queue":
        try:
            schedule_id = UUID(request.POST.get("schedule", ""))
            day = date.fromisoformat(request.POST.get("day", ""))
        except ValueError:
            pass
        else:
            return redirect("med_scheduling:queue", organization_id, schedule_id, day.isoformat())
    return redirect("med_scheduling:appointment", organization_id, appointment_id)


def _day_change_url(organization_id: UUID, schedule: Any, day: date) -> str:
    """Where the periods of a day are changed; empty for who does not write the schedule, or for a day that is over."""
    if not schedule.writable or day < dj_timezone.localdate():
        return ""
    return "{}?{}".format(
        reverse("med_scheduling:day-exception", args=(organization_id, schedule.sysid)),
        urlencode({"date": day.isoformat()}),
    )


def _arrival_text(appointment: Any) -> str:
    if appointment.arrival_number is not None:
        return gettext("Chegada registrada: chegada nº %(number)d.") % {"number": appointment.arrival_number}
    return gettext("Chegada registrada.")


# ------------------------------------------------------------------------------------- agenda


SCOPES = ("mine", "all")


def _agenda_scope(request: HttpRequest, address: str, **query: str) -> dict[str, Any]:
    """Which schedules the day and the desk show (#208): "Minha agenda" for a professional with one.

    The person linked to the professional of a schedule opens on that schedule (``?agendas=mine``,
    the default for them); "Ver todas" (``?agendas=all``) shows every schedule the person already
    reads, so the choice never widens the access. Someone without a schedule of their own sees every
    schedule, with no choice to make, as before. ``ids`` is ``None`` for every schedule.
    """
    try:
        me = _service().my_professional(actor=request.user)
        readable = _service().schedules(actor=request.user) if me is not None else ()
    except (Forbidden, NotFound):
        me, readable = None, ()
    own = tuple(item.sysid for item in readable if me is not None and item.professional_id == me.sysid)
    if not own:
        return {"ids": None, "scope": "", "options": [], "query": {}}
    scope = request.GET.get("agendas", "")
    scope = scope if scope in SCOPES else "mine"
    options = []
    if len(readable) > len(own):
        for value, label in (("mine", gettext("Minha agenda")), ("all", gettext("Ver todas"))):
            options.append(
                {
                    "label": label,
                    "url": f"{address}?{urlencode({**query, 'agendas': value})}",
                    "current": scope == value,
                }
            )
    return {"ids": own if scope == "mine" else None, "scope": scope, "options": options, "query": {"agendas": scope}}


@practice_page
def home(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    if _practice_or_none(request) is None:
        return render(request, "med_scheduling/home.html", _context(request, organization_id, "day", practice=None))
    return redirect("med_scheduling:day", organization_id)


def _book_url(organization_id: UUID, schedule_id: UUID, day: date, slot: str) -> str:
    """The booking page opened on a schedule, a day and a choice of its slot picker (#130): a free time or a period."""
    return "{}?{}".format(
        reverse("med_scheduling:book", args=(organization_id,)),
        urlencode({"schedule": schedule_id, "day": day.isoformat(), "slot": slot}),
    )


def _free_items(organization_id: UUID, schedule: Any, day: date, free: Any, zone: ZoneInfo) -> list[dict[str, Any]]:
    """The free times of a schedule on a day; each opens the booking page on it for whoever writes the schedule.

    The service gives no free time that has passed, that a block takes or past the horizon of the
    schedule, so an ended period or a blocked day offers no link.
    """
    return [
        {
            "starts_at": slot.starts_at,
            "ends_at": slot.ends_at,
            "local": slot.starts_at.astimezone(zone),
            "url": _book_url(organization_id, schedule.sysid, day, slot.starts_at.isoformat())
            if schedule.writable
            else "",
        }
        for slot in free
    ]


def _block_url(organization_id: UUID, schedule: Any, day: date) -> str:
    """Where a day of a schedule is blocked (#138, #238): "Bloquear um dia" with the day filled; empty as for a change."""
    if not schedule.writable or day < dj_timezone.localdate():
        return ""
    return "{}?{}".format(
        reverse("med_scheduling:schedule-block", args=(organization_id, schedule.sysid)),
        urlencode({"date": day.isoformat()}),
    )


DAY_MINUTES = 24 * 60


def _local_minute(moment: datetime, day: date, zone: ZoneInfo) -> int:
    """The minute of ``day`` an instant falls on, on the practice's clock: 0 before the day, 1440 after it."""
    local = moment.astimezone(zone)
    if local.date() < day:
        return 0
    if local.date() > day:
        return DAY_MINUTES
    return local.hour * 60 + local.minute


def _day_items(
    request: HttpRequest,
    organization_id: UUID,
    agenda: Any,
    day: date,
    zone: ZoneInfo,
    names: dict[UUID, Any],
    kind_names: dict[UUID, str],
) -> list[dict[str, Any]]:
    """What a schedule shows on the board of a day, each with its bounds in minutes of the day.

    A period of booked time is a band behind its free times and appointments; a walk-in period is
    its session card, which books on it while it is open; a block shows over what it takes.
    """
    schedule, now = agenda.schedule, dj_timezone.now()
    start = datetime.combine(day, time(), tzinfo=zone)
    # The periods and the blocks came with the day, read for every schedule at once (#309).
    periods, blocks = agenda.periods, agenda.blocks

    def bounds(first: datetime, last: datetime) -> dict[str, int]:
        return {"start": _local_minute(first, day, zone), "end": _local_minute(last, day, zone)}

    items: list[dict[str, Any]] = []
    for period in periods:
        if period.mode != WALK_IN:
            items.append(
                {
                    "kind": "band",
                    **bounds(period.starts_at, period.ends_at),
                    "hours": _span(period.starts_at, period.ends_at, zone),
                    "ended": period.ends_at <= now,
                    "blocked": period.open_minutes <= 0,
                }
            )
    for card in _session_cards(agenda.sessions, schedule, organization_id, zone, names, kind_names):
        session = card["session"]
        open_now = schedule.writable and session.ends_at > now and session.open_minutes > 0
        slot = scheduling_forms.BookForm.walk_in_value(session.starts_at)
        items.append(
            {
                "kind": "session",
                **bounds(session.starts_at, session.ends_at),
                "card": card,
                "ended": session.ends_at <= now,
                "url": _book_url(organization_id, schedule.sysid, day, slot) if open_now else "",
            }
        )
    for item in _free_items(organization_id, schedule, day, agenda.free, zone):
        items.append({"kind": "free", **bounds(item["starts_at"], item["ends_at"]), "slot": item})
    timed = _with_patients(request, _timed(agenda.appointments), zone, names, kind_names)
    # A time of the grid an appointment covers without starting on it is taken, not gone (#209): the card of the
    # appointment says it and reaches to its end, so a 45-minute one at 10:00 holds 10:00 and 10:30 on the board.
    covers: dict[UUID, list[Any]] = {}
    for slot in agenda.taken:
        owner = next(
            (
                item["row"]
                for item in timed
                if item["row"].status in LIVE
                and item["row"].starts_at < slot.ends_at
                and slot.starts_at < item["row"].ends_at
            ),
            None,
        )
        if owner is not None:
            covers.setdefault(owner.sysid, []).append(slot)
    for item in timed:
        row = item["row"]
        taken = covers.get(row.sysid, [])
        end = max([row.ends_at, *(slot.ends_at for slot in taken)])
        items.append(
            {
                "kind": "appointment",
                **bounds(row.starts_at, end),
                "item": item,
                "covers": [slot.starts_at.astimezone(zone) for slot in taken],
            }
        )
    for block in blocks:
        items.append(
            {
                "kind": "block",
                **bounds(block.starts_at, block.ends_at),
                "block": block,
                "limits": _span(max(block.starts_at, start), min(block.ends_at, start + timedelta(days=1)), zone).split(
                    "–"
                ),
            }
        )
    return items


@practice_page
def day_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The day (Core 02 of design/, #320): a card per schedule with its occupation, appointments and free times.

    Each card merges visits, sessions, blocks and free times in chronological order. The
    occupation is the booked appointments against what the day still offers, in a ``<meter>``.
    """
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    day = _day_param(request)
    today = dj_timezone.localdate()
    address = reverse("med_scheduling:day", args=(organization_id,))
    scope = _agenda_scope(request, address, date=day.isoformat())
    try:
        agendas = _service().day(actor=request.user, date=day, schedule_ids=scope["ids"])
    except (Forbidden, NotFound):
        agendas = ()
    zone = ZoneInfo(practice.timezone)
    kind_names = _kind_names(request)
    professionals = _professionals_of(request)
    names = _patient_names(request, [row.patient_id for agenda in agendas for row in agenda.appointments])
    columns = []
    for agenda in agendas:
        items = sorted(
            _day_items(request, organization_id, agenda, day, zone, names, kind_names),
            key=lambda entry: (entry["start"], entry["end"]),
        )
        appointments = [entry for entry in items if entry["kind"] == "appointment"]
        live = [entry for entry in appointments if entry["item"]["row"].status != "cancelled"]
        free = [entry["slot"] for entry in items if entry["kind"] == "free"]
        schedule = agenda.schedule
        professional = professionals.get(schedule.professional_id) if schedule.professional_id else None
        detail = [professional.specialty if professional else "", _room_name(request, schedule.room_id)]
        booked = sum(1 for entry in live if entry["item"]["row"].status != "no_show")
        columns.append(
            {
                "schedule": schedule,
                "detail": " · ".join(part for part in detail if part),
                "timeline": [entry for entry in items if entry["kind"] != "band"],
                "count": len(live),
                "free": free,
                "occupation": {"value": booked, "max": booked + len(free)},
                "change_url": _day_change_url(organization_id, schedule, day),
                "block_url": _block_url(organization_id, schedule, day),
            }
        )

    def moved(to: date) -> str:
        return f"?{urlencode({'date': to.isoformat(), **scope['query']})}"

    return render(
        request,
        "med_scheduling/day.html",
        _context(
            request,
            organization_id,
            "day",
            day=day,
            previous=moved(day - timedelta(days=1)),
            following=moved(day + timedelta(days=1)),
            today_url=moved(today) if day != today else "",
            scope=scope,
            columns=columns,
            practice=practice,
        ),
    )


@practice_page
def week_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    practice = _practice_or_none(request)
    try:
        schedule = _service().schedule(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    start = _day_param(request, "start")
    start = start - timedelta(days=start.weekday())
    zone = ZoneInfo(practice.timezone)
    kind_names = _kind_names(request)
    changed = {
        item.date
        for item in _service().day_exceptions(
            actor=request.user, schedule_id=schedule_id, start_date=start, end_date=start + timedelta(days=6)
        )
    }
    # The seven days in one read, and the patients of all of them in one more (#309).
    week = {
        agenda.day: agenda
        for agenda in _service().days(
            actor=request.user, start_date=start, end_date=start + timedelta(days=6), schedule_ids=(schedule.sysid,)
        )
    }
    names = _patient_names(
        request, [row.patient_id for agenda in week.values() if agenda for row in agenda.appointments]
    )
    rows = []
    for offset in range(7):
        day = start + timedelta(days=offset)
        agenda = week.get(day)
        found = agenda.appointments if agenda else ()
        rows.append(
            {
                "day": day,
                "appointments": _with_patients(request, _timed(found), zone, names, kind_names),
                "sessions": _session_cards(
                    agenda.sessions if agenda else (), schedule, organization_id, zone, names, kind_names
                ),
                # Each free time opens the booking on it, as on the board of the day (#135).
                "free": _free_items(organization_id, schedule, day, agenda.free if agenda else (), zone),
                "changed": day in changed,
                "change_url": _day_change_url(organization_id, schedule, day),
            }
        )
    return render(
        request,
        "med_scheduling/week.html",
        _context(
            request,
            organization_id,
            "day",
            schedule=schedule,
            rows=rows,
            previous=start - timedelta(days=7),
            following=start + timedelta(days=7),
        ),
    )


# What a warning of the booking or of the arrival offers to do anyway (#205).
WARNING_SUBMIT = {
    "past_time": gettext_noop("Marcar mesmo assim"),
    "fit_in_overlap": gettext_noop("Encaixar mesmo assim"),
    "arrived_elsewhere": gettext_noop("Registrar a chegada mesmo assim"),
}
FIT_IN_LABEL = gettext_noop("Marcar encaixe às %(time)s")


def _acknowledged(request: HttpRequest) -> tuple[str, ...]:
    """The warnings the person already confirmed on this page (#205), the known ones only."""
    return tuple(code for code in dict.fromkeys(request.POST.getlist("acknowledged")) if code in WARNINGS)


# What the submit button of the slot picker says for the choice made (#130): booking and rescheduling.
BOOK_LABELS = (gettext_noop("Marcar consulta às %(time)s"), gettext_noop("Marcar consulta no período %(hours)s"))
MOVE_LABELS = (gettext_noop("Remarcar para %(time)s"), gettext_noop("Remarcar para o período %(hours)s"))


def _booking_plan(
    periods: Any,
    slots: Any,
    item: dict[str, Any],
    zone: ZoneInfo,
    picked: str,
    labels: tuple[str, str] = BOOK_LABELS,
) -> list[dict[str, Any]]:
    """The periods of a day as the booking page (and the reschedule) offers them.

    A period of booked time offers its free times; a walk-in period offers itself (``value``, in
    the same group of choices). ``note`` says what keeps the kind out of the period, or what the
    choice takes (a full period only takes a fit-in). ``picked`` is the choice the page came with.
    ``submit`` is what the button says once the choice is made (``labels``: a time, a period).
    """
    kind, taken = item["kind"], item["taken"]
    # The choice the page came with, by its instant: an address may carry it in any offset.
    picked_at, picked_mode = _slot_value(picked or "")
    now = dj_timezone.now()
    result = []
    for period in periods:
        walk_in = period.mode == WALK_IN
        listed = not period.appointment_type_ids or kind.sysid in period.appointment_type_ids
        free = [
            {
                "value": slot.starts_at.isoformat(),
                "local": slot.starts_at.astimezone(zone),
                # The accessible name: the hour at the practice, not the UTC instant of the value (#217).
                "label": f"{slot.starts_at.astimezone(zone):%H:%M}",
                "picked": picked_mode == "booked" and slot.starts_at == picked_at,
                "submit": gettext(labels[0]) % {"time": f"{slot.starts_at.astimezone(zone):%H:%M}"},
            }
            for slot in slots
            if not walk_in and period.starts_at <= slot.starts_at < period.ends_at
        ]
        offer, note = walk_in, ""
        if period.ends_at <= now:
            offer, note = False, gettext("Este período já terminou.")
        elif period.open_minutes <= 0:
            offer, note = False, gettext("O período está bloqueado.")
        elif not (taken.allow_walk_in if walk_in else taken.allow_booked):
            offer = False
            text = (
                gettext("A agenda não atende %(kind)s por ordem de chegada.")
                if walk_in
                else gettext("A agenda não atende %(kind)s com hora marcada.")
            )
            note = text % {"kind": kind.name}
        elif not listed:
            note = gettext("Este período não atende %(kind)s: só como encaixe.") % {"kind": kind.name}
        elif walk_in and period.is_full:
            note = gettext("Período lotado. Para incluir o paciente mesmo assim, marque “Encaixe”.")
        elif not walk_in and not free:
            note = gettext("Nenhum horário livre neste período para esta duração.")
        value = scheduling_forms.BookForm.walk_in_value(period.starts_at) if walk_in else ""
        if walk_in:
            occupancy = _occupancy(period.capacity, period.taken, period.planned_minutes, period.open_minutes)
        else:
            occupancy = ngettext("%(count)d consulta marcada", "%(count)d consultas marcadas", period.taken) % {
                "count": period.taken
            }
        hours = f"{scheduling_forms.clock(period.start_minute)}–{scheduling_forms.clock(period.end_minute)}"
        result.append(
            {
                "hours": hours,
                "submit": gettext(labels[1]) % {"hours": hours},
                "mode": period.mode,
                "walk_in": walk_in,
                "full": walk_in and period.is_full,
                "occupancy": occupancy,
                "offer": offer,
                "value": value,
                "picked": walk_in and picked_mode == WALK_IN and period.starts_at == picked_at,
                "slots": free,
                "note": note,
            }
        )
    return result


def _picked_submit(plan: list[dict[str, Any]], fallback: str) -> str:
    """What the submit button says for the choice the page came with; ``fallback`` without one."""
    for period in plan:
        if period["picked"]:
            return period["submit"]
        for slot in period["slots"]:
            if slot["picked"]:
                return slot["submit"]
    return fallback


def _asked_slot(values: dict[str, Any], zone: ZoneInfo) -> tuple[datetime | None, str]:
    """The instant and the mode the booking page asked for: a fit-in with a time, a walk-in period or a free time."""
    if values["fit_in"] and values["fit_in_time"]:
        return datetime.combine(values["day"], values["fit_in_time"], tzinfo=zone), "booked"
    return _slot_value(values["slot"])


def _slot_value(slot: str) -> tuple[datetime | None, str]:
    """The instant and the mode of a choice of the slot picker: a free time, or a walk-in period."""
    prefix = scheduling_forms.BookForm.WALK_IN_PREFIX
    mode = "booked"
    if slot.startswith(prefix):
        slot, mode = slot[len(prefix) :], WALK_IN
    try:
        starts_at = datetime.fromisoformat(slot) if slot else None
    except ValueError:
        starts_at = None
    if starts_at is not None and starts_at.tzinfo is None:
        starts_at = None
    return starts_at, mode


def _register_url(organization_id: UUID, carried: dict[str, str]) -> str:
    """ "Cadastrar paciente": the patients app's new patient page, back to this booking with what it carries.

    The patients app takes ``next`` only as a local path of the booking page and adds
    ``patient=<sysid>`` to it; nothing personal goes in the address.
    """
    try:
        create = reverse("med_patients:create", args=(organization_id,))
    except NoReverseMatch:
        return ""
    back = reverse("med_scheduling:book", args=(organization_id,))
    if carried:
        back = f"{back}?{urlencode(carried)}"
    return f"{create}?{urlencode({'next': back})}"


def _open_days(request: HttpRequest, schedule_id: UUID, day: date, today: date) -> set[date]:
    """The days around ``day`` the schedule works (a period in the grid or in a changed day), #206.

    Two months ahead and, back to today, two months behind: what "Próximo dia" and "Dia anterior" reach.
    """
    from .service_api import MAX_SLOT_DAYS

    span = timedelta(days=MAX_SLOT_DAYS - 1)
    ranges = [(day + timedelta(days=1), day + span)]
    if day > today:
        ranges.append((max(today, day - span), day - timedelta(days=1)))
    found: set[date] = set()
    for start, end in ranges:
        try:
            found |= {
                period.day
                for period in _service().day_plan(
                    actor=request.user, schedule_id=schedule_id, start_date=start, end_date=end
                )
            }
        except (InvalidInput, NotFound, Forbidden):
            continue
    return found


def _day_links(day: date, today: date, carried: dict[str, Any], open_days: set[date] | None = None) -> dict[str, str]:
    """The query of the slot picker on the day before (never before today) and the day after.

    With ``open_days`` (#206) both skip the days the schedule does not work: "Próximo dia" goes to
    the next one (or the day after, when none is near) and "Dia anterior" only to one from today on.
    """
    from .plan import nearest_open_day

    kept = {name: value for name, value in carried.items() if value not in ("", None)}
    following = day + timedelta(days=1)
    previous = day - timedelta(days=1) if day > today else None
    if open_days is not None:
        following = nearest_open_day(open_days, day) or following
        previous = nearest_open_day(open_days, day, forward=False, floor=today)
    links = {"following": "?" + urlencode({**kept, "day": following.isoformat()})}
    if previous is not None:
        links["previous"] = "?" + urlencode({**kept, "day": previous.isoformat()})
    return links


def _coverage_label(item: Any) -> str:
    """How a health plan card is offered and shown (#207): insurer and plan, never the card number."""
    return " · ".join(part for part in (gettext("Convênio"), item.insurer_name, item.plan_name) if part)


def _booking_coverages(request: HttpRequest, patient: Any, data: Any, today: date) -> tuple[Any, ...]:
    """The patient's health plan cards valid on the day the booking asks (#207), read by the service."""
    from django import forms
    from django.core.exceptions import ValidationError

    if patient is None:
        return ()
    try:
        day = forms.DateField().clean((data or {}).get("day") or "") or today
    except ValidationError:
        day = today
    try:
        return _service().booking_coverages(actor=request.user, patient_id=patient.sysid, day=day)
    except (NotFound, Forbidden, InvalidInput):
        return ()


def _schedules_taking(request: HttpRequest, schedules: list[Any], kind_id: str, kinds: tuple[Any, ...]) -> list[Any]:
    """The schedules of the list, in its order, that take the kind (``kind_id``, as the page sends it)."""
    return [
        schedule
        for schedule in schedules
        if any(str(item["kind"].sysid) == kind_id for item in _kinds_of(request, schedule.sysid, kinds))
    ]


def _not_taken_text(kinds: tuple[Any, ...], kind_id: str, taking: list[Any]) -> str:
    """What the booking from the waitlist says when the schedule chosen does not take the kind of the entry."""
    name = next((kind.name for kind in kinds if str(kind.sysid) == kind_id), "")
    if not taking:
        return gettext("Nenhuma agenda em que você marca atende %(kind)s.") % {"kind": name}
    return gettext("Esta agenda não atende %(kind)s. Atende: %(schedules)s.") % {
        "kind": name,
        "schedules": ", ".join(schedule.name for schedule in taking),
    }


def _book_missing(request: HttpRequest, organization_id: UUID, practice: Any, *, schedules: bool) -> HttpResponse:
    """Booking without a schedule the person books in, or without a kind to book (#242): what is missing.

    Never a form of empty choices. Who sets the clinic up is sent to the assistant, who configures
    the practice to its configuration; the others are told whom to ask.
    """
    if _manages_access(request):
        url = reverse("med_patients:clinic_setup", args=(organization_id,))
        label = gettext("Continuar a configuração da clínica")
    elif practice.writable:
        name = "med_scheduling:settings-types" if schedules else "med_scheduling:settings-schedules"
        url, label = reverse(name, args=(organization_id,)), gettext("Configurar a agenda")
    else:
        url, label = "", ""
    return render(
        request,
        "med_scheduling/book_missing.html",
        _context(request, organization_id, "book", schedules=schedules, action_url=url, action_label=label),
    )


@practice_page
def book_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    practice = _practice_or_none(request)
    if practice is None:
        raise Http404
    patient_id = request.GET.get("patient") or request.POST.get("patient") or ""
    entry_id = request.GET.get("entry") or request.POST.get("entry") or ""
    # From "Retornos a marcar" (#203): the request, read for who books in its schedule.
    return_id = request.GET.get("return_request") or request.POST.get("return_request") or ""
    asked_return = None
    if return_id:
        try:
            asked_return = _service().return_request(actor=request.user, request_id=_uuid_or_404(return_id))
        except (NotFound, Forbidden):
            raise Http404 from None
    patient = None
    if patient_id:
        try:
            patient = PatientService().summary(actor=request.user, patient_id=UUID(patient_id))
        except (NotFound, InvalidInput, ValueError):
            raise Http404 from None
    schedules = _service().schedules(actor=request.user)
    data = request.POST or (request.GET if request.GET.get("schedule") else None)
    asked = data if data is not None else request.GET
    # The kinds offered are the ones of the schedule in the form: the one asked for; from the waitlist,
    # the first that takes the kind of the entry (#204); or else the first of the list.
    writable = [item for item in schedules if item.writable]
    active = _active_kinds(request)
    if not writable or not active:
        return _book_missing(request, organization_id, practice, schedules=bool(writable))
    wanted = asked.get("appointment_type", "")
    # From the waitlist the kind is the one of the entry, carried apart in case the field comes empty.
    entry_kind = (wanted or asked.get("entry_kind", "")) if entry_id else ""
    schedule = next((item for item in writable if str(item.sysid) == asked.get("schedule")), None)
    if schedule is None and entry_kind:
        schedule = next(iter(_schedules_taking(request, writable, entry_kind, active)), None)
    schedule = schedule or (writable[0] if writable else None)
    every = _kinds_of(request, schedule.sysid, active) if schedule else []
    offered = every
    taking: list[Any] = []
    if entry_kind:
        # A schedule that does not take the kind of the entry says which ones do.
        offered = [item for item in offered if str(item["kind"].sysid) == entry_kind]
        if not offered:
            taking = _schedules_taking(request, writable, entry_kind, active)
    # The kinds on the page were the ones of ``types_of``: after the schedule changed, a kind the new
    # one does not take is no mistake of the person. The field comes back empty, without an error,
    # and the page only updates the form ("Trocar agenda" does the same, #204).
    changed = bool(schedule and asked.get("types_of") and asked.get("types_of") != str(schedule.sysid))
    dropped = changed and wanted not in {str(item["kind"].sysid) for item in offered}
    if dropped:
        wanted = ""
    refresh = (
        data is not None
        and request.method != "POST"
        and (dropped or asked.get("step") == "schedule" or bool(entry_kind and not offered))
    )
    first = offered[0] if offered else None
    if asked.get("slot", "").startswith(scheduling_forms.BookForm.WALK_IN_PREFIX):
        # The page came for a walk-in period: the kind suggested is one the schedule takes that way.
        first = next((item for item in offered if item["taken"].allow_walk_in), first)
    selected = next((item for item in offered if str(item["kind"].sysid) == wanted), None if dropped else first)
    suggested = selected["minutes"] if selected else None
    today = dj_timezone.localdate()
    # What the page carries while the patient is searched for: where it came from, never who or why.
    carried = {name: asked.get(name, "")[:80] for name in ("schedule", "day", "slot", "arrived") if asked.get(name)}
    initial: dict[str, Any] = {
        "schedule": str(schedule.sysid) if schedule else "",
        "day": today,
        "appointment_type": wanted,
        "duration": suggested,
        "suggested_duration": suggested,
    }
    if refresh:
        # Only the form follows the schedule: the day and a typed duration stay, and no time is shown yet.
        typed, before = (data.get(name, "").strip() for name in ("duration", "suggested_duration"))
        if typed and typed != before:
            initial["duration"] = typed
        if data.get("day"):
            initial["day"] = data["day"]
        data = None
    if data is not None:
        data = data.copy()
        # A page opened on a period ("Chegou agora") has the schedule and the day; the kind is the suggested one.
        if not data.get("appointment_type") and selected is not None:
            data["appointment_type"] = str(selected["kind"].sysid)
        if not data.get("day"):
            data["day"] = today.isoformat()
        # A duration nobody typed follows the kind: empty, or still the one the page had suggested.
        typed, before = (data.get(name, "").strip() for name in ("duration", "suggested_duration"))
        if not typed or (request.method != "POST" and typed == before):
            data["duration"] = "" if suggested is None else str(suggested)
        data["suggested_duration"] = "" if suggested is None else str(suggested)
    type_choices = [
        (
            str(item["kind"].sysid),
            gettext("%(name)s · %(minutes)s min") % {"name": item["kind"].name, "minutes": item["minutes"]},
        )
        for item in offered
    ]
    if dropped and type_choices:
        # Nothing chosen yet: the browser asks for a choice before "Ver horários" (the field is required).
        type_choices.insert(0, ("", gettext("Escolha o tipo de atendimento")))
    form = scheduling_forms.BookForm(data, schedules=schedules, type_choices=type_choices, initial=initial)
    # The ways to pay (#207): the kind's, or a health plan card of the patient valid on the day.
    coverages = _booking_coverages(request, patient, data, today)
    form.fields["coverage"].choices = [
        ("", scheduling_forms.payment_label(selected["kind"].payment_kind) if selected else gettext("Particular")),
        *((str(item.sysid), _coverage_label(item)) for item in coverages),
    ]
    if data is not None and "coverage" not in data:
        # Not chosen yet: the primary card comes chosen.
        data["coverage"] = next((str(item.sysid) for item in coverages if item.is_primary), "")
    # For the optional script: the duration of each kind offered, so it follows the kind as it is picked.
    form.fields["appointment_type"].widget.attrs["data-kind-durations"] = json.dumps(
        {str(item["kind"].sysid): item["minutes"] for item in offered}
    )
    plan: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None
    warning: dict[str, str] | None = None
    acknowledged: tuple[str, ...] = ()
    status = 200
    zone = ZoneInfo(practice.timezone)
    if data is not None and form.is_valid() and patient is not None:
        # A copy: an error added below takes its field out of cleaned_data, and the page still needs the value.
        values = dict(form.cleaned_data)
        schedule_id, type_id = UUID(values["schedule"]), UUID(values["appointment_type"])
        duration = values["duration"] or suggested
        picked = values["slot"]  # Kept apart: a field that gets an error leaves the cleaned values.
        chosen = {
            "kind": selected["kind"],
            "suggested": suggested,
            "minutes": duration,
            "day": values["day"],
            "today": values["day"] == today,
            "schedule_id": schedule_id,
        }
        if request.method == "POST":
            starts_at, mode = _asked_slot(values, zone)
            acknowledged = _acknowledged(request)
            if starts_at is None:
                form.add_error("slot", gettext("Escolha um horário, ou um período de ordem de chegada."))
                status = 400
            elif values["arrived"] and values["day"] != today:
                # On the day: the "arrived" box is drawn only on the day of the appointment (#158).
                form.add_error(
                    "day",
                    gettext("A chegada só é registrada no dia da consulta. Marque para hoje, ou desmarque a chegada."),
                )
                status = 400
            else:
                try:
                    with transaction.atomic():
                        if entry_id:
                            appointment = _service().book_from_waitlist(
                                actor=request.user,
                                entry_id=_uuid_or_404(entry_id),
                                schedule_id=schedule_id,
                                starts_at=starts_at,
                                expected_revision=_revision(request),
                                idempotency_key=_key(request),
                                duration_minutes=duration,
                                mode=mode,
                                acknowledged=acknowledged,
                                coverage_id=_uuid_or_none(values["coverage"]),
                            )
                        else:
                            appointment = _service().book(
                                actor=request.user,
                                schedule_id=schedule_id,
                                patient_id=patient.sysid,
                                appointment_type_id=type_id,
                                starts_at=starts_at,
                                duration_minutes=duration,
                                fit_in=values["fit_in"],
                                notes=values["notes"],
                                payment_kind=values["payment_kind"] or None,
                                idempotency_key=_key(request),
                                mode=mode,
                                modality=values["modality"] or None,
                                acknowledged=acknowledged,
                                coverage_id=_uuid_or_none(values["coverage"]),
                                return_request_id=asked_return.sysid if asked_return else None,
                            )
                        # A form sent twice finds the appointment as the first one left it.
                        if appointment.status in ("scheduled", "confirmed"):
                            if values["arrived"]:
                                appointment = _service().check_in(
                                    actor=request.user,
                                    appointment_id=appointment.sysid,
                                    expected_revision=appointment.revision,
                                    priority=values["priority"],
                                    acknowledged=acknowledged,
                                )
                            elif values["priority"]:
                                appointment = _service().set_priority(
                                    actor=request.user,
                                    appointment_id=appointment.sysid,
                                    priority=True,
                                    expected_revision=appointment.revision,
                                )
                except (Forbidden, NotFound):
                    raise Http404 from None
                except InvalidInput as error:
                    scheduling_forms.apply_service_errors(form, error, {"coverage_id": "coverage"})
                    status = 400
                except Conflict as error:
                    if error.code in WARNINGS:
                        # A likely mistake (#205): the page says it and books once it is confirmed.
                        warning = {
                            "code": error.code,
                            "text": str(error.detail),
                            "submit": gettext(WARNING_SUBMIT[error.code]),
                        }
                    else:
                        form.add_error(BOOKING_FIELDS.get(error.code), conflict_text(error))
                    status = 400
                else:
                    if not values["arrived"]:
                        messages.success(request, gettext("Consulta marcada."))
                        return redirect("med_scheduling:appointment", organization_id, appointment.sysid)
                    messages.success(
                        request, gettext("Consulta marcada. %(arrival)s") % {"arrival": _arrival_text(appointment)}
                    )
                    if appointment.mode == WALK_IN:
                        return redirect("med_scheduling:queue", organization_id, schedule_id, values["day"].isoformat())
                    return redirect("med_scheduling:reception", organization_id)
        found = _service().available_slots(
            actor=request.user,
            schedule_id=schedule_id,
            start_date=values["day"],
            end_date=values["day"],
            appointment_type_id=type_id,
            duration_minutes=duration,
        )
        periods = _service().day_plan(
            actor=request.user, schedule_id=schedule_id, start_date=values["day"], end_date=values["day"]
        )
        plan = _booking_plan(periods, found, selected, zone, picked)
        chosen["submit"] = chosen["slot_submit"] = _picked_submit(plan, gettext("Marcar consulta"))
        if values["fit_in"] and values["fit_in_time"]:
            # The time a fit-in is booked at is the one typed for it, whatever free time is picked (#205).
            chosen["submit"] = gettext(FIT_IN_LABEL) % {"time": f"{values['fit_in_time']:%H:%M}"}
        chosen["days"] = _day_links(
            values["day"],
            today,
            open_days=_open_days(request, schedule_id, values["day"], today),
            carried={
                "patient": patient.sysid,
                "entry": entry_id,
                "return_request": return_id,
                "revision": request.GET.get("revision") or request.POST.get("revision") or "",
                "schedule": schedule_id,
                "appointment_type": type_id,
                "duration": duration or "",
                "suggested_duration": "" if suggested is None else suggested,
            },
        )
    elif request.method == "POST":
        status = 400
    return render(
        request,
        "med_scheduling/book.html",
        _context(
            request,
            organization_id,
            "book",
            patient=patient,
            # #378: without a patient, the field of the patients app searches on the server as the person types.
            pick=None
            if patient
            else scheduling_forms.PatientPickForm(organization_id=organization_id, actor=request.user),
            form=form,
            chosen=chosen,
            schedule=schedule,
            # "No active kind" only when it is true (#204); a schedule that does not take the kind of
            # the waitlist entry says which schedules do.
            no_kinds=schedule is not None and not every,
            not_taken=_not_taken_text(active, entry_kind, taking) if entry_kind and not offered else "",
            entry_kind=entry_kind,
            dropped=dropped,
            warning=warning,
            acknowledged=acknowledged,
            coverages=coverages,
            # What the optional script writes on the button once a fit-in time is typed (#205).
            fit_in_label=gettext(FIT_IN_LABEL) % {"time": "{time}"},
            plan=plan,
            carried=carried,
            carry=urlencode(carried),
            register_url=_register_url(organization_id, carried),
            idempotency_key=_key(request),
            entry_id=entry_id,
            entry_revision=request.GET.get("revision") or request.POST.get("revision") or "",
            return_request=asked_return,
        ),
        status=status,
    )


# The records app's actions: where one is offered, the scheduling app's "Iniciar atendimento" is not
# (#131); "Continuar atendimento" is the same route once the draft exists (#199).
ATTEND_ACTIONS = ("med_records.attend", "med_records.resume")


def _drawn_actions(
    request: HttpRequest, organization_id: UUID, appointment_id: UUID, actions: Any
) -> list[dict[str, Any]]:
    """The actions of other apps as the screens draw them (#177): link, method, icon and whether enabled.

    ``actions`` come from ``SchedulingService.appointment_actions``: the slot's contributions the
    core shows the actor (the deprecated ``register_appointment_action`` contributes there too,
    #178). A contribution with a ``context`` runs it through the core (``resolve_slot``, once per
    request): refused or failed, the action is left out; ``False``, it is drawn disabled. The route
    gets ``organization_id`` and ``appointment_id``, as the core gives it; one that does not resolve
    leaves the action out.
    """
    from skeleton.web.slots import resolve_slot

    resolved: dict[str, Any] | None = None
    drawn = []
    for action in actions:
        contribution = contribution_of(action.code)
        enabled = True
        if contribution is not None and contribution.context is not None:
            if resolved is None:
                found = resolve_slot(request, APPOINTMENT_ACTIONS, appointment_id=appointment_id)
                resolved = {page_code(item.contribution): item for item in found}
            item = resolved.get(action.code)
            if item is None:
                continue
            enabled = item.enabled
        try:
            url = reverse(
                action.url_name, kwargs={"organization_id": organization_id, "appointment_id": appointment_id}
            )
        except NoReverseMatch:
            continue
        drawn.append(
            {
                "code": action.code,
                "label": action.label,
                "icon": action.icon,
                "url": url,
                "method": action.method,
                "enabled": enabled,
                "primary": False,
            }
        )
    return drawn


def _reschedule_day(request: HttpRequest, row: Any, zone: ZoneInfo) -> date:
    """The day the reschedule picker shows: the one asked for, or the appointment's (never before today).

    The day is read as the booking reads it (#206): the date picker's ``2026-12-08`` and the
    ``08/12/2026`` typed in the field are the same day.
    """
    from django import forms
    from django.core.exceptions import ValidationError

    today = dj_timezone.localdate()
    asked = (request.POST.get("day") or request.GET.get("day") or "").strip()
    try:
        day = forms.DateField().clean(asked) if asked else None
    except ValidationError:
        day = None
    return max(day or row.starts_at.astimezone(zone).date(), today)


def _reschedule_targets(request: HttpRequest, row: Any, kinds: tuple[Any, ...]) -> list[Any]:
    """The schedules an appointment may move to (#206): the ones the actor writes that take its kind.

    The appointment's own schedule comes first; the others by name.
    """
    writable = [item for item in _service().schedules(actor=request.user) if item.writable]
    taking = _schedules_taking(request, writable, str(row.appointment_type_id), kinds)
    return sorted(taking, key=lambda item: item.sysid != row.schedule_id)


def _target_schedule(request: HttpRequest, row: Any, targets: list[Any]) -> UUID:
    """The schedule the reschedule picker shows: the one asked for, when it is a target; or the appointment's."""
    asked = request.POST.get("schedule") or request.GET.get("schedule") or ""
    return next((item.sysid for item in targets if str(item.sysid) == asked), row.schedule_id)


def _reschedule_plan(
    request: HttpRequest, row: Any, day: date, zone: ZoneInfo, picked: str, schedule_id: UUID | None = None
) -> list[dict[str, Any]] | None:
    """The free times and walk-in periods of ``day`` in a schedule, for the appointment's kind and duration.

    The schedule is the appointment's, or ``schedule_id`` (another one it may move to, #206).
    ``None`` when the schedule does not take the kind (the appointment is moved by a new booking).
    """
    target = schedule_id or row.schedule_id
    offered = _kinds_of(request, target, _all_kinds(request))
    item = next((entry for entry in offered if entry["kind"].sysid == row.appointment_type_id), None)
    if item is None:
        return None
    try:
        found = _service().available_slots(
            actor=request.user,
            schedule_id=target,
            start_date=day,
            end_date=day,
            appointment_type_id=row.appointment_type_id,
            duration_minutes=row.duration_minutes or None,
        )
        periods = _service().day_plan(actor=request.user, schedule_id=target, start_date=day, end_date=day)
    except (InvalidInput, NotFound, Forbidden):
        return None
    return _booking_plan(periods, found, item, zone, picked, MOVE_LABELS)


def _waitlist_offer(
    request: HttpRequest, organization_id: UUID, row: Any, detail: Any, practice: Any, zone: ZoneInfo
) -> list[dict[str, Any]]:
    """Who waits for the time a cancellation opened (#206), each with "Marcar neste horário".

    Only for a cancelled appointment still ahead (not one moved by a reschedule), and only for who
    books from the waitlist: who manages the practice and writes the schedule. The entries are the
    ones of the kind, of this schedule or of none, whose dates and period hold the time.
    """
    if (
        row.status != "cancelled"
        or detail.cancel_reason == "rescheduled"
        or row.starts_at <= dj_timezone.now()
        or not detail.writable
        or practice is None
        or not practice.writable
    ):
        return []
    try:
        found = _service().waitlist_candidates(
            actor=request.user,
            schedule_id=row.schedule_id,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            appointment_type_id=row.appointment_type_id,
        )
    except (NotFound, Forbidden, InvalidInput):
        return []
    names = _patient_names(request, [entry.patient_id for entry in found])
    slot = scheduling_forms.BookForm.walk_in_value(row.starts_at) if row.mode == WALK_IN else row.starts_at.isoformat()
    base = reverse("med_scheduling:book", args=(organization_id,))
    offer = []
    for entry in found[:10]:
        patient = names.get(entry.patient_id)
        if patient is None:
            continue
        query = {
            "patient": entry.patient_id,
            "entry": entry.sysid,
            "revision": entry.revision,
            "appointment_type": entry.appointment_type_id,
            "schedule": row.schedule_id,
            "day": row.starts_at.astimezone(zone).date().isoformat(),
            "slot": slot,
        }
        offer.append({"entry": entry, "patient": patient, "url": f"{base}?{urlencode(query)}"})
    return offer


def _schedule_or_none(request: HttpRequest, schedule_id: UUID) -> Any:
    try:
        return _service().schedule(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        return None


def _professional_name(request: HttpRequest, professional_id: UUID | None) -> str:
    if professional_id is None:
        return ""
    try:
        return _service().professional(actor=request.user, professional_id=professional_id).display_name
    except (NotFound, Forbidden):
        return ""


def _appointment_coverage(request: HttpRequest, row: Any) -> str:
    """The health plan card an appointment is paid by (#207), read from the patients app; "" without one."""
    if row.coverage_id is None:
        return ""
    try:
        found = PatientService().coverages(actor=request.user, patient_id=row.patient_id)
    except (NotFound, Forbidden):
        found = ()
    item = next((item for item in found if item.sysid == row.coverage_id), None)
    return _coverage_label(item) if item is not None else gettext("Convênio (removido do cadastro do paciente)")


def _person_name(request: HttpRequest, user_id: UUID | None) -> str:
    """The name of a person of the organization (who confirmed, #205); empty when not known or not readable."""
    if user_id is None:
        return ""
    from skeleton.service_api.identity import IdentityService

    try:
        found = IdentityService().people(actor=request.user, user_ids=(user_id,))
    except (Forbidden, InvalidInput, NotFound):
        return ""
    return next((person.display_name for person in found), "")


def _room_name(request: HttpRequest, room_id: UUID | None) -> str:
    """The room of an appointment, inactive or not (#211): what was booked in a room keeps showing it."""
    if room_id is None:
        return ""
    try:
        rooms = _service().rooms(actor=request.user, active_only=False)
    except (NotFound, Forbidden):
        return ""
    return next((room.name for room in rooms if room.sysid == room_id), "")


@practice_page
def appointment_view(
    request: HttpRequest,
    organization_id: UUID,
    appointment_id: UUID,
    *,
    status: int = 200,
) -> HttpResponse:
    """One appointment: who, with whom, what and when; one main action; the rest under "Alterar" (#131).

    The actions of other apps ("Atender", "Receber": the slot ``med_scheduling.appointment_actions``
    and the legacy registry, #177) are forms sent by POST to their pages, or links when the
    contribution says ``get``. The main action (the only ``btn-primary``) is the first enabled one of
    them, or else the next step of the state.
    """
    practice = _practice_or_none(request)
    try:
        detail = _service().appointment(actor=request.user, appointment_id=appointment_id)
        actions = _service().appointment_actions(actor=request.user, appointment_id=appointment_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    row = detail.appointment
    if request.method == "GET" and status == 200:
        from skeleton.service_api.search import record_recent_access

        record_recent_access(actor=request.user, concept="med_scheduling.appointment", ref=row.sysid)
    patient = _patient_names(request, [row.patient_id]).get(row.patient_id)
    zone = ZoneInfo(practice.timezone if practice else "UTC")
    registered = _drawn_actions(request, organization_id, row.sysid, actions)
    attends = any(action["code"] in ATTEND_ACTIONS and action["enabled"] for action in registered)
    transitions = [
        {
            "name": name,
            "label": TRANSITION_LABELS[name],
            "icon": TRANSITION_ICONS[name][0],
            "action_icon": TRANSITION_ICONS[name][1],
            "final": name in FINAL_TRANSITIONS,
            "primary": False,
        }
        for name in actions_from(row.status)
        if name in TRANSITION_LABELS
        and not (name == "mark_no_show" and _too_early_for_no_show(row))
        and not (name == "check_in" and row.starts_at.astimezone(zone).date() != dj_timezone.localdate())
        and not (name == "start" and attends)
    ]
    transitions = transitions if detail.writable else []
    first = next((action for action in registered if action["enabled"]), None)
    if first is not None:
        first["primary"] = True
    else:
        main = next((item for item in transitions if not item["final"]), None)
        if main is not None:
            main["primary"] = True
    walk_in = row.mode == WALK_IN
    schedule = _schedule_or_none(request, row.schedule_id)
    kind_names = _kind_names(request)
    # Who arrived for a walk-in session keeps the number: the appointment is not moved.
    can_reschedule = detail.writable and row.status in (
        ("scheduled", "confirmed") if walk_in else ("scheduled", "confirmed", "arrived")
    )
    now = dj_timezone.now()
    undo = (
        detail.writable
        and row.status == "arrived"
        and detail.arrived_at is not None
        and now <= detail.arrived_at + timedelta(minutes=CHECK_IN_UNDO_MINUTES)
    )
    names = {item.sysid: item.name for item in _service().schedules(actor=request.user, active_only=False)}
    moves = [
        {
            "from": move.from_starts_at.astimezone(zone),
            "walk_in": move.from_mode == WALK_IN,
            "schedule": names.get(move.from_schedule_id, ""),
            "at": move.moved_at.astimezone(zone),
        }
        for move in detail.moves
    ]
    can_set_priority = detail.writable and walk_in and row.status in ("scheduled", "confirmed", "arrived")
    can_set_modality = detail.writable and row.status in ("scheduled", "confirmed", "arrived")
    return render(
        request,
        "med_scheduling/appointment.html",
        _context(
            request,
            organization_id,
            "day",
            detail=detail,
            row=row,
            patient=patient,
            schedule=schedule,
            professional=_professional_name(request, row.professional_id),
            room=_room_name(request, row.room_id),
            kind=kind_names.get(row.appointment_type_id, ""),
            confirmed_by=_person_name(request, detail.confirmed_by_id),
            coverage=_appointment_coverage(request, row),
            moves=moves,
            offer=_waitlist_offer(request, organization_id, row, detail, practice, zone),
            local_start=row.starts_at.astimezone(zone),
            local_end=row.ends_at.astimezone(zone),
            walk_in=walk_in,
            hours=_span(row.starts_at, row.ends_at, zone),
            queue_day=row.starts_at.astimezone(zone).date().isoformat(),
            transitions=transitions,
            registered=registered,
            undo=undo,
            undo_minutes=CHECK_IN_UNDO_MINUTES,
            can_cancel="cancel" in actions_from(row.status) and detail.writable,
            can_reschedule=can_reschedule,
            can_set_priority=can_set_priority,
            can_set_modality=can_set_modality,
            can_change=can_reschedule or can_set_priority or can_set_modality,
            modalities=scheduling_forms.Modality.choices,
        ),
        status=status,
    )


@require_POST
@practice_page
def appointment_check_in(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Register the arrival, with the legal priority when the page says so (``priority``)."""
    priority = request.POST.get("priority") == "on"
    try:
        with transaction.atomic():
            arrived = _service().check_in(
                actor=request.user,
                appointment_id=appointment_id,
                expected_revision=_revision(request),
                priority=priority,
                acknowledged=_acknowledged(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        if error.code == ARRIVED_ELSEWHERE:
            return _arrival_warning(request, organization_id, appointment_id, error, priority=priority)
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, _arrival_text(arrived))
    return _after(request, organization_id, appointment_id)


def _arrival_warning(
    request: HttpRequest, organization_id: UUID, appointment_id: UUID, error: Conflict, *, priority: bool = False
) -> HttpResponse:
    """The patient already arrived for another appointment of the day (#205): ask before registering again.

    The confirmation posts back to the same address with the code in ``acknowledged`` and what the
    first post carried (the revision, the priority and where to go back).
    """
    row, subject = _appointment_subject(request, appointment_id)
    hidden: dict[str, Any] = {"revision": row.revision, "acknowledged": [*_acknowledged(request), error.code]}
    if priority:
        hidden["priority"] = "on"
    for name in ("next", "schedule", "day"):
        if request.POST.get(name):
            hidden[name] = request.POST[name][:40]
    confirmation = Confirmation(
        title=gettext("Registrar a chegada"),
        eyebrow=row.code,
        subject=subject,
        message=str(error.detail),
        submit_label=gettext(WARNING_SUBMIT[error.code]),
        cancel_url=reverse("med_scheduling:appointment", args=(organization_id, appointment_id)),
        hidden=hidden,
    )
    return confirmation_page(request, confirmation, status=409)


@require_POST
@practice_page
def appointment_undo_check_in(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Take back an arrival registered by mistake, within the minutes the service allows (#129)."""
    try:
        with transaction.atomic():
            back = _service().undo_check_in(
                actor=request.user, appointment_id=appointment_id, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(
            request,
            gettext("Chegada desfeita: a consulta voltou a ficar %(status)s.")
            % {"status": scheduling_forms.status_label(back.status).lower()},
        )
    return _after(request, organization_id, appointment_id)


@require_POST
@practice_page
def appointment_modality(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Change where an appointment that has not started is seen (in person or telehealth)."""
    try:
        with transaction.atomic():
            _service().set_modality(
                actor=request.user,
                appointment_id=appointment_id,
                modality=request.POST.get("modality", ""),
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        messages.error(request, " ".join(text for texts in error.errors.values() for text in texts))
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, gettext("Modalidade da consulta salva."))
    return _after(request, organization_id, appointment_id)


@require_POST
@practice_page
def appointment_priority(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Set or take off the legal priority mark of an appointment that has not started."""
    priority = request.POST.get("priority") == "on"
    try:
        with transaction.atomic():
            _service().set_priority(
                actor=request.user,
                appointment_id=appointment_id,
                priority=priority,
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(
            request,
            gettext("Atendimento prioritário marcado.") if priority else gettext("Prioridade retirada."),
        )
    return _after(request, organization_id, appointment_id)


def _next_hidden(request: HttpRequest) -> dict[str, str]:
    """The page a change goes back to, carried by the confirmation (only the known values)."""
    hidden = {}
    if request.GET.get("next") in ("reception", "queue"):
        hidden["next"] = request.GET["next"]
        for name in ("schedule", "day"):
            if request.GET.get(name):
                hidden[name] = request.GET[name][:40]
    return hidden


def _appointment_subject(request: HttpRequest, appointment_id: UUID) -> tuple[Any, str]:
    """The appointment the actor reads and how the confirmation names it (patient, day and time)."""
    try:
        row = _service().appointment(actor=request.user, appointment_id=appointment_id).appointment
    except (NotFound, Forbidden):
        raise Http404 from None
    patient = _patient_names(request, [row.patient_id]).get(row.patient_id)
    name = patient.display_name if patient else gettext("Paciente não disponível")
    when = dj_timezone.localtime(row.starts_at)
    return row, f"{name} · {when:%d/%m/%Y %H:%M}"


def _too_early_for_no_show(row: Any) -> bool:
    """The service refuses a no-show before the time (or, for a walk-in, before the end of the period)."""
    now = dj_timezone.now()
    return now < (row.ends_at if row.mode == WALK_IN else row.starts_at)


def _describe_transition(request: HttpRequest, organization_id: UUID, appointment_id: UUID, name: str) -> Any:
    if name not in FINAL_TRANSITIONS:
        return None
    row, subject = _appointment_subject(request, appointment_id)
    if name not in actions_from(row.status) or (name == "mark_no_show" and _too_early_for_no_show(row)):
        raise Http404
    title, message = FINAL_TRANSITIONS[name]
    extra: dict[str, Any] = {}
    if name == "complete":
        extra = {
            "template": "med_scheduling/confirm_complete.html",
            "context": {
                "warnings": _completion_warnings(request, organization_id, appointment_id),
                **_return_context(request, row, None),
            },
        }
    return Confirmation(
        title=title,
        eyebrow=row.code,
        subject=subject,
        message=message,
        submit_label=title,
        cancel_url=reverse("med_scheduling:appointment", args=(organization_id, appointment_id)),
        hidden={
            "revision": row.revision,
            **_next_hidden(request),
            # The return asked on the conclusion is recorded once, even if the form goes twice (#203).
            **({"idempotency_key": request.POST.get("idempotency_key") or uuid.uuid4().hex} if extra else {}),
        },
        **extra,
    )


def _return_context(request: HttpRequest, row: Any, form: Any) -> dict[str, Any]:
    """The return fields of the conclusion (#203): the form, or the return already asked for."""
    try:
        asked = _service().return_requests(actor=request.user, status=None, origin_id=row.sysid, page_size=5).items
    except (Forbidden, NotFound):
        asked = ()
    current = next((item for item in asked if item.status == "open"), None)
    if current is not None:
        return {"return_asked": current, "return_form": None}
    return {"return_asked": None, "return_form": form or scheduling_forms.ReturnForm(types=_active_kinds(request))}


def _completion_warnings(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> list[dict[str, Any]]:
    """The warnings of other apps before concluding (#199), each with its link resolved like an action's."""
    try:
        found = _service().completion_warnings(actor=request.user, appointment_id=appointment_id)
    except (NotFound, Forbidden):
        return []
    warnings = []
    for item in found:
        url = ""
        if item.url_name:
            try:
                url = reverse(
                    item.url_name, kwargs={"organization_id": organization_id, "appointment_id": appointment_id}
                )
            except NoReverseMatch:
                url = ""
        warnings.append({"code": item.code, "message": item.message, "url": url, "link_label": item.link_label})
    return warnings


@practice_page
@confirmation_step(_describe_transition)
@require_POST
def appointment_transition(
    request: HttpRequest, organization_id: UUID, appointment_id: UUID, name: str
) -> HttpResponse:
    if name not in TRANSITION_LABELS:
        raise Http404
    # The arrival asks the warnings (#205); the other steps have none.
    extra = {"acknowledged": _acknowledged(request)} if name == "check_in" else {}
    returned = None
    if name == "complete" and request.POST.get("return_days"):
        # "Retorno em N dias" on the conclusion (#203): refused, the page comes back with the error.
        returned = scheduling_forms.ReturnForm(request.POST, types=_active_kinds(request))
        if not returned.is_valid():
            return _complete_again(request, organization_id, appointment_id, returned)
    try:
        with transaction.atomic():
            if returned is not None:
                values = returned.cleaned_data
                _service().request_return(
                    actor=request.user,
                    appointment_id=appointment_id,
                    days=values["return_days"],
                    appointment_type_id=_uuid_or_none(values["return_type"]),
                    note=values["return_note"],
                    idempotency_key=f"{_key(request)}-return",
                )
            getattr(_service(), name)(
                actor=request.user, appointment_id=appointment_id, expected_revision=_revision(request), **extra
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        if returned is None:
            raise Http404 from None
        scheduling_forms.apply_service_errors(returned, error, scheduling_forms.RETURN_KEYS)
        return _complete_again(request, organization_id, appointment_id, returned)
    except Conflict as error:
        if returned is not None and error.code in ("return_requested", "not_attended"):
            returned.add_error(None, conflict_text(error))
            return _complete_again(request, organization_id, appointment_id, returned)
        if error.code == ARRIVED_ELSEWHERE:
            return _arrival_warning(request, organization_id, appointment_id, error)
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, TRANSITION_DONE[name])
        if returned is not None:
            messages.success(request, gettext("Retorno pedido à recepção."))
    return _after(request, organization_id, appointment_id)


def _complete_again(request: HttpRequest, organization_id: UUID, appointment_id: UUID, form: Any) -> HttpResponse:
    """The conclusion again, with the return refused and what was typed (#203, #158): nothing was saved."""
    confirmation = _describe_transition(request, organization_id, appointment_id, "complete")
    row, _subject = _appointment_subject(request, appointment_id)
    confirmation.context.update(_return_context(request, row, form))
    return confirmation_page(request, confirmation, status=400)


@practice_page
def appointment_reschedule(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Move an appointment to a free time, or a walk-in period, on its own page (#130, #238).

    The service refuses a time no longer free (``slot_unavailable``) and the page shows the picker again.
    """
    practice = _practice_or_none(request)
    try:
        detail = _service().appointment(actor=request.user, appointment_id=appointment_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    row = detail.appointment
    walk_in = row.mode == WALK_IN
    can_reschedule = detail.writable and row.status in (
        ("scheduled", "confirmed") if walk_in else ("scheduled", "confirmed", "arrived")
    )
    if not can_reschedule:
        raise Http404
    zone = ZoneInfo(practice.timezone if practice else "UTC")
    day = _reschedule_day(request, row, zone)
    form = scheduling_forms.RescheduleForm(request.POST or None, initial={"day": day})
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            starts_at, mode = _slot_value(form.cleaned_data["slot"])
            if starts_at is None:
                form.add_error("slot", gettext("Escolha um horário livre, ou um período de ordem de chegada."))
            else:
                target_id = _uuid_or_none(request.POST.get("schedule", ""))
                try:
                    with transaction.atomic():
                        moved = _service().reschedule(
                            actor=request.user,
                            appointment_id=appointment_id,
                            starts_at=starts_at,
                            expected_revision=_revision(request),
                            mode=mode,
                            schedule_id=target_id,
                        )
                except (NotFound, Forbidden):
                    raise Http404 from None
                except Conflict as error:
                    field = BOOKING_FIELDS.get(error.code)
                    form.add_error(field if field in form.fields else None, conflict_text(error))
                except InvalidInput as error:
                    form.add_error(None, _messages_of(error))
                else:
                    messages.success(request, gettext("Consulta remarcada."))
                    return redirect("med_scheduling:appointment", organization_id, moved.sysid)
    picked = form["slot"].value() or "" if request.method == "POST" else ""
    targets = _reschedule_targets(request, row, _all_kinds(request))
    target = _target_schedule(request, row, targets)
    plan = _reschedule_plan(request, row, day, zone, picked, target)
    carried = {"schedule": target} if target != row.schedule_id else {}
    move = {
        "day": day,
        "plan": plan,
        "submit": _picked_submit(plan or [], gettext("Remarcar")),
        "days": _day_links(
            day, dj_timezone.localdate(), carried, _open_days(request, target, day, dj_timezone.localdate())
        ),
        "targets": targets,
        "target": target,
        "elsewhere": target != row.schedule_id,
    }
    kind_names = _kind_names(request)
    return render(
        request,
        "med_scheduling/appointment_reschedule.html",
        _context(
            request,
            organization_id,
            "day",
            row=row,
            patient=_patient_names(request, [row.patient_id]).get(row.patient_id),
            kind=kind_names.get(row.appointment_type_id, ""),
            local_start=row.starts_at.astimezone(zone),
            local_end=row.ends_at.astimezone(zone),
            walk_in=walk_in,
            hours=_span(row.starts_at, row.ends_at, zone),
            reschedule_form=form,
            move=move,
        ),
        status=status,
    )


@practice_page
def appointment_cancel(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Cancel an appointment: the GET asks for the reason and says what happens; the POST cancels (#119)."""
    row, subject = _appointment_subject(request, appointment_id)
    if not row.status or "cancel" not in actions_from(row.status):
        raise Http404
    form = scheduling_forms.CancelForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                _service().cancel(
                    actor=request.user,
                    appointment_id=appointment_id,
                    reason=form.cleaned_data["reason"],
                    note=form.cleaned_data["note"],
                    expected_revision=_revision(request),
                )
        except (NotFound, Forbidden):
            raise Http404 from None
        except Conflict as conflict:
            error = conflict_text(conflict)
        else:
            messages.success(request, gettext("Consulta cancelada. Avise o paciente."))
            return redirect("med_scheduling:appointment", organization_id, appointment_id)
    elif request.method not in ("GET", "HEAD", "POST"):
        raise Http404
    appointment_url = reverse("med_scheduling:appointment", args=(organization_id, appointment_id))
    patient = _patient_names(request, [row.patient_id]).get(row.patient_id)
    when = dj_timezone.localtime(row.starts_at)
    on_day = gettext("%(day)s às %(time)s") % {"day": f"{when:%d/%m/%Y}", "time": f"{when:%H:%M}"}
    kind = _kind_names(request).get(row.appointment_type_id, "")
    professional = _professional_name(request, row.professional_id)
    today = when.date() == dj_timezone.localdate()
    moment = gettext("hoje às %(time)s") % {"time": f"{when:%H:%M}"} if today else on_day
    # Core 07 (#320): who and when in the title, what changes in the amber box, the reason below.
    confirmation = Confirmation(
        title=(
            gettext("Cancelar a consulta de %(name)s?") % {"name": patient.display_name}
            if patient
            else gettext("Cancelar a consulta?")
        ),
        subject=(
            gettext("%(kind)s com %(professional)s, %(moment)s.")
            % {"kind": kind, "professional": professional, "moment": moment}
            if kind and professional
            else subject
        ),
        message="",
        consequences=(
            gettext("O horário volta a ficar livre e pode ser oferecido à lista de espera."),
            gettext("O cancelamento fica no histórico do paciente; a consulta não é apagada."),
        ),
        submit_label=gettext("Cancelar consulta"),
        cancel_url=appointment_url,
        hidden={"revision": request.POST.get("revision") or row.revision},
        template="med_scheduling/confirm_cancel.html",
        context={
            "form": form,
            "breadcrumbs": [
                {"label": gettext("Agenda médica"), "url": reverse("med_scheduling:home", args=(organization_id,))},
                {"label": gettext("Consulta de %(when)s") % {"when": on_day}, "url": appointment_url},
            ],
        },
    )
    status = 200 if request.method != "POST" else (409 if error else 400)
    return confirmation_page(request, confirmation, error=error, status=status)


# The filters of the reception board: the counts at the top link to them.
RECEPTION_FILTERS = ("waiting", "late", "in_progress", "upcoming")
UPCOMING = ("scheduled", "confirmed")


def _professionals_of(request: HttpRequest) -> dict[UUID, Any]:
    """Each professional of the practice, read once per page (empty for who does not read them)."""
    try:
        found = _service().professionals(actor=request.user, active_only=False)
    except (Forbidden, NotFound):
        return {}
    return {item.sysid: item for item in found}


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
# own steps (confirm, arrival, no-show) are what the desk does, and each action reads the appointment.
DESK_ACTION_STATUSES = ("arrived", "in_progress", "completed")


def _desk_actions(request: HttpRequest, organization_id: UUID, row: Any) -> list[dict[str, Any]]:
    """The actions of other apps on a board row ("Atender", "Receber"), as on the appointment page."""
    if row.status not in DESK_ACTION_STATUSES:
        return []
    try:
        actions = _service().appointment_actions(actor=request.user, appointment_id=row.sysid)
    except (NotFound, Forbidden):
        return []
    return _drawn_actions(request, organization_id, row.sysid, actions)


# The board shows what still needs the desk (#319): the finished and the missed are on the "Dia".
DESK_STATUSES = ("scheduled", "confirmed", "arrived", "in_progress")
RECEPTION_ORDERS = ("wait", "time")
# A patient waiting longer than this is flagged on the board and counted apart (#319).
WAIT_ALERT_MINUTES = 15
AGENDA_CHIPS = 4  # Up to four agendas as chips; above that the board shows them all (filter-chips, #1258).
STATE_TIMELINE = {
    "completed": "done",
    "arrived": "waiting",
    "in_progress": "running",
    "scheduled": "reserved",
    "confirmed": "reserved",
}


def _shown(item: dict[str, Any], show: str) -> bool:
    status = item["row"].status
    if show == "waiting":
        return status == "arrived"
    if show == "late":
        return item["desk"]["late"]
    if show == "in_progress":
        return status == "in_progress"
    if show == "upcoming":
        return status in UPCOMING
    return status in DESK_STATUSES


def _desk_order(items: list[dict[str, Any]], order: str) -> list[dict[str, Any]]:
    """By the time, or (the default) the longest wait first, then who is in, then the time."""
    if order == "time":
        return sorted(items, key=lambda item: (item["row"].starts_at, item["row"].code))
    rank = {"arrived": 0, "in_progress": 1}
    return sorted(
        items,
        key=lambda item: (
            rank.get(item["row"].status, 2),
            item["row"].arrived_at or item["row"].starts_at,
            item["row"].starts_at,
            item["row"].code,
        ),
    )


def _joined(names: list[str]) -> str:
    """ "Sala 1", "Sala 1 e Sala 2", "Sala 1, Sala 2 e Sala 3"."""
    if len(names) < 2:
        return "".join(names)
    return gettext("%(first)s e %(last)s") % {"first": ", ".join(names[:-1]), "last": names[-1]}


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
    """The card another app adds to the counts (#319): the first highlight of the first contribution."""
    from skeleton.web.slots import resolve_slot

    from .interface_slots import RECEPTION_HIGHLIGHTS

    for item in resolve_slot(request, RECEPTION_HIGHLIGHTS, practice_id=practice.sysid):
        if item.data:
            highlight = item.data[0]
            return {"label": highlight.label, "value": highlight.value, "hint": highlight.detail, "url": item.url}
    return None


@practice_page
def reception_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The desk of the day (#319): counts that filter, one table of who still needs the desk, the day line.

    ``show`` filters by state (a count is the switch), ``agenda`` by one schedule (the chips) and
    ``order`` sorts by the longest wait (default) or the time; every choice is in the address, so
    back and a shared link work. The page never reloads itself: the optional script fetches the same
    address and swaps the board (``data-reception-board``) and the live status in place.
    """
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    today, now = dj_timezone.localdate(), dj_timezone.now()
    show = request.GET.get("show", "")
    show = show if show in RECEPTION_FILTERS else ""
    order = request.GET.get("order", "")
    order = order if order in RECEPTION_ORDERS else ""
    base = reverse("med_scheduling:reception", args=(organization_id,))
    scope = _agenda_scope(request, base, **({"show": show} if show else {}))
    agendas = _service().day(actor=request.user, date=today, schedule_ids=scope["ids"])
    picked = _uuid_or_none(request.GET.get("agenda", ""))
    if picked not in {agenda.schedule.sysid for agenda in agendas}:
        picked = None
    state = {"agendas": scope["query"].get("agendas", ""), "agenda": str(picked or ""), "show": show, "order": order}

    def address(fragment: str = "#board", **changes: str) -> str:
        query = {key: value for key, value in {**state, **changes}.items() if value}
        return f"{base}?{urlencode(query)}{fragment}" if query else f"{base}{fragment}"

    zone = ZoneInfo(practice.timezone)
    kind_names = _kind_names(request)
    professionals = _professionals_of(request)
    people = {key: item.display_name for key, item in professionals.items()}
    rows = [row for agenda in agendas for row in agenda.appointments]
    names = _patient_names(request, [row.patient_id for row in rows])
    rooms: dict[UUID, str] = {}
    labels = {
        agenda.schedule.sysid: people.get(agenda.schedule.professional_id, "") or agenda.schedule.name
        if agenda.schedule.professional_id
        else agenda.schedule.name
        for agenda in agendas
    }
    counts = dict.fromkeys(("all", "waiting", "late", "in_progress", "upcoming", "long_wait", "telehealth"), 0)
    waiting: set[UUID] = set()
    items, in_rooms, last_upcoming = [], [], None
    for agenda in agendas:
        professional = people.get(agenda.schedule.professional_id, "") if agenda.schedule.professional_id else ""
        for item in _with_patients(request, _timed(agenda.appointments), zone, names, kind_names):
            row = item["row"]
            item["desk"] = desk_state(row, now, writable=agenda.schedule.writable)
            item["arrived"] = row.arrived_at.astimezone(zone) if row.arrived_at else None
            item["professional"] = people.get(row.professional_id, "") if row.professional_id else professional
            item["schedule_id"] = agenda.schedule.sysid
            if row.room_id is not None and row.room_id not in rooms:
                rooms[row.room_id] = _room_name(request, row.room_id)
            item["room"] = rooms.get(row.room_id, "") if row.room_id else ""
            if row.status == "arrived" and row.arrived_at is not None:
                minutes = int((now - row.arrived_at).total_seconds() // 60)
                item["wait"] = {"minutes": max(minutes, 0), "long": minutes > WAIT_ALERT_MINUTES}
                counts["long_wait"] += minutes > WAIT_ALERT_MINUTES
                # check_in notifies the person linked to the professional of the appointment (#208).
                linked = professionals.get(row.professional_id) if row.professional_id else None
                item["notice"] = "sent" if linked is not None and linked.user_id else "none"
            if row.status == "in_progress" and item["room"] and item["room"] not in in_rooms:
                in_rooms.append(item["room"])
            counts["late"] += item["desk"]["late"]
            items.append(item)
        for row in agenda.appointments:  # The counts take the walk-in appointments too.
            if row.status == "cancelled":
                continue
            counts["all"] += 1
            if row.status == "arrived":
                # A patient arrived for two appointments waits once (#205).
                waiting.add(row.patient_id)
            counts["in_progress"] += row.status == "in_progress"
            if row.status in UPCOMING:
                counts["upcoming"] += 1
                counts["telehealth"] += row.modality == "telehealth"
                last_upcoming = max(last_upcoming or row.starts_at, row.starts_at)
    counts["waiting"] = len(waiting)
    timed = [item for item in items if item["row"].status != "cancelled"]
    in_agenda = [item for item in timed if picked is None or item["schedule_id"] == picked]
    shown = _desk_order([item for item in in_agenda if _shown(item, show)], order)
    for item in shown:
        item["actions"] = _desk_actions(request, organization_id, item["row"])
    hints = {
        "waiting": gettext("%(count)d há mais de 15 min") % {"count": counts["long_wait"]}
        if counts["long_wait"]
        else "",
        "in_progress": _joined(in_rooms),
        "upcoming": " · ".join(
            part
            for part in (
                gettext("Até %(time)s") % {"time": f"{last_upcoming.astimezone(zone):%H:%M}"} if last_upcoming else "",
                ngettext("%(count)d teleconsulta", "%(count)d teleconsultas", counts["telehealth"])
                % {"count": counts["telehealth"]}
                if counts["telehealth"]
                else "",
            )
            if part
        ),
    }
    stats = [
        {"key": name, "label": label, "icon": icon, "value": counts[name], "hint": hints[name], "active": show == name}
        | {"url": address(show="" if show == name else name)}
        for name, label, icon in (
            ("waiting", gettext("Aguardando"), "clock"),
            ("in_progress", gettext("Em atendimento"), "users"),
            ("upcoming", gettext("Próximas hoje"), "calendar"),
        )
    ]
    chips = []
    if 1 < len(agendas) <= AGENDA_CHIPS:
        chips = [{"label": gettext("Todas"), "url": address(agenda=""), "current": picked is None}] + [
            {
                "label": labels[agenda.schedule.sysid],
                "url": address(agenda=str(agenda.schedule.sysid)),
                "current": picked == agenda.schedule.sysid,
            }
            for agenda in agendas
        ]
    queues = [
        card
        for agenda in agendas
        for card in _session_cards(agenda.sessions, agenda.schedule, organization_id, zone, names, kind_names)
    ]
    summary = (
        gettext(
            "%(waiting)s aguardando, %(late)s atrasados e %(in_progress)s em atendimento, de %(all)s consultas hoje."
        )
        % counts
    )
    return render(
        request,
        "med_scheduling/reception.html",
        _context(
            request,
            organization_id,
            "reception",
            today=today,
            now=now.astimezone(zone),
            breadcrumbs=[
                {"label": gettext("Agenda médica"), "url": reverse("med_scheduling:home", args=(organization_id,))},
                {"label": f"{date_format(today, 'l')}, {date_format(today, 'MONTH_DAY_FORMAT')}".lower()},
            ],
            show=show,
            order=order or "wait",
            counts=counts,
            stats=stats,
            highlight=_reception_highlight(request, practice),
            summary=summary,
            filters={name: address(show=name) for name in RECEPTION_FILTERS},
            all_url=address(show=""),
            refresh_url=address(""),
            order_hidden={key: value for key, value in state.items() if value and key != "order"},
            scope=scope,
            chips=chips,
            items=shown,
            shown_count=len(shown),
            total_count=len(in_agenda),
            timeline=_day_timeline(agendas, labels, zone, now),
            queues=queues,
            undo_minutes=CHECK_IN_UNDO_MINUTES,
        ),
    )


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
    return render(
        request,
        "med_scheduling/queue.html",
        _context(
            request,
            organization_id,
            "reception",
            schedule=schedule,
            day=when,
            previous=when - timedelta(days=1),
            following=when + timedelta(days=1),
            queues=_session_cards(sessions, schedule, organization_id, zone, names, kind_names),
        ),
    )


@practice_page
def returns_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """ "Retornos a marcar" (#203): the open requests of the schedules the person books in, by target date.

    Who books in no schedule sees an empty queue; nothing of the record is shown.
    """
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    cursor = request.GET.get("cursor") or None
    try:
        page = _service().return_requests(actor=request.user, cursor=cursor)
    except InvalidInput:
        raise Http404 from None
    names = _patient_names(request, [item.patient_id for item in page.items])
    kinds = _kind_names(request)
    schedules = {item.sysid: item.name for item in _service().schedules(actor=request.user, active_only=False)}
    today = dj_timezone.localdate()
    requests = [
        {
            "request": item,
            "patient": names.get(item.patient_id),
            "kind": kinds.get(item.appointment_type_id, "") if item.appointment_type_id else "",
            "schedule": schedules.get(item.schedule_id, ""),
            # "Marcar" opens the booking on the schedule, the kind and the target day (today when it passed).
            "book_query": urlencode(
                {
                    "patient": item.patient_id,
                    "schedule": item.schedule_id,
                    "appointment_type": item.appointment_type_id or "",
                    "day": max(item.target_date, today).isoformat(),
                    "return_request": item.sysid,
                }
            ),
        }
        for item in page.items
    ]
    next_url = f"?{urlencode({'cursor': page.next_cursor})}" if page.next_cursor else ""
    return render(
        request,
        "med_scheduling/returns.html",
        _context(request, organization_id, "returns", practice=practice, requests=requests, next_url=next_url),
    )


def _describe_return_dismiss(request: HttpRequest, organization_id: UUID, request_id: UUID) -> Confirmation:
    try:
        item = _service().return_request(actor=request.user, request_id=request_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if item.status != "open":
        raise Http404
    return Confirmation(
        title=gettext("Dispensar o retorno"),
        eyebrow=item.origin_code,
        subject=gettext("Retorno pedido na consulta %(code)s") % {"code": item.origin_code},
        message=gettext("O pedido sai da fila de retornos a marcar, com o motivo. Nenhuma consulta é marcada."),
        submit_label=gettext("Dispensar o retorno"),
        cancel_url=reverse("med_scheduling:returns", args=(organization_id,)),
        hidden={"revision": item.revision},
        reason_label=gettext("Motivo"),
        reason_required=True,
        reason_max_length=200,
    )


@practice_page
@confirmation_step(_describe_return_dismiss)
@require_POST
def return_dismiss(request: HttpRequest, organization_id: UUID, request_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().dismiss_return(
                actor=request.user,
                request_id=request_id,
                reason=request.POST.get("reason", ""),
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except (Conflict, InvalidInput) as error:
        message = conflict_text(error) if isinstance(error, Conflict) else _messages_of(error)
        return confirmation_page(
            request, _describe_return_dismiss(request, organization_id, request_id), error=message, status=400
        )
    messages.success(request, gettext("Retorno dispensado."))
    return redirect("med_scheduling:returns", organization_id)


@require_GET
@practice_page
def waitlist_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The waitlist; adding a patient opens its own page (``waitlist-new``, #238)."""
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    types = _service().appointment_types(actor=request.user)
    schedules = _service().schedules(actor=request.user)
    cursor = request.GET.get("cursor") or None
    try:
        page = _service().waitlist(actor=request.user, cursor=cursor)
    except InvalidInput:
        # A cursor that is not one the page gave (edited by hand, or from an old page): the list from the start.
        page = _service().waitlist(actor=request.user)
    names = _patient_names(request, [entry.patient_id for entry in page.items])
    next_url = ""
    if page.next_cursor:
        following = request.GET.copy()
        following["cursor"] = page.next_cursor
        next_url = "?" + following.urlencode()
    return render(
        request,
        "med_scheduling/waitlist.html",
        _context(
            request,
            organization_id,
            "waitlist",
            # The kind asked for is shown too (#162): it was collected and never read back.
            entries=[
                {
                    "entry": entry,
                    "patient": names.get(entry.patient_id),
                    "kind": {item.sysid: item.name for item in types}.get(entry.appointment_type_id),
                    # The schedule asked for (#206): "Marcar" opens on it, from the first day of the entry.
                    "schedule": {item.sysid: item.name for item in schedules}.get(entry.schedule_id, ""),
                    "book_query": urlencode(
                        {
                            "patient": entry.patient_id,
                            "entry": entry.sysid,
                            "revision": entry.revision,
                            "appointment_type": entry.appointment_type_id or "",
                            **(
                                {
                                    "schedule": entry.schedule_id,
                                    "day": max(entry.earliest_date, dj_timezone.localdate()).isoformat(),
                                }
                                if entry.schedule_id in {item.sysid for item in schedules if item.writable}
                                else {}
                            ),
                        }
                    ),
                }
                for entry in page.items
            ],
            next_url=next_url,
            practice=practice,
        ),
    )


@practice_page
def waitlist_new_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Include a patient in the waitlist on its own page (#238); the patient is searched as the person types (#378)."""
    practice = _writable_practice(request)
    types = _service().appointment_types(actor=request.user)
    schedules = _service().schedules(actor=request.user)
    # #378: the patient is a field of the form, searched on the server as the person types; one that
    # comes in the address (from the patient's page) comes chosen, if the person reads it.
    form = scheduling_forms.WaitlistForm(
        request.POST or None,
        types=types,
        schedules=schedules,
        organization_id=organization_id,
        actor=request.user,
        initial={"earliest_date": dj_timezone.localdate(), "patient": request.GET.get("patient", "")[:40]},
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().add_to_waitlist(
                        actor=request.user,
                        patient_id=UUID(values["patient"]),
                        appointment_type_id=UUID(values["appointment_type"]) if values["appointment_type"] else None,
                        schedule_id=UUID(values["schedule"]) if values["schedule"] else None,
                        preferred_period=values["preferred_period"],
                        earliest_date=values["earliest_date"],
                        latest_date=values["latest_date"],
                        priority=values["priority"],
                        note=values["note"],
                        idempotency_key=_key(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, gettext("Paciente incluído na lista de espera."))
                return redirect("med_scheduling:waitlist", organization_id)
    return render(
        request,
        "med_scheduling/waitlist_new.html",
        _context(
            request,
            organization_id,
            "waitlist",
            form=form,
            practice=practice,
            idempotency_key=_key(request),
        ),
        status=status,
    )


def _describe_waitlist_cancel(request: HttpRequest, organization_id: UUID, entry_id: UUID) -> Confirmation:
    from django.urls import reverse

    entry, cursor = None, None
    try:
        while entry is None:
            page = _service().waitlist(actor=request.user, cursor=cursor, page_size=100)
            entry = next((item for item in page.items if item.sysid == entry_id), None)
            cursor = page.next_cursor
            if not cursor:
                break
    except (NotFound, Forbidden):
        raise Http404 from None
    if entry is None:
        raise Http404
    try:
        patient = PatientService().summary(actor=request.user, patient_id=entry.patient_id)
    except (NotFound, Forbidden):
        patient = None
    return Confirmation(
        title=gettext("Tirar da lista de espera"),
        subject=patient.display_name if patient else "",
        message=gettext("A entrada sai da lista de espera e fica guardada como encerrada. Nenhuma consulta muda."),
        submit_label=gettext("Tirar da lista de espera"),
        cancel_url=reverse("med_scheduling:waitlist", args=(organization_id,)),
        hidden={"revision": entry.revision},
    )


@practice_page
@confirmation_step(_describe_waitlist_cancel)
@require_POST
def waitlist_cancel(request: HttpRequest, organization_id: UUID, entry_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().cancel_waitlist_entry(
                actor=request.user, entry_id=entry_id, expected_revision=_revision(request)
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, gettext("Paciente tirado da lista de espera."))
    return redirect("med_scheduling:waitlist", organization_id)


# ------------------------------------------------------------------------------------- settings
#
# Configurações › Agenda médica (#238, docs/interface.md): one page per concept and one form per
# page. The manifest declares only ``settings``, which the core guards with ``apps.manage``; it leads
# to the first tab, and each tab keeps the authorization it had (who updates the practice, who
# manages access, who writes the schedule).


def _settings_context(
    request: HttpRequest, organization_id: UUID, settings_section: str, **values: Any
) -> dict[str, Any]:
    return {"organization_id": organization_id, "section": "settings", "settings_section": settings_section, **values}


@require_GET
@practice_page
def settings_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The entry of Configurações › Clínica › Agenda: the first tab, Consultório."""
    return redirect("med_scheduling:settings-practice", organization_id)


def _writable_practice(request: HttpRequest) -> Any:
    """The practice of a page that creates or changes its configuration: 404 for who does not update it."""
    practice = _practice_or_none(request)
    if practice is None or not practice.writable:
        raise Http404
    return practice


def _settings_form(
    request: HttpRequest,
    organization_id: UUID,
    *,
    form: Any,
    save: Callable[[dict[str, Any]], tuple[str, str] | None],
    done: str,
    back: str,
    template: str,
    settings_section: str,
    context: dict[str, Any],
) -> HttpResponse:
    """A page with one form of the configuration: saved, back to ``back`` (or where ``save`` says) with the message.

    A refused form comes back on the same page with status 400 and the errors on the fields.
    """
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    then = save(dict(form.cleaned_data))
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                url, text = then or (back, done)
                messages.success(request, text)
                return redirect(url)
    return render(
        request,
        template,
        _settings_context(
            request, organization_id, settings_section, form=form, back=back, idempotency_key=_key(request), **context
        ),
        status=status,
    )


@practice_page
def settings_practice_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The data of the practice; who does not update it reads them."""
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    initial = {field: getattr(practice, field) for field in scheduling_forms.PracticeForm.base_fields}
    if request.method == "POST" and not practice.writable:
        raise Http404
    here = reverse("med_scheduling:settings-practice", args=(organization_id,))

    def save(values: dict[str, Any]) -> None:
        _service().update_practice(
            actor=request.user, changes=tuple(values.items()), expected_revision=_revision(request)
        )

    return _settings_form(
        request,
        organization_id,
        form=scheduling_forms.PracticeForm(request.POST or None, prefix="practice", initial=initial),
        save=save,
        done=gettext("Dados do consultório salvos."),
        back=here,
        template="med_scheduling/settings_practice.html",
        settings_section="practice",
        context={"practice": practice, "practice_reading": scheduling_forms.PracticeForm(initial=initial)},
    )


@require_GET
@practice_page
def settings_professionals_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    return render(
        request,
        "med_scheduling/settings_professionals.html",
        _settings_context(
            request,
            organization_id,
            "professionals",
            practice=practice,
            rows=[
                {"item": item, "missing": _council_missing(item)}
                for item in _service().professionals(actor=request.user, active_only=False)
            ],
        ),
    )


def _council_missing(professional: Any) -> str:
    """The datum of the council an active professional still lacks, as the list says it (#463); "" with none."""
    if not professional.is_active or not professional.council or professional.council == "other":
        return ""
    name = {"council": dict(scheduling_forms.Professional.Council.choices).get(professional.council, "")}
    if not professional.council_number:
        return gettext("Falta o número do %(council)s") % name
    if professional.council_needs_region:
        return gettext("Falta a região do %(council)s") % name
    if professional.council_region is None and not professional.council_state:
        return gettext("Falta a UF do %(council)s") % name
    return ""


@practice_page
def settings_professional_new_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """A new professional, linked to a member; who manages access may create the professional's schedule with it."""
    from skeleton.service_api.organizations import OrganizationService

    practice = _writable_practice(request)
    members = OrganizationService().members(actor=request.user, page_size=100).items
    form = scheduling_forms.ProfessionalForm(
        request.POST or None, prefix="professional", members=members, with_schedule=_manages_access(request)
    )

    def save(values: dict[str, Any]) -> tuple[str, str] | None:
        member = values.pop("member")
        with_schedule = values.pop("create_schedule", False)
        professional = _service().register_professional(
            actor=request.user,
            membership_user_id=UUID(member) if member else None,
            idempotency_key=_key(request),
            **values,
        )
        if not with_schedule:
            return None
        # In the same transaction: a schedule that fails takes the professional back. It gets the
        # groups the form "Nova agenda" comes with (#195): the reception books.
        suggested = _profile_groups(request, scheduling_forms.ScheduleForm)
        schedule = _service().create_schedule(
            actor=request.user,
            name=professional.display_name[:120],
            professional_id=professional.sysid,
            writer_group_ids=tuple(UUID(value) for value in suggested["writer_groups"]),
            reader_group_ids=tuple(UUID(value) for value in suggested["reader_groups"]),
            idempotency_key=_key(request),
        )
        return (
            reverse("med_scheduling:settings-schedule", args=(organization_id, schedule.sysid)),
            gettext("Profissional cadastrado com a agenda dele. Monte a grade semanal a seguir."),
        )

    return _settings_form(
        request,
        organization_id,
        form=form,
        save=save,
        done=gettext("Profissional cadastrado."),
        back=reverse("med_scheduling:settings-professionals", args=(organization_id,)),
        template="med_scheduling/settings_professional_new.html",
        settings_section="professionals",
        context={"practice": practice},
    )


@require_GET
@practice_page
def settings_rooms_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    return render(
        request,
        "med_scheduling/settings_rooms.html",
        _settings_context(
            request,
            organization_id,
            "rooms",
            practice=practice,
            rooms=_service().rooms(actor=request.user, active_only=False),
        ),
    )


@practice_page
def settings_room_new_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    practice = _writable_practice(request)

    def save(values: dict[str, Any]) -> None:
        _service().add_room(actor=request.user, idempotency_key=_key(request), **values)

    return _settings_form(
        request,
        organization_id,
        form=scheduling_forms.RoomForm(request.POST or None, prefix="room"),
        save=save,
        done=gettext("Sala ou equipamento cadastrado."),
        back=reverse("med_scheduling:settings-rooms", args=(organization_id,)),
        template="med_scheduling/settings_room_new.html",
        settings_section="rooms",
        context={"practice": practice},
    )


@require_GET
@practice_page
def settings_types_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    return render(
        request,
        "med_scheduling/settings_types.html",
        _settings_context(
            request, organization_id, "types", practice=practice, **_priced_types(request, active_only=False)
        ),
    )


def _priced_types(request: HttpRequest, *, active_only: bool) -> dict[str, Any]:
    """The kinds with their price (#463): ``priced`` is whether the actor reads prices at all.

    ``missing`` marks an active private kind without a price, whose appointment cannot be charged.
    """
    prices = _service().type_prices(actor=request.user)
    by_code = {item.code: item for item in prices.items} if prices is not None else {}
    rows = []
    for kind in _service().appointment_types(actor=request.user, active_only=active_only):
        price = by_code.get(kind.billing_code) if kind.payment_kind == "private" else None
        missing = prices is not None and kind.payment_kind == "private" and price is None
        rows.append({"item": kind, "price": price, "missing": missing})
    return {"types": rows, "priced": prices is not None}


@practice_page
def settings_type_new_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    practice = _writable_practice(request)
    form = scheduling_forms.TypeForm(
        request.POST or None, prefix="type", prices=_service().type_prices(actor=request.user)
    )

    def save(values: dict[str, Any]) -> None:
        _add_type(request, form)

    return _settings_form(
        request,
        organization_id,
        form=form,
        save=save,
        done=gettext("Tipo de atendimento cadastrado."),
        back=reverse("med_scheduling:settings-types", args=(organization_id,)),
        template="med_scheduling/settings_type_new.html",
        settings_section="types",
        context={"practice": practice},
    )


def _add_type(request: HttpRequest, form: Any) -> None:
    """The kind of the form and, when a price was typed, its item in the price list, in one transaction (#463)."""
    key = _key(request)
    kind = _service().add_appointment_type(actor=request.user, idempotency_key=key, **form.kind_values())
    if form.amount is not None:
        _service().set_type_price(
            actor=request.user, type_id=kind.sysid, amount=form.amount, expected_revision=None, idempotency_key=key
        )


@practice_page
def type_edit_view(request: HttpRequest, organization_id: UUID, type_id: UUID) -> HttpResponse:
    """Change a kind of appointment and its price (#463); only who updates the practice opens it."""
    _writable_practice(request)
    kinds = _service().appointment_types(actor=request.user, active_only=False)
    kind = next((item for item in kinds if item.sysid == type_id), None)
    if kind is None:
        raise Http404
    names = ("name", "duration_minutes", "payment_kind", "modality", "requires_room", "online_booking", "discreet")
    form = scheduling_forms.TypeEditForm(
        request.POST or None,
        initial={name: getattr(kind, name) for name in (*names, "is_active")},
        prices=_service().type_prices(actor=request.user),
        current=kind,
        shared=tuple(
            other.name
            for other in kinds
            if other.sysid != kind.sysid
            and other.is_active
            and other.payment_kind == "private"
            and kind.billing_code
            and other.billing_code == kind.billing_code
        ),
    )

    def save(values: dict[str, Any]) -> None:
        _service().update_appointment_type(
            actor=request.user,
            type_id=type_id,
            changes=tuple(form.kind_values().items()),
            expected_revision=_revision(request),
        )
        if form.amount is not None:
            _service().set_type_price(
                actor=request.user,
                type_id=type_id,
                amount=form.amount,
                expected_revision=form.price_expected(),
                idempotency_key=_key(request),
            )

    return _config_edit(
        request,
        organization_id,
        current=kind,
        form=form,
        save=save,
        here=reverse("med_scheduling:settings-type", args=(organization_id, type_id)),
        stale=gettext(
            "O tipo de atendimento ou o preço dele mudou desde que a página abriu. Confira como ficou e salve de novo."
        ),
        done=gettext("Tipo de atendimento salvo."),
        back=reverse("med_scheduling:settings-types", args=(organization_id,)),
        template="med_scheduling/type_edit.html",
        settings_section="types",
    )


def _changed(form: Any, current: Any) -> tuple[tuple[str, Any], ...]:
    """The fields of an edit form whose value differs from the record's (the service writes only these)."""
    return tuple(
        (name, value)
        for name, value in form.cleaned_data.items()
        if name != "is_active" and value != getattr(current, name)
    )


def _config_edit(
    request: HttpRequest,
    organization_id: UUID,
    *,
    current: Any,
    form: Any,
    save: Any,
    here: str,
    stale: str,
    done: str,
    back: str,
    template: str,
    settings_section: str,
    context: dict[str, Any] | None = None,
) -> HttpResponse:
    """The edit of a professional, a room or a kind (#211): with CAS, back to the list after saving.

    A revision that is no longer the current one goes back to the edit with the record as it is now.
    """
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    save(form.cleaned_data)
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(form, error)
            except Conflict as error:
                if error.code == "stale_revision":
                    messages.error(request, stale)
                    return redirect(here)
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, done)
                return redirect(back)
    return render(
        request,
        template,
        _settings_context(
            request,
            organization_id,
            settings_section,
            current=current,
            form=form,
            back=back,
            idempotency_key=_key(request),
            **(context or {}),
        ),
        status=status,
    )


@practice_page
def professional_edit_view(request: HttpRequest, organization_id: UUID, professional_id: UUID) -> HttpResponse:
    """Change or deactivate a professional (#211); only who updates the practice opens it."""
    _writable_practice(request)
    try:
        current = _service().professional(actor=request.user, professional_id=professional_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    initial = {name: getattr(current, name) for name in scheduling_forms.ProfessionalEditForm.base_fields}
    form = scheduling_forms.ProfessionalEditForm(request.POST or None, initial=initial)

    pending = _service().professional_pending(actor=request.user, professional_id=professional_id)
    pending_url = ""
    if pending.first_at is not None:
        week = reverse("med_scheduling:week", args=(organization_id, pending.first_schedule_id))
        pending_url = f"{week}?start={dj_timezone.localtime(pending.first_at).date().isoformat()}"

    def save(values: dict[str, Any]) -> None:
        revision = _revision(request)
        changes = _changed(form, current)
        if changes:
            revision = (
                _service()
                .update_professional(
                    actor=request.user, professional_id=professional_id, changes=changes, expected_revision=revision
                )
                .revision
            )
        if values["is_active"] != current.is_active:
            _service().set_professional_active(
                actor=request.user,
                professional_id=professional_id,
                active=values["is_active"],
                expected_revision=revision,
            )

    return _config_edit(
        request,
        organization_id,
        current=current,
        form=form,
        save=save,
        here=reverse("med_scheduling:settings-professional", args=(organization_id, professional_id)),
        stale=gettext("O profissional mudou desde que a página abriu. Confira como ele ficou e salve de novo."),
        done=gettext("Profissional salvo."),
        back=reverse("med_scheduling:settings-professionals", args=(organization_id,)),
        template="med_scheduling/professional_edit.html",
        settings_section="professionals",
        context={
            "pending": pending,
            "pending_url": pending_url,
            "manages_people": _manages_access(request),
        },
    )


@practice_page
def room_edit_view(request: HttpRequest, organization_id: UUID, room_id: UUID) -> HttpResponse:
    """Rename or deactivate a room (#211); only who updates the practice opens it."""
    _writable_practice(request)
    current = next(
        (item for item in _service().rooms(actor=request.user, active_only=False) if item.sysid == room_id), None
    )
    if current is None:
        raise Http404
    initial = {name: getattr(current, name) for name in scheduling_forms.RoomEditForm.base_fields}
    form = scheduling_forms.RoomEditForm(request.POST or None, initial=initial)

    def save(values: dict[str, Any]) -> None:
        changes = _changed(form, current)
        if values["is_active"] != current.is_active:
            changes = (*changes, ("is_active", values["is_active"]))
        if changes:
            _service().update_room(
                actor=request.user, room_id=room_id, changes=changes, expected_revision=_revision(request)
            )

    return _config_edit(
        request,
        organization_id,
        current=current,
        form=form,
        save=save,
        here=reverse("med_scheduling:settings-room", args=(organization_id, room_id)),
        stale=gettext("A sala mudou desde que a página abriu. Confira como ela ficou e salve de novo."),
        done=gettext("Sala ou equipamento salvo."),
        back=reverse("med_scheduling:settings-rooms", args=(organization_id,)),
        template="med_scheduling/room_edit.html",
        settings_section="rooms",
    )


def _manages_access(request: HttpRequest) -> bool:
    from skeleton.service_api.access import AccessService

    return "access.manage" in AccessService().capabilities(actor=request.user)


@never_cache
@require_GET
@practice_page
def calendar_ics(request: HttpRequest, organization_id: UUID, calendar_id: UUID) -> HttpResponse:
    """Download one calendar as ``.ics`` through ``CalendarService.export_calendar`` (#245).

    ``?busy=1`` exports only busy blocks; any value other than ``0`` or ``1`` is refused (400).
    Who does not read the calendar (or asks from another organization) gets a 404.
    """
    raw_busy = request.GET.get("busy", "")
    if raw_busy in ("", "0"):
        busy_only = False
    elif raw_busy == "1":
        busy_only = True
    else:
        response = HttpResponse(
            gettext("Parâmetro busy inválido: use 0 ou 1."), content_type="text/plain; charset=utf-8", status=400
        )
        response["Cache-Control"] = "no-store"
        return response
    try:
        body = _service().export_calendar(actor=request.user, calendar_id=calendar_id, busy_only=busy_only)
    except (NotFound, Forbidden):
        raise Http404 from None
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    # Only the sysid in the file name: no schedule or person name (AGENTS.md).
    response["Content-Disposition"] = f'attachment; filename="calendar-{calendar_id}.ics"'
    response["Cache-Control"] = "no-store"
    return response


@never_cache
@require_http_methods(["GET", "POST"])
@practice_page
def calendar_subscribe(request: HttpRequest, organization_id: UUID, calendar_id: UUID) -> HttpResponse:
    """Issue the actor's own subscription link to one calendar on POST (#245); GET only explains it.

    The app never stores or logs the link: the core keeps only the token digest and rereads access
    on every feed request. Who does not read the calendar gets a 404 on GET and POST alike.
    """
    entry = next(
        (item for item in _service().calendars(actor=request.user) if item.calendar_id == calendar_id),
        None,
    )
    if entry is None:
        raise Http404
    back_url = (
        reverse("med_scheduling:schedule", args=(organization_id, entry.schedule_id))
        if entry.schedule_id
        else reverse("med_scheduling:schedules", args=(organization_id,))
    )
    ics_url = reverse("med_scheduling:calendar-ics", args=(organization_id, calendar_id))
    context = _context(
        request,
        organization_id,
        "schedules",
        entry=entry,
        back_url=back_url,
        ics_url=ics_url,
        ics_busy_url=f"{ics_url}?busy=1",
        url="",
        expires_at=None,
        error="",
    )
    status = 200
    if request.method == "POST":
        try:
            issued = _service().issue_calendar_link(actor=request.user, calendar_id=calendar_id)
        except NotFound:
            raise Http404 from None
        except Forbidden:
            context["error"] = gettext(
                "Não foi possível gerar o link com esta sessão. Confirme sua conta (ou MFA) e tente de novo."
            )
            status = 403
        else:
            context["url"] = request.build_absolute_uri(issued.path)
            context["expires_at"] = issued.expires_at
            status = 201
    response = render(request, "med_scheduling/calendar_subscribe.html", context, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _calendar_section(request: HttpRequest, organization_id: UUID, *, manager: bool = False) -> dict[str, Any]:
    """The calendars the person reads, with this app's download and subscription routes (#245).

    ``pending`` counts the calendars of schedules an access manager can still mark as managed by
    this app.
    """
    rows = [
        {
            "entry": entry,
            "subscribe_url": reverse("med_scheduling:calendar-subscribe", args=(organization_id, entry.calendar_id)),
            "schedule_url": (
                reverse("med_scheduling:schedule", args=(organization_id, entry.schedule_id))
                if entry.schedule_id
                else ""
            ),
            "ics_url": reverse("med_scheduling:calendar-ics", args=(organization_id, entry.calendar_id)),
        }
        for entry in _service().calendars(actor=request.user)
    ]
    return {
        "schedules": [row for row in rows if row["entry"].schedule_id],
        "others": [row for row in rows if not row["entry"].schedule_id],
        "pending": (
            sum(1 for row in rows if row["entry"].schedule_id and row["entry"].writable and not row["entry"].is_managed)
            if manager
            else 0
        ),
    }


@require_GET
@practice_page
def schedules_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The schedules the person reads and their calendars (routine); the configuration is in Configurações."""
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    manager = _manages_access(request)
    return render(
        request,
        "med_scheduling/schedules.html",
        _context(
            request,
            organization_id,
            "schedules",
            schedules=_service().schedules(actor=request.user, active_only=False),
            calendars=_calendar_section(request, organization_id),
            manager=manager,
            configure_url=reverse("med_scheduling:settings-schedules", args=(organization_id,))
            if manager or practice.writable
            else "",
        ),
    )


@practice_page
def settings_schedules_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Configurações › Agendas: every schedule, "Nova agenda" for who manages access and the calendars to claim.

    POST only marks the calendars of the schedules created before the calendar knew them as managed
    by this app (one button, no field).
    """
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    manager = _manages_access(request)
    if request.method == "POST":
        if not manager:
            raise Http404
        try:
            with transaction.atomic():
                marked = _service().claim_schedule_calendars(actor=request.user)
        except (NotFound, Forbidden):
            raise Http404 from None
        except Conflict as error:
            messages.error(request, conflict_text(error))
        else:
            done = ngettext(
                "%(count)d calendário foi vinculado à agenda médica.",
                "%(count)d calendários foram vinculados à agenda médica.",
                marked,
            ) % {"count": marked}
            nothing = gettext("Os calendários das agendas já estavam vinculados à agenda médica.")
            messages.success(request, done if marked else nothing)
        return redirect("med_scheduling:settings-schedules", organization_id)
    return render(
        request,
        "med_scheduling/settings_schedules.html",
        _settings_context(
            request,
            organization_id,
            "schedules",
            schedules=[
                {"item": item, "published": item.online_booking and item.is_active}
                for item in _service().schedules(actor=request.user, active_only=False)
            ],
            pending=_calendar_section(request, organization_id, manager=manager)["pending"],
            manager=manager,
        ),
    )


@practice_page
def settings_schedule_new_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """A new schedule, of a professional or of a room; only who manages access creates one."""
    from skeleton.service_api.organizations import OrganizationService

    practice = _practice_or_none(request)
    if practice is None or not _manages_access(request):
        raise Http404
    form = scheduling_forms.ScheduleForm(
        request.POST or None,
        professionals=_service().professionals(actor=request.user),
        rooms=_service().rooms(actor=request.user),
        groups=OrganizationService().groups(actor=request.user, page_size=100).items,
        initial=_profile_initial(request, scheduling_forms.ScheduleForm),
    )

    def save(values: dict[str, Any]) -> tuple[str, str]:
        created = _service().create_schedule(
            actor=request.user,
            name=values["name"],
            professional_id=UUID(values["professional"]) if values["professional"] else None,
            room_id=UUID(values["room"]) if values["room"] else None,
            slot_minutes=values["slot_minutes"],
            writer_group_ids=tuple(UUID(value) for value in values["writer_groups"]),
            reader_group_ids=tuple(UUID(value) for value in values["reader_groups"]),
            idempotency_key=_key(request),
        )
        return (
            reverse("med_scheduling:settings-schedule", args=(organization_id, created.sysid)),
            gettext("Agenda criada. Monte a grade semanal a seguir."),
        )

    return _settings_form(
        request,
        organization_id,
        form=form,
        save=save,
        done=gettext("Agenda criada."),
        back=reverse("med_scheduling:settings-schedules", args=(organization_id,)),
        template="med_scheduling/settings_schedule_new.html",
        settings_section="schedules",
        context={"practice": practice},
    )


def _kept(rule: Any) -> AvailabilityRuleInput:
    """A period of the grid as it is, so the grid is saved again with it untouched."""
    return AvailabilityRuleInput(
        rule.weekday,
        rule.start_minute,
        rule.end_minute,
        rule.valid_from,
        rule.valid_until,
        None,
        rule.appointment_type_ids,
        rule.mode,
        rule.capacity,
    )


def _typed(period: Any) -> AvailabilityRuleInput:
    """A period a form read (``forms.Period``)."""
    return AvailabilityRuleInput(
        period.weekday,
        period.start_minute,
        period.end_minute,
        period.valid_from,
        period.valid_until,
        None,
        period.kinds,
        period.mode,
        period.capacity,
    )


def _mode_kinds(taken: list[dict[str, Any]]) -> dict[str, set[UUID]]:
    """The kinds a schedule takes in each mode, as the forms of a period name them."""
    return {
        "booked_kinds": {item["kind"].sysid for item in taken if item["taken"].allow_booked},
        "walk_in_kinds": {item["kind"].sysid for item in taken if item["taken"].allow_walk_in},
    }


def _split(rule: Any, period: Any, asked: str) -> tuple[AvailabilityRuleInput, ...]:
    """The period typed over ``rule``; with a day ``asked``, the rule stays as it is until the eve and the typed one holds from it."""
    try:
        day = date.fromisoformat(asked)
    except ValueError:
        return (_typed(period),)
    changed = _typed(replace(period, valid_from=day))
    if rule.valid_from >= day:
        return (changed,)
    return (replace(_kept(rule), valid_until=day - timedelta(days=1)), changed)


def _period_text(period: Any, names: dict[UUID, str]) -> dict[str, Any]:
    """A period for a list: its hours, its mode, its places and the names of the kinds it takes."""
    return {
        "hours": f"{scheduling_forms.clock(period.start_minute)}–{scheduling_forms.clock(period.end_minute)}",
        "mode": period.mode,
        "walk_in": period.mode == WALK_IN,
        "capacity": period.capacity,
        "kinds": [names.get(type_id, gettext("Tipo não disponível")) for type_id in period.appointment_type_ids],
    }


# The field of a period form each key of the service's refusal is about.
PERIOD_FIELDS = {"appointment_type_ids": "kinds"}
# The lines the page of a day offers, at least; a day with more periods gets two beyond them.
DAY_LINES = 4


def _grid_or_404(request: HttpRequest, schedule_id: UUID) -> tuple[Any, tuple[Any, ...]]:
    try:
        schedule = _service().schedule(actor=request.user, schedule_id=schedule_id)
        return schedule, _service().availability(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        raise Http404 from None


def _week(rules: Any, every: tuple[Any, ...], offered: set[UUID], today: date) -> list[dict[str, Any]]:
    """The weekly grid for the page: the seven weekdays, each with its periods and the names of their kinds.

    A period with no kinds takes every kind of the schedule. A kind the schedule no longer takes
    stays listed, marked, until somebody changes the period.
    """
    names = {kind.sysid: kind.name for kind in every}
    days: dict[int, list[dict[str, Any]]] = {weekday: [] for weekday, _label in scheduling_forms.WEEKDAYS}
    for rule in rules:
        days[rule.weekday].append(
            {
                "rule": rule,
                "walk_in": rule.mode == WALK_IN,
                "start": scheduling_forms.clock(rule.start_minute),
                "end": scheduling_forms.clock(rule.end_minute),
                "kinds": [
                    {"name": names.get(type_id, gettext("Tipo não disponível")), "taken": type_id in offered}
                    for type_id in rule.appointment_type_ids
                ],
                "starts": rule.valid_from if rule.valid_from > today else None,
                "until": rule.valid_until,
                "ended": rule.valid_until is not None and rule.valid_until < today,
            }
        )
    return [
        {"number": weekday, "label": label, "periods": days[weekday]} for weekday, label in scheduling_forms.WEEKDAYS
    ]


# The sub-tabs of the configuration of a schedule (#138, #238), in order: the route of each and its
# label. "Grade" is the schedule's own address in Configurações › Agendas.
SCHEDULE_TABS = (
    ("grid", "med_scheduling:settings-schedule", gettext_noop("Grade")),
    ("types", "med_scheduling:settings-schedule-types", gettext_noop("Tipos")),
    ("online", "med_scheduling:settings-schedule-online", gettext_noop("Marcação online")),
    ("access", "med_scheduling:settings-schedule-access", gettext_noop("Acesso")),
)
# The concept whose icon each sub-tab shows (#144).
SCHEDULE_TAB_ICONS = {
    "grid": "week",
    "types": "appointment_type",
    "online": "online_booking",
    "access": "groups",
}
# The sub-tabs only who manages access sees (#195).
MANAGER_TABS = {"access"}


def _schedule_tab_url(tab: str, organization_id: UUID, schedule_id: UUID) -> str:
    name = next(route for code, route, _label in SCHEDULE_TABS if code == tab)
    return reverse(name, args=(organization_id, schedule_id))


def _schedule_tabs(organization_id: UUID, schedule_id: UUID, current: str, *, manager: bool) -> list[dict[str, Any]]:
    return [
        {
            "label": gettext(label),
            "icon": SCHEDULE_TAB_ICONS[code],
            "url": reverse(route, args=(organization_id, schedule_id)),
            "current": code == current,
        }
        for code, route, label in SCHEDULE_TABS
        if manager or code not in MANAGER_TABS
    ]


def _block_day(request: HttpRequest, today: date) -> date:
    """The day the form "Bloquear um dia" comes with: the one the board asked (``?date=``), never before today."""
    try:
        asked = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        return today
    return max(asked, today)


@require_GET
@practice_page
def settings_schedule_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """The weekly grid of a schedule, the first sub-tab of its configuration."""
    return _schedule_page(request, organization_id, schedule_id, "grid")


@practice_page
def schedule_types_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """The kinds of appointment a schedule takes, and the form that chooses them."""
    return _schedule_page(request, organization_id, schedule_id, "types")


def _schedule_form(
    request: HttpRequest,
    organization_id: UUID,
    *,
    schedule: Any,
    form: Any,
    save: Callable[[Any], None],
    done: str,
    back: str,
    template: str,
    in_settings: bool = True,
) -> HttpResponse:
    """A page with one form about a schedule (periods, duration of the slot, block): back to ``back`` once saved.

    A schedule changed since the page opened takes the person back to ``back``, with the schedule as
    it is now; any other refusal comes back on the page with status 400.
    """
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    save(form)
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(form, error, PERIOD_FIELDS)
            except Conflict as error:
                if error.code == "stale_revision":
                    messages.error(request, _schedule_changed())
                    return redirect(back)
                form.add_error(None, conflict_text(error, stale=_schedule_changed()))
            else:
                messages.success(request, done)
                return redirect(back)
    values = {"schedule": schedule, "form": form, "back": back, "idempotency_key": _key(request)}
    context = (
        _settings_context(request, organization_id, "schedules", **values)
        if in_settings
        else _context(request, organization_id, "schedules", **values)
    )
    return render(request, template, context, status=status)


@practice_page
def settings_schedule_periods_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """Add periods to the weekly grid: the days, the hours, the mode and the kinds; only who writes the schedule."""
    schedule, rules = _grid_or_404(request, schedule_id)
    if not schedule.writable:
        raise Http404
    kinds = tuple(kind for kind in _all_kinds(request) if kind.is_active)
    taken = _kinds_of(request, schedule_id, kinds)
    form = scheduling_forms.PeriodsForm(
        request.POST or None,
        initial={"valid_from": dj_timezone.localdate()},
        prefix="periods",
        kinds=[item["kind"] for item in taken],
        existing=rules,
        **_mode_kinds(taken),
    )

    def save(target: Any) -> None:
        # The grid as it is plus the periods typed: the ones that stay keep their rows.
        _service().set_availability(
            actor=request.user,
            schedule_id=schedule_id,
            rules=(*map(_kept, rules), *map(_typed, target.periods)),
            expected_revision=_revision(request),
        )

    return _schedule_form(
        request,
        organization_id,
        schedule=schedule,
        form=form,
        save=save,
        done=gettext("Períodos incluídos na grade semanal."),
        back=_schedule_tab_url("grid", organization_id, schedule_id),
        template="med_scheduling/schedule_periods.html",
    )


@practice_page
def settings_schedule_slot_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """The duration of the slots a schedule offers; only who writes the schedule."""
    schedule, _rules = _grid_or_404(request, schedule_id)
    if not schedule.writable:
        raise Http404
    form = scheduling_forms.SlotForm(
        request.POST or None, prefix="slot", initial={"slot_minutes": schedule.slot_minutes}
    )

    def save(target: Any) -> None:
        _service().update_schedule(
            actor=request.user,
            schedule_id=schedule_id,
            changes=(("slot_minutes", target.cleaned_data["slot_minutes"]),),
            expected_revision=_revision(request),
        )

    return _schedule_form(
        request,
        organization_id,
        schedule=schedule,
        form=form,
        save=save,
        done=gettext("Duração do horário salva. As consultas já marcadas não mudaram."),
        back=_schedule_tab_url("grid", organization_id, schedule_id),
        template="med_scheduling/schedule_slot.html",
    )


@require_GET
@practice_page
def schedule_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """A schedule in the routine: its blocks and its changed days, with the week, "Bloquear um dia" and "Alterar um dia".

    The grid, the kinds, the online booking and the access are in Configurações › Agendas, reached
    by "Configurar esta agenda" by who writes the schedule.
    """
    practice = _practice_or_none(request)
    try:
        schedule = _service().schedule(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if practice is None:
        raise Http404
    if request.method == "GET":
        from skeleton.service_api.search import record_recent_access

        record_recent_access(actor=request.user, concept="med_scheduling.schedule", ref=schedule.sysid)
    zone = ZoneInfo(practice.timezone)
    names = {kind.sysid: kind.name for kind in _all_kinds(request)}
    now = dj_timezone.now()
    blocks = _service().blocks(
        actor=request.user, schedule_id=schedule_id, start=now - timedelta(days=1), end=now + timedelta(days=365)
    )
    return render(
        request,
        "med_scheduling/schedule.html",
        _context(
            request,
            organization_id,
            "schedules",
            schedule=schedule,
            changed_days=[
                {
                    "date": item.date,
                    "periods": [_period_text(window, names) for window in item.windows],
                    "url": _day_change_url(organization_id, schedule, item.date),
                }
                for item in _service().day_exceptions(actor=request.user, schedule_id=schedule_id)
            ],
            day_form=scheduling_forms.DayPickForm(initial={"date": dj_timezone.localdate()}),
            blocks=[
                {"block": block, "start": block.starts_at.astimezone(zone), "end": block.ends_at.astimezone(zone)}
                for block in blocks
            ],
            configure_url=_schedule_tab_url("grid", organization_id, schedule_id) if schedule.writable else "",
        ),
    )


@practice_page
def schedule_block_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """Block a day or some hours of a schedule; only who writes the schedule."""
    practice = _practice_or_none(request)
    try:
        schedule = _service().schedule(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if practice is None or not schedule.writable:
        raise Http404
    zone = ZoneInfo(practice.timezone)
    form = scheduling_forms.BlockForm(
        request.POST or None, prefix="block", initial={"day": _block_day(request, dj_timezone.localdate())}
    )

    def save(target: Any) -> None:
        starts_at, ends_at = target.bounds(zone)
        _service().add_block(
            actor=request.user,
            schedule_id=schedule_id,
            starts_at=starts_at,
            ends_at=ends_at,
            reason=target.cleaned_data["reason"],
            note=target.cleaned_data["note"],
            idempotency_key=_key(request),
        )

    return _schedule_form(
        request,
        organization_id,
        schedule=schedule,
        form=form,
        save=save,
        done=gettext("Bloqueio incluído."),
        back=reverse("med_scheduling:schedule", args=(organization_id, schedule_id)),
        template="med_scheduling/schedule_block.html",
        in_settings=False,
    )


@practice_page
def schedule_online(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """The online booking of a schedule: what is missing on GET; POST saves the window and the kinds offered.

    The button of the checklist (``publish`` "1" or "0") also publishes the schedule on the portal, or
    takes it off, in the same post (#463). The kinds hold for every published schedule, so only who
    changes the practice turns them on or off.
    """
    if request.method != "POST":
        return _schedule_page(request, organization_id, schedule_id, "online")
    here = _schedule_tab_url("online", organization_id, schedule_id)
    try:
        ready = _service().online_readiness(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    form = scheduling_forms.OnlineBookingForm(request.POST, kinds=ready.kinds if ready.kinds_writable else ())
    if not form.is_valid():
        return _schedule_page(request, organization_id, schedule_id, "online", online_form=form)
    values = form.cleaned_data
    publish = {"1": True, "0": False}.get(request.POST.get("publish", ""))
    enabled = values["enabled"] if publish is None else publish
    try:
        with transaction.atomic():
            for kind_id, offered, revision in form.switched():
                _service().update_appointment_type(
                    actor=request.user,
                    type_id=kind_id,
                    changes=(("online_booking", offered),),
                    expected_revision=revision,
                )
            _service().set_online_booking(
                actor=request.user,
                schedule_id=schedule_id,
                enabled=enabled,
                min_notice_hours=values["min_notice_hours"],
                horizon_days=values["horizon_days"],
                offer_waitlist=values["offer_waitlist"],
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        scheduling_forms.apply_service_errors(form, error)
        return _schedule_page(request, organization_id, schedule_id, "online", online_form=form)
    except Conflict as error:
        if error.code != "stale_revision":
            form.add_error(None, conflict_text(error))
            return _schedule_page(request, organization_id, schedule_id, "online", online_form=form)
        # On purpose: the page reopens with the schedule and the kinds as they are now.
        messages.error(request, _schedule_changed())
    else:
        if enabled == ready.published:
            messages.success(request, gettext("Marcação online salva."))
        elif enabled:
            messages.success(request, gettext("Agenda publicada para agendamento online."))
        else:
            messages.success(request, gettext("Agenda fora do agendamento online. As consultas já marcadas continuam."))
    return redirect(here)


def _online_context(request: HttpRequest, organization_id: UUID, schedule: Any, refused: Any) -> dict[str, Any]:
    """The online sub-tab (#463): what a patient needs to book here, each with what solves it, and the form.

    What the portal's app does not tell (no app registered) is not in the list: the page says so.
    """
    ready = _service().online_readiness(actor=request.user, schedule_id=schedule.sysid)
    checks: list[dict[str, Any]] = []
    if ready.portal is not None:
        route = ready.portal.configure_url_name
        checks.append(
            {
                "title": gettext("Portal da clínica"),
                "detail": gettext("A página da clínica está aberta aos pacientes")
                if ready.portal.is_open
                else gettext("Nenhum paciente entra enquanto ele está fechado"),
                "done": ready.portal.is_open,
                "badge": gettext("Ligado") if ready.portal.is_open else gettext("Falta ligar"),
                "url": reverse(route, args=(organization_id,)) if route and not ready.portal.is_open else "",
                "url_label": gettext("Abrir o portal"),
            }
        )
    checks.append(
        {
            "title": gettext("Tipos de atendimento oferecidos"),
            "detail": ngettext(
                "%(count)d tipo desta agenda aparece no portal",
                "%(count)d tipos desta agenda aparecem no portal",
                ready.offered,
            )
            % {"count": ready.offered}
            if ready.offered
            else gettext("Nenhum tipo desta agenda aparece no portal. Ligue abaixo.")
            if ready.kinds_writable
            else gettext("Nenhum tipo desta agenda aparece no portal. Quem administra a clínica escolhe os tipos."),
            "done": bool(ready.offered),
            "badge": gettext("Pronto") if ready.offered else gettext("Falta escolher"),
        }
    )
    checks.append(
        {
            "title": gettext("Esta agenda"),
            "detail": gettext("Aparece no portal com horários de %(notice)d horas a %(horizon)d dias à frente")
            % {"notice": schedule.online_min_notice_hours, "horizon": schedule.online_horizon_days}
            if ready.published
            else gettext("O paciente não a encontra no portal"),
            "done": ready.published,
            "badge": gettext("Publicada") if ready.published else gettext("Falta publicar"),
            "publish": schedule.writable and schedule.is_active,
        }
    )
    if ready.portal is not None:
        checks.append(
            {
                "title": gettext("Endereço para divulgar"),
                "detail": ready.portal.url or gettext("O portal ainda não tem endereço"),
                "done": bool(ready.portal.url),
                "badge": gettext("Pronto") if ready.portal.url else gettext("Falta o endereço"),
                "address": ready.portal.url,
            }
        )
    form = refused or scheduling_forms.OnlineBookingForm(
        kinds=ready.kinds if ready.kinds_writable else (),
        initial={
            "enabled": schedule.online_booking,
            "min_notice_hours": schedule.online_min_notice_hours,
            "horizon_days": schedule.online_horizon_days,
            "offer_waitlist": schedule.offer_waitlist,
        },
    )
    return {
        "online_form": form,
        "ready": ready,
        "checks": checks,
        "checks_done": sum(1 for item in checks if item["done"]),
        "room_kinds": [kind.name for kind in ready.kinds if kind.requires_room],
    }


def _owner_name(request: HttpRequest, schedule: Any) -> str:
    """The professional who always books in the schedule, being its owner; "" for a room or one without a login."""
    if schedule.professional_id is None:
        return ""
    try:
        professional = _service().professional(actor=request.user, professional_id=schedule.professional_id)
    except (NotFound, Forbidden):
        return ""
    return professional.display_name if professional.user_id is not None else ""


def _access_context(request: HttpRequest, schedule_id: UUID, refused: Any) -> dict[str, Any]:
    """The access sub-tab: who books and who only reads, by group name, and the form that changes it."""
    from skeleton.service_api.organizations import OrganizationService

    try:
        access = _service().schedule_access(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    names = {group.sysid: group.name for group in groups}
    form = refused or scheduling_forms.ScheduleAccessForm(
        groups=groups,
        initial={
            "writer_groups": [str(group) for group in access.writer_group_ids],
            "reader_groups": [str(group) for group in access.reader_group_ids],
        },
    )
    return {
        "access": access,
        "access_form": form,
        "writer_names": sorted(names.get(group, gettext("Grupo removido")) for group in access.writer_group_ids),
        "reader_names": sorted(names.get(group, gettext("Grupo removido")) for group in access.reader_group_ids),
    }


@practice_page
def schedule_access_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """Who books in a schedule and who only reads it (#195); only who manages access opens or posts it.

    ``set_schedule_access`` changes the schedule and its calendar together, with the schedule's
    revision as CAS; the people granted by name keep their access.
    """
    from skeleton.service_api.organizations import OrganizationService

    if not _manages_access(request):
        raise Http404
    if request.method != "POST":
        return _schedule_page(request, organization_id, schedule_id, "access")
    here = _schedule_tab_url("access", organization_id, schedule_id)
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = scheduling_forms.ScheduleAccessForm(request.POST, groups=groups)
    if not form.is_valid():
        return _schedule_page(request, organization_id, schedule_id, "access", access_form=form)
    values = form.cleaned_data
    try:
        with transaction.atomic():
            current = _service().schedule_access(actor=request.user, schedule_id=schedule_id)
            _service().set_schedule_access(
                actor=request.user,
                schedule_id=schedule_id,
                writer_group_ids=tuple(UUID(value) for value in values["writer_groups"]),
                reader_group_ids=tuple(UUID(value) for value in values["reader_groups"]),
                writer_user_ids=current.writer_user_ids,
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        scheduling_forms.apply_service_errors(form, error)
        return _schedule_page(request, organization_id, schedule_id, "access", access_form=form)
    except Conflict as error:
        if error.code != "stale_revision":
            form.add_error(None, conflict_text(error))
            return _schedule_page(request, organization_id, schedule_id, "access", access_form=form)
        # On purpose: the page reopens with the access as it is now, so nobody saves over what they did not see.
        messages.error(request, _schedule_changed())
    else:
        messages.success(request, gettext("Acesso da agenda salvo. O calendário dela mudou junto."))
    return redirect(here)


def _schedule_page(
    request: HttpRequest,
    organization_id: UUID,
    schedule_id: UUID,
    tab: str,
    *,
    online_form: Any = None,
    access_form: Any = None,
) -> HttpResponse:
    """A sub-tab of the configuration of a schedule (#138, #238): Grade, Tipos, Marcação online, Acesso.

    Each sub-tab reads only what it shows. Only "Tipos" takes its form here; the grid's periods and
    the duration of the slot have pages of their own, and ``online_form`` and ``access_form`` are the
    refused forms of the online booking and of the access, which ``schedule_online`` and
    ``schedule_access_view`` handle (#158).
    """
    practice = _practice_or_none(request)
    schedule, rules = _grid_or_404(request, schedule_id)
    if practice is None:
        raise Http404
    today = dj_timezone.localdate()
    every = _all_kinds(request)
    kinds = tuple(kind for kind in every if kind.is_active)
    taken = _kinds_of(request, schedule_id, kinds)
    offered = [item["kind"] for item in taken]
    configured = {item["kind"].sysid: item["taken"] for item in taken if item["taken"].configured}
    refused = online_form is not None or access_form is not None
    status = 400 if refused else 200
    context: dict[str, Any] = {
        "schedule": schedule,
        "tab": tab,
        "schedule_tabs": _schedule_tabs(organization_id, schedule_id, tab, manager=_manages_access(request)),
        "idempotency_key": _key(request),
    }
    if request.method == "POST" and not refused and (tab != "types" or not schedule.writable):
        raise Http404
    if tab == "grid":
        context.update(week=_week(rules, every, {kind.sysid for kind in offered}, today))
    elif tab == "types":
        form_class = scheduling_forms.ScheduleTypesForm
        initial: dict[str, Any] = {
            "scope": form_class.CHOSEN if configured else form_class.ALL,
            **{form_class.on(item): item.sysid in configured for item in kinds},
            **{
                form_class.booked(item): configured[item.sysid].allow_booked if item.sysid in configured else True
                for item in kinds
            },
            **{
                form_class.walk_in(item): configured[item.sysid].allow_walk_in if item.sysid in configured else True
                for item in kinds
            },
            **{
                form_class.minutes(item): configured[item.sysid].own_duration
                for item in kinds
                if item.sysid in configured
            },
        }
        form = form_class(request.POST or None, initial=initial, prefix="types", kinds=kinds)
        if request.method == "POST":
            status = 400
            back = _schedule_tab_url("types", organization_id, schedule_id)
            if form.is_valid():
                try:
                    with transaction.atomic():
                        _service().set_schedule_types(
                            actor=request.user,
                            schedule_id=schedule_id,
                            types=tuple(ScheduleTypeInput(*item) for item in form.chosen()),
                            expected_revision=_revision(request),
                        )
                except (NotFound, Forbidden):
                    raise Http404 from None
                except InvalidInput as error:
                    scheduling_forms.apply_service_errors(form, error)
                except Conflict as error:
                    if error.code == "stale_revision":
                        # The page reopens with the schedule as it is now, so nobody saves over what they did not see.
                        messages.error(request, _schedule_changed())
                        return redirect(back)
                    form.add_error(None, conflict_text(error, stale=_schedule_changed()))
                else:
                    messages.success(request, gettext("Tipos de atendimento da agenda salvos."))
                    return redirect(back)
        context.update(taken=taken, every_kind=not configured, types_form=form)
    elif tab == "access":
        context.update(_access_context(request, schedule_id, access_form), owner_name=_owner_name(request, schedule))
    else:
        context.update(_online_context(request, organization_id, schedule, online_form))
    return render(
        request,
        f"med_scheduling/schedule_{tab}.html",
        _settings_context(request, organization_id, "schedules", **context),
        status=status,
    )


@practice_page
def period_edit_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID, rule_id: UUID) -> HttpResponse:
    """Change one period of the weekly grid; only who writes the schedule opens it."""
    schedule, rules = _grid_or_404(request, schedule_id)
    rule = next((item for item in rules if item.sysid == rule_id), None)
    if not schedule.writable or rule is None:
        raise Http404
    others = tuple(item for item in rules if item.sysid != rule_id)
    every = _all_kinds(request)
    taken = _kinds_of(request, schedule_id, tuple(k for k in every if k.is_active))
    offered = [item["kind"] for item in taken]
    offered_ids = {kind.sysid for kind in offered}
    names = {kind.sysid: kind.name for kind in every}
    # Kinds the period lists and the schedule no longer takes: they are not offered, so they leave on saving.
    leaving = [
        names.get(type_id, gettext("Tipo não disponível"))
        for type_id in rule.appointment_type_ids
        if type_id not in offered_ids
    ]
    initial = {
        "weekday": rule.weekday,
        "start": time(rule.start_minute // 60, rule.start_minute % 60),
        "end": time((rule.end_minute // 60) % 24, rule.end_minute % 60),
        "mode": rule.mode,
        "capacity": rule.capacity,
        "kinds": [str(type_id) for type_id in rule.appointment_type_ids if type_id in offered_ids],
        "valid_from": rule.valid_from,
        "valid_until": rule.valid_until,
    }
    form = scheduling_forms.PeriodForm(
        request.POST or None, initial=initial, kinds=offered, existing=others, **_mode_kinds(taken)
    )
    status = 200
    split_from: date | None = None
    if request.method == "POST":
        status = 400
        if form.is_valid():
            wanted = _split(rule, form.period, request.POST.get("split_from", ""))
            sent = (*map(_kept, others), *wanted)
            try:
                with transaction.atomic():
                    _service().set_availability(
                        actor=request.user, schedule_id=schedule_id, rules=sent, expected_revision=_revision(request)
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(form, error, PERIOD_FIELDS)
            except Conflict as error:
                if error.code == "stale_revision":
                    # The grid is shown as it is now: the period may have changed, or left it.
                    messages.error(request, _schedule_changed())
                    return redirect("med_scheduling:settings-schedule", organization_id, schedule_id)
                form.add_error(None, conflict_text(error))
                if error.code == "plan_conflicts":
                    # The change may hold from the day after the last appointment it does not fit.
                    held = _service().availability_conflicts(actor=request.user, schedule_id=schedule_id, rules=sent)
                    zone = ZoneInfo(_practice_or_none(request).timezone)
                    days = [item.appointment.starts_at.astimezone(zone).date() for item in held]
                    split_from = max(days) + timedelta(days=1) if days else None
            else:
                messages.success(request, gettext("Período salvo."))
                return redirect("med_scheduling:settings-schedule", organization_id, schedule_id)
    return render(
        request,
        "med_scheduling/period_edit.html",
        _settings_context(
            request,
            organization_id,
            "schedules",
            schedule=schedule,
            form=form,
            leaving=leaving,
            split_from=split_from,
            period={
                "weekday": dict(scheduling_forms.WEEKDAYS)[rule.weekday],
                "start": scheduling_forms.clock(rule.start_minute),
                "end": scheduling_forms.clock(rule.end_minute),
            },
        ),
        status=status,
    )


def _describe_period_remove(request: HttpRequest, organization_id: UUID, schedule_id: UUID, rule_id: UUID) -> Any:
    schedule, rules = _grid_or_404(request, schedule_id)
    rule = next((item for item in rules if item.sysid == rule_id), None)
    if schedule.writable and rule is None and request.method == "POST":
        # The core describes the POST again (#1279): a period already gone is the view's to say.
        return None
    if not schedule.writable or rule is None:
        raise Http404
    weekday = dict(scheduling_forms.WEEKDAYS)[rule.weekday]
    span = f"{scheduling_forms.clock(rule.start_minute)}–{scheduling_forms.clock(rule.end_minute)}"
    return Confirmation(
        title=gettext("Remover o período da grade"),
        eyebrow=schedule.name,
        subject=f"{weekday} · {span}",
        message=gettext(
            "O período sai da grade semanal: não há mais horários livres nele, inclusive na marcação online. "
            "As consultas já marcadas não mudam."
        ),
        submit_label=gettext("Remover o período"),
        cancel_url=reverse("med_scheduling:settings-schedule", args=(organization_id, schedule_id)),
        hidden={"revision": schedule.revision},
    )


@practice_page
@confirmation_step(_describe_period_remove)
@require_POST
def period_remove(request: HttpRequest, organization_id: UUID, schedule_id: UUID, rule_id: UUID) -> HttpResponse:
    """Take one period out of the weekly grid; the appointments already booked in it do not change."""
    schedule, rules = _grid_or_404(request, schedule_id)
    if not schedule.writable:
        raise Http404
    kept = tuple(item for item in rules if item.sysid != rule_id)
    if len(kept) == len(rules):
        messages.error(request, gettext("Este período já não está na grade."))
        return redirect("med_scheduling:settings-schedule", organization_id, schedule_id)
    try:
        with transaction.atomic():
            _service().set_availability(
                actor=request.user,
                schedule_id=schedule_id,
                rules=tuple(map(_kept, kept)),
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        messages.error(request, _messages_of(error))
    except Conflict as error:
        messages.error(request, conflict_text(error, stale=_schedule_changed()))
    else:
        messages.success(request, gettext("Período removido da grade semanal."))
    return redirect("med_scheduling:settings-schedule", organization_id, schedule_id)


def _day_initial(periods: Any, modes: dict[str, set[UUID]], to_walk_in: bool) -> dict[str, Any]:
    """The lines of the day form filled with the periods the day follows; ``to_walk_in`` turns them all walk-in."""
    initial: dict[str, Any] = {}
    for line, period in enumerate(periods, start=1):
        mode = WALK_IN if to_walk_in else period.mode
        taken = modes["walk_in_kinds" if mode == WALK_IN else "booked_kinds"]
        initial.update(
            {
                f"start_{line}": time(period.start_minute // 60, period.start_minute % 60),
                f"end_{line}": time((period.end_minute // 60) % 24, period.end_minute % 60),
                f"mode_{line}": mode,
                f"capacity_{line}": period.capacity,
                f"kinds_{line}": [str(type_id) for type_id in period.appointment_type_ids if type_id in taken],
            }
        )
    return initial


def _plan_effect(item: Any, zone: ZoneInfo) -> str:
    """What a change of the periods of a day does to one appointment, in the words of the confirmation."""
    hours = _span(item.starts_at, item.ends_at, zone) if item.starts_at and item.ends_at else ""
    texts = {
        "to_walk_in": gettext("Passa para a ordem de chegada das %(hours)s."),
        "to_session": gettext("Continua na ordem de chegada, no período que passa a ser %(hours)s."),
        "to_booked": gettext("É de ordem de chegada, e o período passaria a ter hora marcada."),
        "outside": gettext("Fica fora dos períodos do dia."),
        "arrived": gettext("O paciente já chegou: o período dele não muda mais."),
    }
    return texts.get(item.reason, gettext("A mudança não comporta esta consulta.")) % {"hours": hours}


def _plan_review(request: HttpRequest, schedule_id: UUID, day: date, windows: Any, zone: ZoneInfo) -> dict[str, Any]:
    """The appointments a change of the periods of a day moves, and the ones that refuse it, for the confirmation."""
    found = _service().plan_conflicts(actor=request.user, schedule_id=schedule_id, date=day, windows=windows)
    names = _patient_names(request, [item.appointment.patient_id for item in found])
    items = [
        {
            "row": item.appointment,
            "patient": names.get(item.appointment.patient_id),
            "local": item.appointment.starts_at.astimezone(zone),
            "hours": _span(item.appointment.starts_at, item.appointment.ends_at, zone),
            "effect": _plan_effect(item, zone),
            "blocking": item.blocking,
            "over_capacity": item.over_capacity,
            "kind_not_listed": item.kind_not_listed,
        }
        for item in found
    ]
    return {
        "moves": [item for item in items if not item["blocking"]],
        "blocking": [item for item in items if item["blocking"]],
    }


@practice_page
def day_exception_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID) -> HttpResponse:
    """Change the periods of one day of a schedule, or take the day back to the weekly grid.

    A change that moves appointments already booked is shown first (which ones, and which refuse
    it) and is made only when confirmed with that list. Only who writes the schedule opens the page.
    """
    practice = _practice_or_none(request)
    try:
        schedule = _service().schedule(actor=request.user, schedule_id=schedule_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if practice is None or not schedule.writable:
        raise Http404
    day = _day_param(request)
    zone = ZoneInfo(practice.timezone)
    past = day < dj_timezone.localdate()
    here = "{}?{}".format(request.path, urlencode({"date": day.isoformat()}))
    try:
        periods = _service().day_plan(actor=request.user, schedule_id=schedule_id, start_date=day, end_date=day)
    except (NotFound, Forbidden):
        raise Http404 from None
    every = _all_kinds(request)
    taken = _kinds_of(request, schedule_id, tuple(kind for kind in every if kind.is_active))
    modes = _mode_kinds(taken)
    options: dict[str, Any] = {
        "lines": max(DAY_LINES, len(periods) + 2),
        "kinds": [item["kind"] for item in taken],
        **modes,
    }
    prefilled = request.method == "GET" and request.GET.get("mode") == WALK_IN
    form = scheduling_forms.DayForm(initial=_day_initial(periods, modes, prefilled), **options)
    review: dict[str, Any] | None = None
    action, carried, status = "", [], 200
    if request.method == "POST":
        action = request.POST.get("form", "")
        if past or action not in ("change", "clear"):
            raise Http404
        confirmed = request.POST.get("step") == "confirm"
        seen = tuple(_uuid_or_404(value) for value in request.POST.getlist("affected"))
        windows: tuple[DayWindowInput, ...] | None = None
        status = 400
        if action == "change":
            form = scheduling_forms.DayForm(request.POST, **options)
            if form.is_valid():
                windows = tuple(
                    DayWindowInput(item.start_minute, item.end_minute, item.mode, item.capacity, item.kinds)
                    for item in form.periods
                )
        if action == "clear" and request.POST.get("confirmed") != "1":
            # What changes, before it changes (#160): the day's own periods go away.
            return confirmation_page(
                request,
                Confirmation(
                    title=gettext("Voltar à grade semanal"),
                    eyebrow=schedule.name,
                    subject=f"{day:%d/%m/%Y}",
                    message=gettext(
                        "Os períodos próprios deste dia saem, e o dia volta a seguir a grade semanal. "
                        "Uma consulta que não couber na grade impede a troca, e a página mostra qual."
                    ),
                    submit_label=gettext("Voltar à grade semanal"),
                    cancel_url=here,
                    hidden={"form": "clear", "confirmed": "1", "revision": request.POST.get("revision", "")},
                ),
            )
        if action == "clear" or windows is not None:
            call: dict[str, Any] = {
                "actor": request.user,
                "schedule_id": schedule_id,
                "date": day,
                "expected_revision": _revision(request),
                "convert_existing": confirmed,
                "expected_affected": seen if confirmed else None,
            }
            try:
                with transaction.atomic():
                    if action == "change":
                        _service().set_day_exception(windows=windows, **call)
                    else:
                        _service().clear_day_exception(**call)
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                if action == "clear":
                    messages.error(request, _messages_of(error))
                    return redirect(here)
                scheduling_forms.apply_service_errors(form, error)
            except Conflict as error:
                if error.code == "stale_revision":
                    # The day is shown as it is now, so nobody saves over what they did not see.
                    messages.error(request, _schedule_changed())
                    return redirect(here)
                if error.code not in ("plan_conflicts", "plan_changed"):
                    messages.error(request, conflict_text(error))
                    return redirect(here)
                review = _plan_review(request, schedule_id, day, windows, zone)
                if not (review["moves"] or review["blocking"]):
                    # What held the change is gone meanwhile: the same form goes through now.
                    messages.error(request, gettext("As consultas deste dia mudaram. Salve de novo."))
                    review = None
                else:
                    review["again"] = confirmed
                    status = 400 if review["blocking"] else 200
                    # The periods typed go along with the confirmation, as they were sent.
                    carried = [
                        (name, value) for name in form.fields for value in request.POST.getlist(name) if value != ""
                    ]
            else:
                if action == "clear":
                    messages.success(request, gettext("O dia voltou a seguir a grade semanal."))
                else:
                    messages.success(request, gettext("Períodos do dia salvos."))
                if confirmed and seen:
                    messages.info(
                        request,
                        ngettext(
                            "%(count)d consulta passou para a ordem de chegada do período.",
                            "%(count)d consultas passaram para a ordem de chegada do período.",
                            len(seen),
                        )
                        % {"count": len(seen)},
                    )
                return redirect(
                    "{}?{}".format(reverse("med_scheduling:day", args=(organization_id,)), urlencode({"date": day}))
                )
    names = {kind.sysid: kind.name for kind in every}
    current = [
        {
            **_period_text(period, names),
            "taken": period.taken,
            "occupancy": _occupancy(period.capacity, period.taken, period.planned_minutes, period.open_minutes),
        }
        for period in periods
    ]
    walk_in_url = ""
    if request.method == "GET" and not past and not prefilled and any(period.mode != WALK_IN for period in periods):
        walk_in_url = f"{here}&{urlencode({'mode': WALK_IN})}"
    return render(
        request,
        "med_scheduling/day_exception.html",
        _context(
            request,
            organization_id,
            "schedules",
            schedule=schedule,
            day=day,
            past=past,
            changed=any(period.is_exception for period in periods),
            current=current,
            form=form,
            lines=form.lines(),
            prefilled=prefilled,
            walk_in_url=walk_in_url,
            here=here,
            review=review,
            action=action,
            carried=carried,
        ),
        status=status,
    )


def _describe_block_remove(request: HttpRequest, organization_id: UUID, schedule_id: UUID, block_id: UUID) -> Any:
    try:
        schedule = _service().schedule(actor=request.user, schedule_id=schedule_id)
        now = dj_timezone.now()
        blocks = _service().blocks(
            actor=request.user, schedule_id=schedule_id, start=now - timedelta(days=1), end=now + timedelta(days=365)
        )
    except (NotFound, Forbidden):
        raise Http404 from None
    block = next((item for item in blocks if item.sysid == block_id), None)
    if not schedule.writable or block is None:
        raise Http404
    start, end = dj_timezone.localtime(block.starts_at), dj_timezone.localtime(block.ends_at)
    return Confirmation(
        title=gettext("Remover o bloqueio"),
        eyebrow=schedule.name,
        subject=f"{start:%d/%m/%Y %H:%M}–{end:%H:%M}",
        message=gettext("Os horários do bloqueio voltam a ficar livres para marcar, inclusive pela marcação online."),
        submit_label=gettext("Remover o bloqueio"),
        cancel_url=reverse("med_scheduling:schedule", args=(organization_id, schedule_id)),
        hidden={"revision": block.revision},
    )


@practice_page
@confirmation_step(_describe_block_remove)
@require_POST
def block_remove(request: HttpRequest, organization_id: UUID, schedule_id: UUID, block_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            _service().remove_block(actor=request.user, block_id=block_id, expected_revision=_revision(request))
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, conflict_text(error))
    return redirect("med_scheduling:schedule", organization_id, schedule_id)


def _profile_groups(request: HttpRequest, form_class: Any) -> dict[str, list[str]]:
    """The groups of the suite's access profiles of each field of ``form_class`` (``profile_defaults``, #181).

    The organization keeps one group per profile once the profile's app is active; a profile
    without its group yet (its app was never active here) gives nothing.
    """
    from skeleton.service_api.access import AccessService

    access = AccessService()
    found = {}
    for field, profile_ids in form_class.profile_defaults.items():
        groups = (access.profile_group(actor=request.user, profile_id=profile_id) for profile_id in profile_ids)
        found[field] = [str(group.sysid) for group in groups if group is not None]
    return found


def _profile_initial(request: HttpRequest, form_class: Any) -> dict[str, list[str]]:
    """The groups of the suite's access profiles a form comes with, checked; a posted form keeps what was posted."""
    return {} if request.method == "POST" else _profile_groups(request, form_class)


def _setup_flow(request: HttpRequest, code: str) -> Any:
    """The clinic setup assistant at the step ``code`` (#242); 404 for who does not manage the access."""
    try:
        return PatientService().setup_flow(actor=request.user, current=code)
    except Forbidden:
        raise Http404 from None


def _setup_page(
    request: HttpRequest,
    organization_id: UUID,
    code: str,
    template: str,
    *,
    status: int = 200,
    **values: Any,
) -> HttpResponse:
    flow = values.pop("flow", None) or _setup_flow(request, code)
    return render(
        request,
        template,
        _context(request, organization_id, "settings", setup_flow=flow, idempotency_key=_key(request), **values),
        status=status,
    )


def _setup_gate(request: HttpRequest, organization_id: UUID, code: str) -> tuple[Any, HttpResponse | None]:
    """The flow at ``code`` and, while a step before it is pending, the way back to that step."""
    flow = _setup_flow(request, code)
    if flow.blocked and flow.pending is not None:
        messages.info(request, gettext("Conclua primeiro o passo “%(step)s”.") % {"step": flow.pending.label})
        return flow, redirect(flow.pending.url_name, organization_id)
    return flow, None


@practice_page
def setup_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Consultório" of the clinic setup: the practice and who reads and manages its configuration."""
    from skeleton.service_api.organizations import OrganizationService

    flow, gate = _setup_gate(request, organization_id, "med_scheduling.practice")
    if gate is not None:
        return gate
    practice = _practice_or_none(request)
    if practice is not None:
        return _setup_page(
            request,
            organization_id,
            "med_scheduling.practice",
            "med_scheduling/setup.html",
            flow=flow,
            practice=practice,
        )
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = scheduling_forms.SetupForm(
        request.POST or None,
        groups=groups,
        initial={"practice_name": gettext("Consultório"), **_profile_initial(request, scheduling_forms.SetupForm)},
    )
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            try:
                with transaction.atomic():
                    _service().setup(
                        actor=request.user,
                        practice_name=values["practice_name"],
                        timezone=values["timezone"],
                        reader_group_ids=tuple(UUID(value) for value in values["reader_groups"]),
                        manager_group_ids=tuple(UUID(value) for value in values["manager_groups"]),
                        idempotency_key=f"page-setup-{organization_id}",
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(form, error)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                return _after_setup(request, organization_id, gettext("Consultório criado."))
    return _setup_page(
        request,
        organization_id,
        "med_scheduling.practice",
        "med_scheduling/setup.html",
        status=status,
        flow=flow,
        form=form,
        practice=None,
    )


def _setup_list_step(
    request: HttpRequest,
    organization_id: UUID,
    code: str,
    *,
    form: Any,
    save: Callable[[Any], None],
    done: str,
    template: str,
    context: dict[str, Any],
) -> HttpResponse:
    """A step of the clinic setup that adds items one at a time (professionals, kinds, schedules).

    Each item saved comes back to the step, which lists what exists; "Continuar" shows once the
    step is done.
    """
    flow, gate = _setup_gate(request, organization_id, code)
    if gate is not None:
        return gate
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    save(form)
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(form, error, PERIOD_FIELDS)
            except Conflict as error:
                form.add_error(None, conflict_text(error))
            else:
                messages.success(request, done)
                return redirect(request.path)
    return _setup_page(request, organization_id, code, template, status=status, flow=flow, form=form, **context)


@practice_page
def setup_professionals_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Profissionais": who sees patients, each linked to a person of the organization."""
    from skeleton.service_api.organizations import OrganizationService

    _, gate = _setup_gate(request, organization_id, "med_scheduling.professionals")
    if gate is not None:
        return gate
    _writable_practice(request)
    members = OrganizationService().members(actor=request.user, page_size=100).items
    form = scheduling_forms.ProfessionalForm(
        request.POST or None, prefix="professional", members=members, with_schedule=False
    )

    def save(target: Any) -> None:
        values = dict(target.cleaned_data)
        member = values.pop("member")
        values.pop("create_schedule", None)
        _service().register_professional(
            actor=request.user,
            membership_user_id=UUID(member) if member else None,
            idempotency_key=_key(request),
            **values,
        )

    return _setup_list_step(
        request,
        organization_id,
        "med_scheduling.professionals",
        form=form,
        save=save,
        done=gettext("Profissional cadastrado. Cadastre outro ou continue."),
        template="med_scheduling/setup_professionals.html",
        context={"professionals": _service().professionals(actor=request.user)},
    )


@practice_page
def setup_types_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Tipos de atendimento": what is booked; the first one comes suggested as "Consulta"."""
    _, gate = _setup_gate(request, organization_id, "med_scheduling.types")
    if gate is not None:
        return gate
    _writable_practice(request)
    listed = _priced_types(request, active_only=True)
    suggested = {} if listed["types"] else {"name": gettext("Consulta"), "duration_minutes": 30}
    form = scheduling_forms.TypeForm(
        request.POST or None,
        prefix="type",
        initial=suggested,
        prices=_service().type_prices(actor=request.user),
    )
    return _setup_list_step(
        request,
        organization_id,
        "med_scheduling.types",
        form=form,
        save=lambda target: _add_type(request, target),
        done=gettext("Tipo de atendimento cadastrado. Cadastre outro, como o retorno, ou continue."),
        template="med_scheduling/setup_types.html",
        context=listed,
    )


@practice_page
def setup_schedules_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The step "Agendas e horários": the schedule of each professional and its weekly hours, in one form."""
    _, gate = _setup_gate(request, organization_id, "med_scheduling.schedules")
    if gate is not None:
        return gate
    if not _manages_access(request):
        raise Http404
    schedules = _service().schedules(actor=request.user)
    with_schedule = {item.professional_id for item in schedules}
    professionals = [item for item in _service().professionals(actor=request.user) if item.sysid not in with_schedule]
    form = scheduling_forms.SetupScheduleForm(
        request.POST or None,
        initial={"valid_from": dj_timezone.localdate(), "weekdays": ["0", "1", "2", "3", "4"]},
        prefix="schedule",
        professionals=professionals,
    )
    names = {item.sysid: item.display_name for item in professionals}

    def save(target: Any) -> None:
        professional_id = UUID(target.cleaned_data["professional"])
        groups = _profile_groups(request, scheduling_forms.ScheduleForm)
        created = _service().create_schedule(
            actor=request.user,
            name=names[professional_id][:120],
            professional_id=professional_id,
            writer_group_ids=tuple(UUID(value) for value in groups["writer_groups"]),
            reader_group_ids=tuple(UUID(value) for value in groups["reader_groups"]),
            idempotency_key=_key(request),
        )
        _service().set_availability(
            actor=request.user,
            schedule_id=created.sysid,
            rules=tuple(map(_typed, target.periods)),
            expected_revision=created.revision,
        )

    grids = {
        grid.schedule_id: grid.rules
        for grid in _service().availabilities(actor=request.user, schedule_ids=tuple(item.sysid for item in schedules))
    }
    rows = []
    for item in schedules:
        rules = grids.get(item.sysid, ())
        rows.append(
            {
                "schedule": item,
                "periods": [
                    f"{dict(scheduling_forms.WEEKDAYS)[rule.weekday]} "
                    f"{scheduling_forms.clock(rule.start_minute)}–{scheduling_forms.clock(rule.end_minute)}"
                    for rule in rules
                ],
            }
        )
    return _setup_list_step(
        request,
        organization_id,
        "med_scheduling.schedules",
        form=form,
        save=save,
        done=gettext("Agenda criada com a grade semanal."),
        template="med_scheduling/setup_schedules.html",
        context={"rows": rows, "pending_professionals": professionals},
    )


# ------------------------------------------------------------------------------- patient page


@practice_page
def patient_section(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """The "Consultas" tab of the patient page."""
    practice = _practice_or_none(request)
    try:
        patient = PatientService().header(actor=request.user, patient_id=patient_id)
        tabs = PatientService().page_tabs(actor=request.user, patient_id=patient_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    navigation = []
    for tab in tabs:
        try:
            url = reverse(tab.url_name, args=(organization_id, patient_id))
        except NoReverseMatch:
            continue
        navigation.append(
            {"label": tab.label, "icon": tab.icon, "url": url, "current": tab.code == "med_scheduling.appointments"}
        )
    # The patient header is the one of med_patients (#136); this tab adds its main action.
    book_url = f"{reverse('med_scheduling:book', args=(organization_id,))}?{urlencode({'patient': patient.sysid})}"
    actions = [{"label": gettext("Marcar consulta"), "url": book_url, "primary": True, "icon": "booking"}]
    try:
        rows = list(_service().appointments(actor=request.user, patient_id=patient_id, page_size=100).items)
    except (Forbidden, NotFound):
        rows = []
    zone = ZoneInfo(practice.timezone if practice else "UTC")
    rows.sort(key=lambda row: row.starts_at, reverse=True)
    return render(
        request,
        "med_scheduling/patient_section.html",
        _context(
            request,
            organization_id,
            "day",
            patient=patient,
            patient_header=patient,
            header_actions=actions,
            tabs=navigation,
            rows=[
                {
                    "row": row,
                    "local": row.starts_at.astimezone(zone),
                    "walk_in": row.mode == WALK_IN,
                    "hours": _span(row.starts_at, row.ends_at, zone),
                }
                for row in rows
            ],
        ),
    )


@require_GET
@practice_page
def patient_book(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """ "Marcar consulta" of the patient's header (#461, slot ``med_patients.actions``): the booking page with the patient.

    A slot's route gets only the patient's ``sysid`` in its path; the booking page reads it as a parameter.
    """
    try:
        PatientService().summary(actor=request.user, patient_id=patient_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return redirect(
        f"{reverse('med_scheduling:book', args=(organization_id,))}?{urlencode({'patient': str(patient_id)})}"
    )


def _after_setup(request: HttpRequest, organization_id: UUID, done_text: str) -> HttpResponse:
    """After this app's step of the clinic setup (#242): on to the assistant, which opens the next pending step."""
    messages.success(request, done_text)
    return redirect("med_patients:clinic_setup", organization_id)
