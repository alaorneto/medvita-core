"""The clinic's clock (#217): the time zone the pages of the four apps show their hours in.

Every instant is stored, sealed and sent in the DTOs in UTC; only the pages convert. A clinic has
one clock, so a page, a print and a sealed document say the same hour to everyone who opens them,
whatever the person's own zone (the profile's, which the core activates for its own pages). The
zone is, in order:

1. the clinic's: the first zone a provider of an active app gives (``register_clinic_timezone``;
   the scheduling app registers its practice's);
2. the organization's default (``OrganizationSettings.default_timezone`` of the core), blank when
   the organization never chose one;
3. the instance's (``SKELETON_DEFAULT_TIMEZONE``, UTC by default).

``clinic_page`` is the core's ``tenant_page`` with this zone active while the view runs and while
its response renders; every page of the suite uses it (ADR-004 of ``docs/adr.md``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from functools import wraps
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from django.utils.dateformat import format as date_format
from django.utils.text import capfirst
from django.utils.translation import gettext

from skeleton.service_api import ServiceError, request_memo
from skeleton.web.views import tenant_page

from .extension import CLINIC_TIMEZONES, call_safely

CLINIC = "clinic"
ORGANIZATION = "organization"
INSTANCE = "instance"
_REQUEST_CACHE = "_med_patients_clinic_timezone"


@dataclass(frozen=True, slots=True)
class ClinicTimezone:
    """The zone of the clinic's clock: its IANA ``name`` and where it came from.

    ``source`` is ``"clinic"`` (``provider`` names the registered provider that gave it),
    ``"organization"`` or ``"instance"``.
    """

    name: str
    source: str
    provider: str = ""


def known_zone(name: Any) -> str | None:
    """``name`` when the server's IANA database knows it; ``None`` for anything else."""
    if not isinstance(name, str) or not name:
        return None
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return name


def _from_providers(actor: Any) -> ClinicTimezone | None:
    try:
        providers = CLINIC_TIMEZONES.active(actor)
    except (ServiceError, PermissionDenied):
        return None
    for code, provider in providers:
        ok, value = call_safely(code, provider, actor=actor)
        name = known_zone(value) if ok else None
        if name is not None:
            return ClinicTimezone(name, CLINIC, code)
    return None


def _from_organization(actor: Any) -> ClinicTimezone | None:
    from skeleton.service_api.organizations import OrganizationService

    try:
        name = known_zone(OrganizationService().settings(actor=actor).default_timezone)
    except (ServiceError, PermissionDenied):
        return None
    return ClinicTimezone(name, ORGANIZATION) if name is not None else None


def instance_timezone() -> ClinicTimezone:
    return ClinicTimezone(known_zone(getattr(settings, "SKELETON_DEFAULT_TIMEZONE", "")) or "UTC", INSTANCE)


def clinic_timezone(*, actor: Any) -> ClinicTimezone:
    """The zone of the clinic's clock for the actor's organization (context of the caller).

    Read once per request (the core's ``request_memo``, #283): the header, the panels and the
    services of every app ask it for today's date.
    """
    return request_memo(
        "med_patients.clinic_timezone",
        getattr(actor, "pk", None),
        lambda: _from_providers(actor) or _from_organization(actor) or instance_timezone(),
    )


def clinic_today(*, actor: Any) -> date:
    """Today on the clinic's clock: the business day of a charge, a payment, a price or a collection.

    The same date inside or outside a page (the REST API, a job, an event handler), whatever zone is
    active; ``timezone.localdate()`` is the clinic's only while a ``clinic_page`` runs.
    """
    return timezone.now().astimezone(ZoneInfo(clinic_timezone(actor=actor).name)).date()


def clinic_local(moment: datetime, *, actor: Any) -> datetime:
    """``moment`` on the clinic's clock, for a text written outside a ``clinic_page``: a box of the
    home, whose request is the core's, runs in the person's zone (#460)."""
    return moment.astimezone(ZoneInfo(clinic_timezone(actor=actor).name))


def on_clinic_clock(view: Callable[..., Any]) -> Callable[..., Any]:
    """Run ``view`` with the clinic's zone active, rendering a lazy response inside it too."""

    @wraps(view)
    def on_clock(request: Any, *args: Any, **kwargs: Any) -> Any:
        zone = getattr(request, _REQUEST_CACHE, None)
        if zone is None:
            zone = clinic_timezone(actor=request.user)
            setattr(request, _REQUEST_CACHE, zone)
        with timezone.override(ZoneInfo(zone.name)):
            response = view(request, *args, **kwargs)
            if hasattr(response, "render") and not getattr(response, "is_rendered", True):
                response.render()
            return response

    return on_clock


def clinic_page(*, admin: bool = False, capability: Any = None) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """The core's ``tenant_page`` on the clinic's clock: the hours of the page, of its forms and of
    ``localdate()`` are the clinic's."""

    def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
        return tenant_page(admin=admin, capability=capability)(on_clinic_clock(view))

    return decorator


def clinic_greeting(*, actor: Any) -> str:
    """ "Bom dia", "Boa tarde" or "Boa noite" on the clinic's clock, for the heading of the home (#460)."""
    hour = timezone.now().astimezone(ZoneInfo(clinic_timezone(actor=actor).name)).hour
    if 5 <= hour < 12:
        return gettext("Bom dia")
    return gettext("Boa tarde") if 12 <= hour < 18 else gettext("Boa noite")


def day_text(day: date) -> str:
    """A day as the home writes it (#460): "Segunda, 21/12"."""
    weekday = date_format(day, "l").split("-")[0]
    return f"{capfirst(weekday)}, {day:%d/%m}"


def person_greeting(*, actor: Any) -> str:
    """ "Bom dia, Ana": the greeting of the clinic's hour with the person's first name (#460)."""
    from skeleton.service_api.identity import IdentityService

    me = IdentityService().me(actor=actor)
    names = (me.first_name or me.profile_display_name or "").split()
    hello = clinic_greeting(actor=actor)
    return f"{hello}, {names[0]}" if names else hello
