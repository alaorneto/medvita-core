"""What other apps hand to the scheduling app (docs/extension-points.md of the repository).

The actions of an appointment go through the core's slot ``med_scheduling.appointment_actions``
(``interface_slots.py``, #177). ``AppointmentAction`` stays here for ``register_appointment_action``
of ``service_api``, deprecated since 0.4.0, which turns it into the equivalent slot contribution
(#178). ``register_completion_warning`` (#199) is a rule registry: what an app warns about before
an appointment is concluded (an encounter still a draft). ``register_row_marks`` (#462) is another:
what an app says of the rows of the desk, asked once for the whole list. ``register_type_pricing`` and
``register_booking_portal`` (#463) are what the settings of the agenda ask the app of the prices and
the app of the patient portal, which this app never imports. A code is ``<app_label>.<name>`` of the
calling app; registering it again with something else is a ``ValueError``.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_CODE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_PLUMBING = ("applications.med_scheduling.extension", "applications.med_scheduling.service_api")


@dataclass(frozen=True)
class AppointmentAction:
    """A button on an appointment; ``url_name`` receives ``organization_id`` and ``appointment_id``.

    Deprecated since 0.4.0 with ``register_appointment_action`` (#178): contribute to the slot
    ``med_scheduling.appointment_actions`` instead. ``icon`` names the concept whose icon the button
    shows (#144), as ``PatientSection.icon``.
    """

    code: str
    label: Any
    url_name: str
    statuses: tuple[str, ...]
    order: int = 100
    icon: str = ""


def _caller_label() -> str | None:
    from django.apps import apps

    frame = sys._getframe(2)
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module not in _PLUMBING:
            config = apps.get_containing_app_config(module)
            return config.label if config is not None else None
        frame = frame.f_back
    return None


def check_code(code: object, caller: str | None) -> str:
    """The rules of the old registry: ``<app_label>.<name>`` of the calling app (``ValueError`` otherwise)."""
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise ValueError(f"appointment action: code must look like '<app_label>.<name>' (got {code!r}).")
    owner = code.split(".", 1)[0]
    if caller is not None and caller != owner:
        raise ValueError(f"appointment action: {caller} cannot register {code!r}.")
    return code


@dataclass(frozen=True)
class CompletionWarning:
    """What an app warns about before an appointment is concluded (#199): a state, never clinical content.

    ``message`` is one sentence; ``url_name`` is an optional route of the warning app that receives
    ``organization_id`` and ``appointment_id`` (and reauthorizes), with ``link_label`` as its text.
    """

    message: Any
    url_name: str = ""
    link_label: Any = ""


COMPLETION_WARNINGS: dict[str, Callable[..., CompletionWarning | None]] = {}


def add_completion_warning(code: str, provider: Callable[..., Any], caller: str | None) -> Callable[..., Any]:
    if not callable(provider):
        raise TypeError("register_completion_warning takes a callable.")
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise ValueError(f"completion warning: code must look like '<app_label>.<name>' (got {code!r}).")
    owner = code.split(".", 1)[0]
    if caller is not None and caller != owner:
        raise ValueError(f"completion warning: {caller} cannot register {code!r}.")
    existing = COMPLETION_WARNINGS.get(code)
    if existing is not None and existing is not provider:
        raise ValueError(f"completion warning: {code!r} is already registered.")
    COMPLETION_WARNINGS[code] = provider
    return provider


MARK_KINDS = ("payment", "reminder", "info")
MARK_ROWS = ("appointment", "waitlist")
MARK_TONES = ("neutral", "info", "success", "warning", "danger")


@dataclass(frozen=True)
class RowMark:
    """What another app says of one row of the desk (#462), in a few words and never clinical content.

    ``kind`` says where the screens use it: ``payment`` keeps a completed appointment on the reception
    ("Falta pagar", with the amount in ``detail``), ``reminder`` is the state of the message sent to the
    patient ("Não entregue", tone ``danger``) and ``info`` anything else. ``text`` has up to 40 characters.
    """

    kind: str
    text: Any
    tone: str = "neutral"
    detail: str = ""

    def __post_init__(self) -> None:
        if self.kind not in MARK_KINDS or self.tone not in MARK_TONES:
            raise ValueError(f"RowMark: kind is one of {MARK_KINDS} and tone one of {MARK_TONES}.")


ROW_MARKS: dict[str, tuple[str, Callable[..., Any]]] = {}


def add_row_marks(code: str, provider: Callable[..., Any], rows: str, caller: str | None) -> Callable[..., Any]:
    if not callable(provider):
        raise TypeError("register_row_marks takes a callable.")
    if rows not in MARK_ROWS:
        raise ValueError(f"row marks: rows is one of {MARK_ROWS}.")
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise ValueError(f"row marks: code must look like '<app_label>.<name>' (got {code!r}).")
    owner = code.split(".", 1)[0]
    if caller is not None and caller != owner:
        raise ValueError(f"row marks: {caller} cannot register {code!r}.")
    if ROW_MARKS.get(code, (rows, provider)) != (rows, provider):
        raise ValueError(f"row marks: {code!r} is already registered.")
    ROW_MARKS[code] = (rows, provider)
    return provider


@dataclass(frozen=True)
class TypePrice:
    """What an appointment kind charges today, as the app of the prices tells it: cents, never a float.

    ``revision`` is the one of the item, sent back by who changes the price; ``scheduled`` says a new
    price is already dated ahead, which only the price list changes.
    """

    code: str
    label: str
    amount: int
    revision: int
    scheduled: bool = False


@dataclass(frozen=True)
class TypePrices:
    """The prices the actor reads, and whether the actor changes them.

    ``taken`` are the codes the list no longer accepts for a new item, those of inactive items too.
    """

    items: tuple[TypePrice, ...]
    writable: bool
    taken: tuple[str, ...] = ()


@dataclass(frozen=True)
class TypePricing:
    """The prices of the appointment kinds, given by the app that keeps the price list (#463).

    ``read(*, actor)`` returns ``TypePrices`` or ``None`` when there is no price list the actor reads.
    ``save(*, actor, code, label, amount, expected_revision, idempotency_key)`` creates the item of
    ``code`` (``expected_revision`` ``None``) or gives it a new price from today, authorizing by itself;
    it raises the errors of the services (``Forbidden``, ``Conflict("stale_revision")``, ``InvalidInput``
    with ``amount``).
    """

    code: str
    read: Callable[..., TypePrices | None]
    save: Callable[..., None]


@dataclass(frozen=True)
class BookingPortalStatus:
    """The patient portal of the clinic (#463): whether patients enter it, where, and who turns it on.

    ``url`` is the address the clinic gives its patients; ``configure_url_name`` a route of the portal's
    app that receives ``organization_id`` and authorizes by itself, "" when the actor may not open it.
    """

    is_open: bool
    url: str = ""
    configure_url_name: str = ""


@dataclass(frozen=True)
class BookingPortal:
    """The app of the patient portal; ``status(*, actor)`` returns a ``BookingPortalStatus`` or ``None``."""

    code: str
    status: Callable[..., BookingPortalStatus | None]


# One app gives each of them: with more than one active in an organization, the first by code answers.
TYPE_PRICING: dict[str, TypePricing] = {}
BOOKING_PORTALS: dict[str, BookingPortal] = {}


def add_provider(registry: dict[str, Any], kind: type, value: Any, caller: str | None) -> Any:
    """Keep ``value`` under its code, which starts with the label of the calling app."""
    what = kind.__name__
    if not isinstance(value, kind):
        raise TypeError(f"{what}: the registration takes a {what}.")
    if not isinstance(value.code, str) or not _CODE.fullmatch(value.code):
        raise ValueError(f"{what}: code must look like '<app_label>.<name>' (got {value.code!r}).")
    if caller is not None and caller != value.code.split(".", 1)[0]:
        raise ValueError(f"{what}: {caller} cannot register {value.code!r}.")
    if registry.get(value.code, value) != value:
        raise ValueError(f"{what}: {value.code!r} is already registered.")
    registry[value.code] = value
    return value


def active_provider(registry: dict[str, Any], actor: Any) -> Any:
    """The registered provider of an app active in the actor's organization, or ``None``."""
    from skeleton.service_api.applications import ApplicationService

    apps = ApplicationService()
    for code, value in sorted(registry.items()):
        if apps.is_enabled(actor=actor, app_id=code.split(".", 1)[0]):
            return value
    return None
