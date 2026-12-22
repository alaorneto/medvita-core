"""What other apps hand to the scheduling app (docs/extension-points.md of the repository).

The actions of an appointment go through the core's slot ``med_scheduling.appointment_actions``
(``interface_slots.py``, #177). ``AppointmentAction`` stays here for ``register_appointment_action``
of ``service_api``, deprecated since 0.4.0, which turns it into the equivalent slot contribution
(#178). ``register_completion_warning`` (#199) is a rule registry: what an app warns about before
an appointment is concluded (an encounter still a draft). ``register_row_marks`` (#462) is another:
what an app says of the rows of the desk, asked once for the whole list. A code is ``<app_label>.<name>`` of the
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
