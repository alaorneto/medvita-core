"""Jobs of the scheduling app."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from django.utils import timezone


def expire_waitlist() -> int:
    """Mark as expired the waiting entries whose last date passed (one organization per job).

    Runs in the system context of one organization, as the core periodic scheduler enqueues it;
    idempotent: an expired entry is never touched again. "Passed" is on the day of the entry's
    practice, in its zone (#217), never the instance's: at 06:17 UTC it is still yesterday west of
    UTC-6, and a job enqueued by hand or late runs at any hour (#399).
    """
    from .models import WaitlistEntry

    now = timezone.now()
    waiting = WaitlistEntry.objects.filter(status=WaitlistEntry.Status.WAITING)
    expired = 0
    for zone in waiting.values_list("practice__timezone", flat=True).distinct().order_by():
        today = now.astimezone(ZoneInfo(zone)).date()
        for entry in waiting.filter(practice__timezone=zone, latest_date__lt=today):
            entry.status = WaitlistEntry.Status.EXPIRED
            entry.save(update_fields={"status"})
            expired += 1
    return expired


NOTICE_PURPOSE = "med_patients.contact"


def reschedule_notice(*, appointment_id: str) -> str:
    """Tell the patient the new time of a rescheduled appointment (#462); runs in the organization's system context.

    The text is the appointment as it is when the job runs, so a second move before it sends only the last
    time. The patients app decides whether the notice may go (consent, channel, restriction) and delivers
    it; the answer is a code, never the contact nor the text. An appointment cancelled or over since says
    nothing.
    """
    from uuid import UUID

    from django.utils.formats import date_format
    from django.utils.translation import gettext

    from applications.med_patients.service_api import PatientService
    from skeleton.service_api import NotFound

    from .service_api import SchedulingService

    try:
        notice = SchedulingService().appointment_notice(actor=None, appointment_id=UUID(appointment_id))
    except NotFound:
        return "gone"
    if notice.status not in ("scheduled", "confirmed") or notice.starts_at <= timezone.now():
        return "over"
    local = notice.starts_at.astimezone(ZoneInfo(notice.timezone))
    values = {
        "clinic": notice.clinic_name,
        "day": f"{date_format(local, 'l').lower()}, {local:%d/%m/%Y}",
        "time": f"{local:%H:%M}",
    }
    if notice.mode == "walk_in":
        text = gettext(
            "%(clinic)s: sua consulta mudou de data. O novo dia é %(day)s, por ordem de chegada a partir das "
            "%(time)s. Se não puder vir, avise a clínica."
        )
    else:
        text = gettext(
            "%(clinic)s: sua consulta mudou de horário. O novo horário é %(day)s, às %(time)s. "
            "Se não puder vir, avise a clínica."
        )
    text %= values
    if notice.clinic_phone:
        text += " " + gettext("Telefone: %(phone)s.") % {"phone": notice.clinic_phone}
    result = PatientService().send_notice(
        actor=None,
        patient_id=notice.patient_id,
        purpose=NOTICE_PURPOSE,
        text=text,
        idempotency_key=f"med_scheduling:rescheduled:{notice.appointment_id}:{notice.starts_at.isoformat()}",
    )
    return "queued" if result.queued else result.reason
