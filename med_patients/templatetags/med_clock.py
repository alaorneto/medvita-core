"""The clinic's clock in the templates of the suite (#217): which zone an hour is in.

The pages run on the clinic's clock (``clinic_page``), so ``moment`` already writes the hour of the
clinic. A sealed document, its print and a confirmation also say the zone, because the hour of a
signature is read outside the screen: ``{{ signed_at|zone_label }}`` gives the IANA name of the
active zone and its offset from UTC at that instant ("America/Sao_Paulo, UTC−3").
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from django import template
from django.utils import timezone

register = template.Library()


def _offset(delta: timedelta | None) -> str:
    minutes = int((delta or timedelta()).total_seconds() // 60)
    if minutes == 0:
        return "UTC"
    sign = "+" if minutes > 0 else "−"  # The minus sign of the zone labels of the suite (U+2212).
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours}" + (f":{rest:02d}" if rest else "")


@register.filter
def zone_label(value: Any = None) -> str:
    """The active zone at the instant ``value`` (now when it is not an aware datetime)."""
    moment = value if isinstance(value, datetime) and timezone.is_aware(value) else timezone.now()
    zone = timezone.get_current_timezone()
    local = moment.astimezone(zone)
    name = getattr(zone, "key", None) or timezone.get_current_timezone_name()
    offset = _offset(local.utcoffset())
    return offset if name in ("UTC", "Etc/UTC") else f"{name}, {offset}"
