"""The pages of who needs another time (#462): the list "A remarcar" and the block of one or more schedules.

Blocking a time shows first who is booked in it, and those patients go to the list, where the
reception calls, marks who was told and reschedules. Every read and write goes through
``SchedulingService``; the phones come from the patients app, for who reads its registry.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone as dj_timezone
from django.utils.http import urlencode
from django.utils.translation import gettext, gettext_lazy, ngettext
from django.views.decorators.http import require_GET, require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from . import forms as scheduling_forms
from .service_api import period_text
from .views import (
    _block_day,
    _context,
    _key,
    _kind_names,
    _messages_of,
    _patient_names,
    _people_names,
    _phones,
    _practice_or_none,
    _professionals_of,
    _revision,
    _service,
    _with_patients,
    conflict_text,
    practice_page,
)

CONTACT_DONE = {
    "told": gettext_lazy("Paciente marcado como avisado."),
    "no_answer": gettext_lazy("Anotado: o paciente não atendeu."),
    "": gettext_lazy("Marca de contato retirada."),
}


def contact_text(entry: Any, zone: ZoneInfo) -> str:
    """The mark of a row: who is still to be told, who was told and when, who did not answer."""
    if not entry.contact or entry.contacted_at is None:
        return gettext("Falta avisar")
    if entry.contact == "no_answer":
        return gettext("Não atendeu")
    when = entry.contacted_at.astimezone(zone)
    if when.date() == dj_timezone.localdate():
        return gettext("Avisado às %(time)s") % {"time": f"{when:%H:%M}"}
    return gettext("Avisado em %(day)s") % {"day": f"{when:%d/%m}"}


def _row(entry: Any, item: dict[str, Any], phone: str, zone: ZoneInfo) -> dict[str, Any]:
    row = entry.appointment
    return {
        **item,
        "day_text": f"{item['local']:%d/%m}",
        "phone": phone,
        "contact": entry.contact,
        "contact_text": contact_text(entry, zone),
        "contact_tone": {"told": "info", "no_answer": "neutral"}.get(entry.contact, "warning"),
        "waitlist_query": urlencode(
            {"patient": row.patient_id, "appointment_type": row.appointment_type_id, "schedule": row.schedule_id}
        ),
    }


@require_GET
@practice_page
def to_reschedule_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """Everybody who needs another time, a table per block and per professional who left, the nearest first."""
    practice = _practice_or_none(request)
    if practice is None:
        return redirect("med_scheduling:home", organization_id)
    entries = _service().rescheduling(actor=request.user)
    zone = ZoneInfo(practice.timezone)
    groups: dict[Any, dict[str, Any]] = {}
    if entries:
        patients = [entry.appointment.patient_id for entry in entries]
        items = _with_patients(
            request,
            [entry.appointment for entry in entries],
            zone,
            _patient_names(request, patients),
            _kind_names(request),
        )
        phones = _phones(request, patients)
        schedules = {item.sysid: item.name for item in _service().schedules(actor=request.user, active_only=False)}
        professionals = _professionals_of(request)
        authors = _people_names(request, {entry.block.created_by_id for entry in entries if entry.block is not None})
        for entry, item in zip(entries, items, strict=True):
            row = entry.appointment
            key = entry.block.sysid if entry.block is not None else ("professional", row.schedule_id)
            group = groups.get(key)
            if group is None:
                professional = professionals.get(entry.professional_id)
                name = professional.display_name if professional is not None else schedules.get(row.schedule_id, "")
                group = groups[key] = _group(entry, name, authors, organization_id, practice.timezone)
            group["rows"].append(_row(entry, item, phones.get(row.patient_id, ""), zone))
    for group in groups.values():
        count = len(group["rows"])
        group["count"] = ngettext("%(count)d consulta", "%(count)d consultas", count) % {"count": count}
        # In a block of one day the date is already in the heading of the table.
        group["one_day"] = len({item["local"].date() for item in group["rows"]}) == 1 and group["block"] is not None
    return render(
        request,
        "med_scheduling/to_reschedule.html",
        _context(
            request,
            organization_id,
            "to_reschedule",
            practice=practice,
            groups=list(groups.values()),
            gone=any(group["block"] is None for group in groups.values()),
            limited=len(entries) >= 200,
        ),
    )


def _group(entry: Any, name: str, authors: dict[UUID, str], organization_id: UUID, timezone: str) -> dict[str, Any]:
    """The heading of a table: the block (when, why, who asked) or the professional who left."""
    block = entry.block
    schedule_url = reverse("med_scheduling:schedule", args=(organization_id, entry.appointment.schedule_id))
    if block is None:
        return {
            "id": f"professional-{entry.appointment.schedule_id}",
            "title": gettext("%(name)s saiu da clínica") % {"name": name},
            "block": None,
            "rows": [],
            "url": schedule_url,
        }
    made = ""
    if block.created_at is not None:
        when = dj_timezone.localtime(block.created_at)
        values = {
            "name": authors.get(block.created_by_id, ""),
            "when": gettext("hoje às %(time)s") % {"time": f"{when:%H:%M}"}
            if when.date() == dj_timezone.localdate()
            else gettext("em %(day)s") % {"day": f"{when:%d/%m/%Y %H:%M}"},
        }
        made = (
            gettext("Bloqueado por %(name)s %(when)s") % values
            if values["name"]
            else gettext("Bloqueado %(when)s") % values
        )
    return {
        "id": f"block-{block.sysid}",
        "title": f"{name} · {period_text(block.starts_at, block.ends_at, timezone)}",
        "block": block,
        "made": made,
        "rows": [],
        "url": f"{schedule_url}#block-{block.sysid}",
    }


@require_POST
@practice_page
def appointment_contact(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """Mark in the list whether the patient was told that the time has to change."""
    outcome = request.POST.get("outcome", "")
    try:
        with transaction.atomic():
            _service().mark_contact(
                actor=request.user,
                appointment_id=appointment_id,
                outcome=outcome,
                expected_revision=_revision(request),
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except InvalidInput as error:
        messages.error(request, _messages_of(error))
    except Conflict as error:
        messages.error(request, conflict_text(error))
    else:
        messages.success(request, CONTACT_DONE[outcome])
    return redirect("med_scheduling:to-reschedule", organization_id)


# ------------------------------------------------------------------------------------- blocking


def _bookings(request: HttpRequest, found: Any, zone: ZoneInfo) -> list[dict[str, Any]]:
    """Who is booked in the period, with the phone the clinic calls and the schedule."""
    rows = found.appointments
    items = _with_patients(request, rows, zone, None, _kind_names(request))
    phones = _phones(request, [row.patient_id for row in rows])
    names = {item.sysid: item.name for item in _service().schedules(actor=request.user)}
    for item in items:
        item["day_text"] = f"{item['local']:%d/%m}"
        item["phone"] = phones.get(item["row"].patient_id, "")
        item["schedule"] = names.get(item["row"].schedule_id, "")
    return items


def _block_submit(form: Any, total: int | None, days: int, schedules: int) -> str:
    """What the button does, in its own words."""
    if total:
        return gettext("Bloquear e pedir remarcação")
    if total is None or (days < 2 and schedules < 2):
        return gettext("Bloquear horário")
    values = {
        "days": ngettext("%(count)d dia", "%(count)d dias", days) % {"count": days},
        "schedules": ngettext("%(count)d agenda", "%(count)d agendas", schedules) % {"count": schedules},
    }
    return gettext("Bloquear %(days)s em %(schedules)s") % values


@practice_page
def block_view(request: HttpRequest, organization_id: UUID, schedule_id: UUID | None = None) -> HttpResponse:
    """Block a time, some days or both, in one or more schedules, after showing who is booked in it.

    The first post of a period with patients changes nothing: the page comes back with who they are
    and asks who reschedules them. The second carries what was shown (``seen``); if somebody booked in
    between, the service refuses and the page shows the list as it is now.
    """
    practice = _practice_or_none(request)
    writable = [item for item in _service().schedules(actor=request.user) if item.writable] if practice else []
    schedule = next((item for item in writable if item.sysid == schedule_id), None)
    if not writable or (schedule_id is not None and schedule is None):
        raise Http404
    use = _service().agenda_use(actor=request.user)
    if schedule is None and len(writable) == 1:
        schedule = writable[0]
    back = (
        reverse("med_scheduling:schedule", args=(organization_id, schedule_id))
        if schedule_id is not None
        else reverse("med_scheduling:schedules", args=(organization_id,))
    )
    zone = ZoneInfo(practice.timezone)
    form = scheduling_forms.BlockForm(
        request.POST or None,
        prefix="block",
        schedule=schedule,
        schedules=writable,
        own=schedule is not None and schedule.sysid in use.own_schedule_ids,
        initial={
            "day": _block_day(request, dj_timezone.localdate()),
            "end_day": _block_day(request, dj_timezone.localdate()),
        },
    )
    # Who attends asks the reception; the reception reschedules, which is its work.
    ask_form = scheduling_forms.RescheduleAskForm(
        request.POST if "block-who" in request.POST else None,
        prefix="block",
        initial={"who": "desk" if use.own_schedule_ids else "self"},
    )
    status, shown, days, chosen = 200, None, 0, ()
    if request.method == "POST":
        status = 400
        if form.is_valid() and (not ask_form.is_bound or ask_form.is_valid()):
            starts_at, ends_at = form.bounds(zone)
            chosen, days = form.schedule_ids(), form.days()
            arguments = {"schedule_ids": chosen, "starts_at": starts_at, "ends_at": ends_at}
            try:
                shown = _service().period_bookings(actor=request.user, **arguments)
                asked = "seen" in request.POST
                if request.POST.get("step") == "check" or (shown.total and not asked):
                    status = 200
                else:
                    who = ask_form.cleaned_data["who"] if ask_form.is_bound else ask_form.initial["who"]
                    with transaction.atomic():
                        done = _service().block_schedules(
                            actor=request.user,
                            **arguments,
                            reason=form.cleaned_data["reason"],
                            note=form.cleaned_data["note"],
                            seen_token=request.POST["seen"] if asked else shown.token,
                            ask_to_reschedule=who == "desk",
                            idempotency_key=_key(request),
                        )
                    return _blocked(request, organization_id, done, back, who)
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                scheduling_forms.apply_service_errors(
                    form, error, {"starts_at": "day", "ends_at": "end_day", "schedule_ids": "schedules"}
                )
            except Conflict as error:
                # The list below is already the one of now: what is posted next carries it.
                form.add_error(None, str(error.detail) if error.code == "bookings_changed" else conflict_text(error))
    return render(
        request,
        "med_scheduling/schedule_block.html",
        _context(
            request,
            organization_id,
            "schedules",
            schedule=schedule if schedule_id is not None else None,
            form=form,
            ask_form=ask_form,
            back=back,
            shown=shown,
            bookings=_bookings(request, shown, zone) if shown is not None else [],
            many=len(chosen) > 1,
            submit_label=_block_submit(form, shown.total if shown is not None else None, days, len(chosen)),
            idempotency_key=_key(request),
        ),
        status=status,
    )


def _blocked(request: HttpRequest, organization_id: UUID, done: Any, back: str, who: str) -> HttpResponse:
    """Where a block leads: to who has to be rescheduled when the person does it, or back to the schedule."""
    count = done.to_reschedule
    blocked = ngettext("Horário bloqueado.", "Horário bloqueado em %(count)d agendas.", len(done.blocks)) % {
        "count": len(done.blocks)
    }
    if not count:
        messages.success(request, blocked)
        return redirect(back)
    waiting = ngettext(
        "%(count)d paciente entrou em A remarcar.", "%(count)d pacientes entraram em A remarcar.", count
    ) % {"count": count}
    if who == "desk" and done.asked:
        messages.success(request, f"{blocked} {waiting} {gettext('A recepção foi avisada.')}")
        return redirect(back)
    if who == "desk":
        # Nobody books in these schedules by group or by name: the notice has no one to go to.
        messages.warning(request, f"{blocked} {waiting} {gettext('Não há quem avisar: fale com a recepção.')}")
        return redirect(back)
    messages.success(request, f"{blocked} {waiting}")
    return redirect("med_scheduling:to-reschedule", organization_id)
