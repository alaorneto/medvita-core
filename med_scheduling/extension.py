"""What other apps hand to the deprecated ``register_appointment_action`` (docs/extension-points.md of the repository).

The actions of an appointment go through the core's slot ``med_scheduling.appointment_actions``
(``interface_slots.py``, #177). ``AppointmentAction`` stays here for ``register_appointment_action``
of ``service_api``, deprecated since 0.4.0, which turns it into the equivalent slot contribution
(#178). A code is ``<app_label>.<name>`` of the calling app; registering it again with something
else is a ``ValueError``.
"""

from __future__ import annotations

import re
import sys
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
