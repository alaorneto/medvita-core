"""Booking and rescheduling (#130, #238, #462): the next free times of several days, then the patient, and done.

Every read and write goes through SchedulingService and PatientService. What is typed about a patient goes
by ``POST``, never in an address; a new patient registered on the page is saved with the appointment or not at all.
"""

from __future__ import annotations

import json
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone as dj_timezone
from django.utils.http import urlencode
from django.utils.translation import gettext, gettext_noop

from applications.med_patients.service_api import PatientService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from . import common
from . import forms as scheduling_forms
from .service_api import WARNINGS
from .views import (
    BACK_LISTS,
    WALK_IN,
    WARNING_SUBMIT,
    _acknowledged,
    _active_kinds,
    _all_kinds,
    _arrival_text,
    _context,
    _coverage_label,
    _key,
    _kind_names,
    _kinds_of,
    _list_url,
    _manages_access,
    _messages_of,
    _occupancy,
    _patient_names,
    _phones,
    _practice_or_none,
    _professional_name,
    _professionals_of,
    _revision,
    _service,
    _span,
    _uuid_or_404,
    _uuid_or_none,
    conflict_text,
    day_heading,
    practice_page,
)

# The field of the booking page each refusal of the service is about.
BOOKING_FIELDS = {
    "slot_unavailable": "slot",
    "mode_mismatch": "slot",
    "session_full": "slot",
    "room_unavailable": "slot",
    "type_not_allowed": "appointment_type",
}
FIT_IN_LABEL = gettext_noop("Encaixar às %(time)s")
# What the submit button of the slot picker says for the choice made (#130): a time, or a walk-in period.
BOOK_LABELS = (
    gettext_noop("Marcar para %(day)s às %(time)s"),
    gettext_noop("Marcar para %(day)s, ordem de chegada %(hours)s"),
)
REGISTER_LABELS = (
    gettext_noop("Cadastrar e marcar para %(day)s às %(time)s"),
    gettext_noop("Cadastrar e marcar para %(day)s, ordem de chegada %(hours)s"),
)
MOVE_LABELS = (
    gettext_noop("Remarcar para %(day)s às %(time)s"),
    gettext_noop("Remarcar para %(day)s, ordem de chegada %(hours)s"),
)

# How many days with something free the booking and the reschedule show at once, and how far they read at a time.
OFFER_DAYS = 6
OFFER_WINDOW = 31


def offered_days(
    request: HttpRequest,
    schedule_id: UUID,
    item: dict[str, Any],
    day: date,
    minutes: int | None,
    zone: ZoneInfo,
    picked: str,
    labels: tuple[str, str],
) -> dict[str, Any]:
    """The next free times of a schedule for a kind (#462): the day asked and the next ones that offer something.

    The day asked always comes, with what keeps the kind out of its periods; the others only when there is
    something to choose. Two reads for the first month and, only when it holds too few days, two more
    up to the reach of the service. ``more`` is the day "Ver mais dias" goes on from.
    """
    from .service_api import MAX_SLOT_DAYS

    today, days = dj_timezone.localdate(), []
    start, last = day, day + timedelta(days=MAX_SLOT_DAYS - 1)
    while start <= last and len(days) < OFFER_DAYS:
        end = min(start + timedelta(days=OFFER_WINDOW - 1), last)
        found = _service().available_slots(
            actor=request.user,
            schedule_id=schedule_id,
            start_date=start,
            end_date=end,
            appointment_type_id=item["kind"].sysid,
            duration_minutes=minutes,
        )
        periods = _service().day_plan(actor=request.user, schedule_id=schedule_id, start_date=start, end_date=end)
        slots: dict[date, list[Any]] = {}
        for slot in found:
            slots.setdefault(slot.starts_at.astimezone(zone).date(), []).append(slot)
        plans: dict[date, list[Any]] = {}
        for period in periods:
            plans.setdefault(period.day, []).append(period)
        for when in sorted({*plans, *([day] if start == day else [])}):
            plan = _booking_plan(plans.get(when, []), slots.get(when, []), item, when, zone, picked, labels)
            if when == day or any(period["offer"] or period["slots"] for period in plan):
                days.append({"day": when, "heading": day_heading(when, today), "plan": plan})
            if len(days) == OFFER_DAYS:
                break
        start = end + timedelta(days=1)
    first = next(
        (
            (entry["day"], period["slots"][0]["label"] if period["slots"] else "")
            for entry in days
            for period in entry["plan"]
            if period["slots"] or period["offer"]
        ),
        None,
    )
    return {
        "days": days,
        "first": first,
        "more": (days[-1]["day"] + timedelta(days=1)).isoformat() if len(days) == OFFER_DAYS else "",
        "today": today.isoformat() if day > today else "",
    }


def _first_text(first: tuple[date, str] | None, name: str) -> str:
    """ "O primeiro com a Dra. Ana é hoje, às 11:30.": what the desk answers on the phone before anything else."""
    if first is None:
        return gettext("Nenhum horário livre com %(name)s nos próximos dois meses.") % {"name": name}
    day, hour = first
    heading = day_heading(day, dj_timezone.localdate())
    values = {"name": name, "day": heading[:1].lower() + heading[1:], "time": hour}
    if not hour:
        return gettext("O primeiro com %(name)s é %(day)s, por ordem de chegada.") % values
    return gettext("O primeiro com %(name)s é %(day)s, às %(time)s.") % values


def _booking_plan(
    periods: Any,
    slots: Any,
    item: dict[str, Any],
    day: date,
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
    picked_at, picked_mode = slot_value(picked or "")
    now, on_day = dj_timezone.now(), f"{day:%d/%m}"
    result = []
    for period in periods:
        walk_in = period.mode == WALK_IN
        listed = not period.appointment_type_ids or kind.sysid in period.appointment_type_ids
        free = []
        for slot in slots:
            if walk_in or not period.starts_at <= slot.starts_at < period.ends_at:
                continue
            hour = f"{slot.starts_at.astimezone(zone):%H:%M}"
            free.append(
                {
                    "value": slot.starts_at.isoformat(),
                    # The accessible name: the hour at the practice, not the UTC instant of the value (#217).
                    "label": hour,
                    "picked": picked_mode == "booked" and slot.starts_at == picked_at,
                    "submit": gettext(labels[0]) % {"day": on_day, "time": hour},
                }
            )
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
            note = gettext("Período lotado. Para incluir o paciente mesmo assim, marque o encaixe.")
        elif not walk_in and not free:
            note = gettext("Nenhum horário livre neste período para esta duração.")
        hours = f"{scheduling_forms.clock(period.start_minute)}–{scheduling_forms.clock(period.end_minute)}"
        result.append(
            {
                "hours": hours,
                "submit": gettext(labels[1]) % {"day": on_day, "hours": hours},
                "mode": period.mode,
                "walk_in": walk_in,
                "full": walk_in and period.is_full,
                "occupancy": _occupancy(period.capacity, period.taken, period.planned_minutes, period.open_minutes)
                if walk_in
                else "",
                "offer": offer,
                "value": scheduling_forms.BookForm.walk_in_value(period.starts_at) if walk_in else "",
                "picked": walk_in and picked_mode == WALK_IN and period.starts_at == picked_at,
                "slots": free,
                "note": note,
            }
        )
    return result


def _picked_submit(days: list[dict[str, Any]], fallback: str) -> str:
    """What the submit button says for the choice the page came with; ``fallback`` without one."""
    for entry in days:
        for period in entry["plan"]:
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
    return slot_value(values["slot"])


def slot_value(slot: str) -> tuple[datetime | None, str]:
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
    """The full registration of the patients app, back to this booking with what it carries.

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


def _may_register(request: HttpRequest) -> bool:
    """Whether the person registers patients: the short registration is offered only to them."""
    try:
        return any(item.writable for item in PatientService().registries(actor=request.user))
    except (Forbidden, NotFound):
        return False


def _booking_coverages(request: HttpRequest, patient: Any, day: date) -> tuple[Any, ...]:
    """The patient's health plan cards valid on the day the booking asks (#207), read by the service."""
    if patient is None:
        return ()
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


def _patient_or_404(request: HttpRequest, value: str) -> Any:
    if not value:
        return None
    try:
        return PatientService().summary(actor=request.user, patient_id=UUID(value))
    except (NotFound, InvalidInput, ValueError):
        raise Http404 from None


def _asked_day(data: Any, today: date) -> date:
    from django import forms
    from django.core.exceptions import ValidationError

    try:
        return forms.DateField().clean(data.get("day") or "") or today
    except ValidationError:
        return today


def _now_values(today: date) -> dict[str, str]:
    """What "Encaixar agora" fills in (#462): today, the next five minutes, out of the grid and already here."""
    now = dj_timezone.localtime() + timedelta(minutes=5)
    rounded = now - timedelta(minutes=now.minute % 5)
    clock = f"{rounded:%H:%M}" if rounded.date() == today else f"{now:%H:%M}"
    return {"day": today.isoformat(), "fit_in": "on", "fit_in_time": clock, "arrived": "on"}


class _Refused(Exception):
    """The registration of the new patient was refused: nothing of the booking stays."""


# The steps of the page that only bring the form again: the patient chosen, the short registration and the way back.
FORM_STEPS = ("patient", "new", "search")


@practice_page
def book_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Booking (#130, #462): the next free times first, over several days; then who the patient is, and done.

    The first form asks for the schedule, the kind and the day to start from, by ``GET``. The second books: the
    time (or a fit-in out of the grid), the patient, searched or registered right there with the name, and the
    details. ``now=1`` ("Encaixar agora") opens with today, the time and the arrival filled in: only the patient
    is missing. Nothing typed about the patient goes in the address.
    """
    practice = _practice_or_none(request)
    if practice is None:
        raise Http404
    posted = request.method == "POST"
    step = request.POST.get("step", "") if posted else ""
    # A look-alike chosen instead of the new registration is the patient of the booking.
    patient_id = request.POST.get("use") or request.GET.get("patient") or request.POST.get("patient") or ""
    booking = posted and step not in FORM_STEPS and not request.POST.get("use")
    registering = step == "new" or (booking and request.POST.get("registering") == "1")
    entry_id = request.GET.get("entry") or request.POST.get("entry") or ""
    # From "Retornos a marcar" (#203): the request, read for who books in its schedule.
    return_id = request.GET.get("return_request") or request.POST.get("return_request") or ""
    asked_return = None
    if return_id:
        try:
            asked_return = _service().return_request(actor=request.user, request_id=_uuid_or_404(return_id))
        except (NotFound, Forbidden):
            raise Http404 from None
    patient = None if registering else _patient_or_404(request, patient_id)
    schedules = _service().schedules(actor=request.user)
    asked = request.POST if posted else request.GET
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
    schedule = schedule or writable[0]
    every = _kinds_of(request, schedule.sysid, active)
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
    changed = bool(asked.get("types_of") and asked.get("types_of") != str(schedule.sysid))
    dropped = changed and wanted not in {str(item["kind"].sysid) for item in offered}
    if dropped:
        wanted = ""
    refresh = not posted and (dropped or asked.get("step") == "schedule" or bool(entry_kind and not offered))
    first = offered[0] if offered else None
    if asked.get("slot", "").startswith(scheduling_forms.BookForm.WALK_IN_PREFIX):
        # The page came for a walk-in period: the kind suggested is one the schedule takes that way.
        first = next((item for item in offered if item["taken"].allow_walk_in), first)
    selected = next((item for item in offered if str(item["kind"].sysid) == wanted), None if dropped else first)
    suggested = selected["minutes"] if selected else None
    today = dj_timezone.localdate()
    # A kind seen only by order of arrival has no time to fit in at: the page shows the periods instead.
    now_mode = asked.get("now") == "1" and selected is not None and selected["taken"].allow_booked
    # What the full registration carries back: where the booking was, never who or why.
    carried = {name: asked.get(name, "")[:80] for name in ("schedule", "day", "slot", "arrived") if asked.get(name)}
    initial: dict[str, Any] = {
        "schedule": str(schedule.sysid),
        "day": asked.get("day") or today,
        "appointment_type": wanted,
        "duration": suggested,
        "suggested_duration": suggested,
    }
    # A duration nobody typed follows the kind: empty, or still the one the page had suggested.
    typed, before = (asked.get(name, "").strip() for name in ("duration", "suggested_duration"))
    data = None
    if refresh:
        # Only the form follows the schedule: the day and a typed duration stay, and no time is shown yet.
        if typed and typed != before:
            initial["duration"] = typed
    else:
        data = asked.copy()
        data["schedule"] = asked.get("schedule") or str(schedule.sysid)
        if not data.get("appointment_type") and selected is not None:
            data["appointment_type"] = str(selected["kind"].sysid)
        if not data.get("day"):
            data["day"] = today.isoformat()
        if not typed or (not posted and typed == before):
            data["duration"] = "" if suggested is None else str(suggested)
        data["suggested_duration"] = "" if suggested is None else str(suggested)
        if now_mode and not posted:
            data.update({name: value for name, value in _now_values(today).items() if name not in request.GET})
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
    coverages = _booking_coverages(request, patient, _asked_day(asked, today))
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
    newcomer = scheduling_forms.NewPatientForm(
        request.POST if booking and registering else None,
        prefix="new",
    )
    offer: dict[str, Any] | None = None
    chosen: dict[str, Any] | None = None
    warning: dict[str, str] | None = None
    duplicates: tuple[Any, ...] = ()
    acknowledged: tuple[str, ...] = ()
    status = 200
    zone = ZoneInfo(practice.timezone)
    if data is not None and form.is_valid() and selected is not None:
        # A copy: an error added below takes its field out of cleaned_data, and the page still needs the value.
        values = dict(form.cleaned_data)
        schedule_id, type_id = UUID(values["schedule"]), UUID(values["appointment_type"])
        duration = values["duration"] or suggested
        if booking:
            status = 400
            starts_at, mode = _asked_slot(values, zone)
            acknowledged = _acknowledged(request)
            # On the day: an arrival is only registered on the day of the appointment (#158).
            early = values["arrived"] and starts_at is not None and starts_at.astimezone(zone).date() != today
            if patient is None and not registering:
                form.add_error(None, gettext("Escolha o paciente, ou cadastre um paciente novo."))
            if starts_at is None:
                form.add_error("slot", gettext("Escolha um horário, ou um período de ordem de chegada."))
            elif early:
                form.add_error(
                    "arrived",
                    gettext("A chegada só é registrada no dia da consulta. Marque para hoje, ou desmarque a chegada."),
                )
            if registering and newcomer.is_valid() and request.POST.get("register_anyway") != "1":
                duplicates = () if _sent_before(request) else _alike(request, newcomer.cleaned_data)
            if not form.errors and not duplicates and (not registering or newcomer.is_valid()):
                try:
                    with transaction.atomic():
                        who = _register_patient(request, newcomer) if registering else patient.sysid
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
                                patient_id=who,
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
                except _Refused:
                    pass  # The errors are in the fields of the new patient.
                except (Forbidden, NotFound):
                    raise Http404 from None
                except InvalidInput as error:
                    scheduling_forms.apply_service_errors(form, error, {"coverage_id": "coverage"})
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
                else:
                    return _booked(request, organization_id, appointment, values, registering=registering, zone=zone)
        labels = REGISTER_LABELS if registering else BOOK_LABELS
        offer = offered_days(request, schedule_id, selected, values["day"], duration, zone, values["slot"], labels)
        plain = gettext("Cadastrar e marcar") if registering else gettext("Marcar consulta")
        chosen = {
            "kind": selected["kind"],
            "suggested": suggested,
            "minutes": duration,
            "day": values["day"],
            # The arrival is asked on the day only; one already ticked stays on the page, to be unticked.
            "arrival": values["day"] == today or values["arrived"],
            "schedule_id": schedule_id,
            "first": _first_text(offer["first"], _schedule_person(request, schedule)),
        }
        chosen["submit"] = chosen["slot_submit"] = _picked_submit(offer["days"], plain)
        if values["fit_in"] and values["fit_in_time"]:
            # The time a fit-in is booked at is the one typed for it, whatever free time is picked (#205).
            chosen["submit"] = gettext(FIT_IN_LABEL) % {"time": f"{values['fit_in_time']:%H:%M}"}
        kept = {
            "patient": patient.sysid if patient else "",
            "entry": entry_id,
            "return_request": return_id,
            "revision": request.GET.get("revision") or request.POST.get("revision") or "",
            "schedule": schedule_id,
            "appointment_type": type_id,
            "duration": duration or "",
            "suggested_duration": "" if suggested is None else suggested,
        }
        kept = {name: value for name, value in kept.items() if value not in ("", None)}
        for name in ("more", "today"):
            if offer[name]:
                offer[f"{name}_url"] = "?" + urlencode({**kept, "day": offer[name]})
        offer["free_url"] = "?" + urlencode({**kept, "day": today.isoformat()})
    elif booking:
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
            if patient or registering
            else scheduling_forms.PatientPickForm(organization_id=organization_id, actor=request.user),
            newcomer=newcomer if registering else None,
            duplicates=duplicates,
            may_register=not entry_id and asked_return is None and patient is None and _may_register(request),
            form=form,
            chosen=chosen,
            offer=offer,
            now_mode=now_mode,
            schedule=schedule,
            # "No active kind" only when it is true (#204); a schedule that does not take the kind of
            # the waitlist entry says which schedules do.
            no_kinds=not every,
            not_taken=_not_taken_text(active, entry_kind, taking) if entry_kind and not offered else "",
            entry_kind=entry_kind,
            dropped=dropped,
            warning=warning,
            acknowledged=acknowledged,
            coverages=coverages,
            # What the optional script writes on the button once a fit-in time is typed (#205).
            fit_in_label=gettext(FIT_IN_LABEL) % {"time": "{time}"},
            carry=urlencode(carried),
            register_url=_register_url(organization_id, carried),
            idempotency_key=_key(request),
            entry_id=entry_id,
            entry_revision=request.GET.get("revision") or request.POST.get("revision") or "",
            return_request=asked_return,
        ),
        status=status,
    )


def _schedule_person(request: HttpRequest, schedule: Any) -> str:
    """Who sees in a schedule, or the schedule itself when it has no professional."""
    return _professional_name(request, schedule.professional_id) or schedule.name


def _alike(request: HttpRequest, values: dict[str, Any]) -> tuple[Any, ...]:
    """Who is already registered and may be the newcomer: the same name and birth date, or only the same name.

    The short registration rarely has the birth date, so the name alone asks too; the person decides.
    """

    def folded(name: str) -> str:
        plain = unicodedata.normalize("NFKD", name)
        return " ".join("".join(char for char in plain if not unicodedata.combining(char)).casefold().split())

    name = values["full_name"]
    found = PatientService().find_duplicates(actor=request.user, full_name=name, birth_date=values["birth_date"])
    named = PatientService().search(actor=request.user, query=name, page_size=50).items
    same = [item for item in named if folded(item.display_name) == folded(name)]
    return tuple({item.sysid: item for item in (*found, *same)}.values())[:10]


def _sent_before(request: HttpRequest) -> bool:
    """Whether this form was already saved (a double click): its own patient is not somebody alike."""
    sysid = common.deterministic_id("appointment", request.user, common.key(_key(request)))
    try:
        _service().appointment(actor=request.user, appointment_id=sysid)
    except NotFound:
        return False
    return True


def _register_patient(request: HttpRequest, form: Any) -> UUID:
    """The patient of the short registration, in the transaction of the booking; the rest is filled in later."""
    from applications.med_patients.service_api import PatientInput

    values = form.cleaned_data
    try:
        return (
            PatientService()
            .create(
                actor=request.user,
                data=PatientInput(
                    full_name=values["full_name"], phone=values["phone"], birth_date=values["birth_date"]
                ),
                idempotency_key=f"{_key(request)}-patient",
            )
            .sysid
        )
    except InvalidInput as error:
        scheduling_forms.apply_service_errors(form, error)
    except Conflict as error:
        form.add_error(None, conflict_text(error))
    raise _Refused


def _booked(
    request: HttpRequest,
    organization_id: UUID,
    appointment: Any,
    values: dict[str, Any],
    *,
    registering: bool,
    zone: ZoneInfo,
) -> HttpResponse:
    """Where a booking leads: the appointment; who is already here, to the queue or the reception."""
    done = gettext("Paciente cadastrado e consulta marcada.") if registering else gettext("Consulta marcada.")
    if not values["arrived"]:
        messages.success(request, done)
        return redirect("med_scheduling:appointment", organization_id, appointment.sysid)
    messages.success(request, gettext("%(done)s %(arrival)s") % {"done": done, "arrival": _arrival_text(appointment)})
    if appointment.mode == WALK_IN:
        day = appointment.starts_at.astimezone(zone).date().isoformat()
        return redirect("med_scheduling:queue", organization_id, appointment.schedule_id, day)
    return redirect("med_scheduling:reception", organization_id)


# ------------------------------------------------------------------------------- the reschedule


def _reschedule_day(request: HttpRequest, row: Any, zone: ZoneInfo) -> date:
    """The day the reschedule picker starts from: the one asked for, or the appointment's (never before today).

    From "A remarcar" it is today: the time the patient had no longer exists. The day is read as the booking
    reads it (#206): the date picker's ``2026-12-08`` and the ``08/12/2026`` typed in the field are the same day.
    """
    today = dj_timezone.localdate()
    asked = request.POST if request.POST.get("day") else request.GET
    if request.GET.get("next") == "to-reschedule" and not asked.get("day"):
        return today
    return max(_asked_day(asked, row.starts_at.astimezone(zone).date()), today)


def _reschedule_targets(request: HttpRequest, row: Any, kinds: tuple[Any, ...]) -> list[Any]:
    """The schedules an appointment may move to (#206): the ones the actor writes that take its kind.

    The appointment's own schedule comes first; the others by name. A schedule whose professional no
    longer sees patients is no place to move to (#462).
    """
    gone = {key for key, item in _professionals_of(request).items() if not item.is_active}
    writable = [
        item
        for item in _service().schedules(actor=request.user)
        if item.writable and (item.professional_id is None or item.professional_id not in gone)
    ]
    taking = _schedules_taking(request, writable, str(row.appointment_type_id), kinds)
    return sorted(taking, key=lambda item: item.sysid != row.schedule_id)


def _target_schedule(request: HttpRequest, row: Any, targets: list[Any]) -> UUID:
    """The schedule the picker shows: the one asked for, the appointment's, or the first it may still go to."""
    asked = request.POST.get("schedule") or request.GET.get("schedule") or ""
    found = next((item.sysid for item in targets if str(item.sysid) == asked), None)
    if found is not None or not targets:
        return found or row.schedule_id
    return targets[0].sysid


def _reschedule_offer(
    request: HttpRequest, row: Any, day: date, zone: ZoneInfo, picked: str, schedule_id: UUID
) -> dict[str, Any] | None:
    """The next free times and walk-in periods of a schedule, for the appointment's kind and duration.

    ``None`` when the schedule does not take the kind (the appointment is moved by a new booking).
    """
    offered = _kinds_of(request, schedule_id, _all_kinds(request))
    item = next((entry for entry in offered if entry["kind"].sysid == row.appointment_type_id), None)
    if item is None:
        return None
    try:
        return offered_days(request, schedule_id, item, day, row.duration_minutes or None, zone, picked, MOVE_LABELS)
    except (InvalidInput, NotFound, Forbidden):
        return None


def _notice_offer(request: HttpRequest, row: Any) -> dict[str, Any]:
    """Whether the clinic may tell the patient the new time by message, and the phone for when it may not."""
    from .jobs import NOTICE_PURPOSE

    phone = _phones(request, [row.patient_id]).get(row.patient_id, "")
    try:
        route = PatientService().notice_route(actor=request.user, patient_id=row.patient_id, purpose=NOTICE_PURPOSE)
    except (NotFound, Forbidden, InvalidInput):
        return {"allowed": False, "phone": phone}
    return {"allowed": route.allowed, "phone": phone}


@practice_page
def appointment_reschedule(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Move an appointment to a free time, or a walk-in period, on its own page (#130, #238, #462).

    The next free times of several days come together. The service refuses a time no longer free
    (``slot_unavailable``) and the page shows the picker again. The notice to the patient is only asked for
    here: a job sends it, and the patients app checks the consent then. The page goes back to the list it
    came from (``next``).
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
    back = _back_from(request)
    form = scheduling_forms.RescheduleForm(request.POST or None, initial={"day": day})
    notice = _notice_offer(request, row)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            starts_at, mode = slot_value(form.cleaned_data["slot"])
            if starts_at is None:
                form.add_error("slot", gettext("Escolha um horário livre, ou um período de ordem de chegada."))
            else:
                asked_notice = notice["allowed"] and request.POST.get("notify") == "on"
                try:
                    with transaction.atomic():
                        moved = _service().reschedule(
                            actor=request.user,
                            appointment_id=appointment_id,
                            starts_at=starts_at,
                            expected_revision=_revision(request),
                            mode=mode,
                            schedule_id=_uuid_or_none(request.POST.get("schedule", "")),
                            notify_patient=asked_notice,
                        )
                except (NotFound, Forbidden):
                    raise Http404 from None
                except Conflict as error:
                    field = BOOKING_FIELDS.get(error.code)
                    form.add_error(field if field in form.fields else None, conflict_text(error))
                except InvalidInput as error:
                    form.add_error(None, _messages_of(error))
                else:
                    when = moved.starts_at.astimezone(zone)
                    done = gettext("Consulta remarcada para %(day)s às %(time)s.") % {
                        "day": f"{when:%d/%m}",
                        "time": f"{when:%H:%M}",
                    }
                    tail = (
                        gettext("O aviso ao paciente entrou na fila de envio.")
                        if asked_notice
                        else gettext("Avise o paciente do novo horário.")
                    )
                    messages.success(request, f"{done} {tail}")
                    return redirect(
                        _list_url(organization_id, back)
                        or reverse("med_scheduling:appointment", args=(organization_id, moved.sysid))
                    )
    picked = form["slot"].value() or "" if request.method == "POST" else ""
    targets = _reschedule_targets(request, row, _all_kinds(request))
    target = _target_schedule(request, row, targets)
    offer = _reschedule_offer(request, row, day, zone, picked, target)
    kept = {**{f"back_{name}": value for name, value in back.items() if name != "next"}, "next": back.get("next", "")}
    kept = {name: value for name, value in kept.items() if value}
    if offer is not None:
        carried = {**kept, **({"schedule": target} if target != row.schedule_id else {})}
        for name in ("more", "today"):
            if offer[name]:
                offer[f"{name}_url"] = "?" + urlencode({**carried, "day": offer[name]})
    blocked = back.get("next") == "to-reschedule" and any(
        entry.appointment.sysid == row.sysid and entry.block is not None
        for entry in _service().rescheduling(actor=request.user)
    )
    schedule = next((item for item in targets if item.sysid == target), None)
    return render(
        request,
        "med_scheduling/appointment_reschedule.html",
        _context(
            request,
            organization_id,
            "to_reschedule" if back.get("next") == "to-reschedule" else "day",
            row=row,
            patient=_patient_names(request, [row.patient_id]).get(row.patient_id),
            kind=_kind_names(request).get(row.appointment_type_id, ""),
            professional=_professional_name(request, row.professional_id),
            local_start=row.starts_at.astimezone(zone),
            local_end=row.ends_at.astimezone(zone),
            walk_in=walk_in,
            hours=_span(row.starts_at, row.ends_at, zone),
            blocked=blocked,
            reschedule_form=form,
            offer=offer,
            first=_first_text(offer["first"], _schedule_person(request, schedule)) if offer and schedule else "",
            submit=_picked_submit(offer["days"] if offer else [], gettext("Remarcar")),
            targets=targets,
            target=target,
            elsewhere=target != row.schedule_id,
            day=day,
            kept=kept,
            notice=notice,
            notify=request.method != "POST" or request.POST.get("notify") == "on",
            back_url=_list_url(organization_id, back)
            or reverse("med_scheduling:appointment", args=(organization_id, row.sysid)),
        ),
        status=status,
    )


def _back_from(request: HttpRequest) -> dict[str, str]:
    """The list the reschedule goes back to; ``schedule`` and ``day`` are of the picker here, so the list's come apart."""
    values = request.POST if request.method == "POST" else request.GET
    if values.get("next") not in BACK_LISTS:
        return {}
    back = {name: values.get(f"back_{name}", "")[:40] for name in ("schedule", "day")}
    return {"next": values["next"], **{name: value for name, value in back.items() if value}}
