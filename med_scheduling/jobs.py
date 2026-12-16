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
