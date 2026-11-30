"""The interface slot of the appointment (#177): the actions other apps put on it through the core.

``med_scheduling`` declares one slot of the core (``skeleton.system.slots``) in ``ready()``; any app
fills it with ``contribute(SlotContribution(slot="med_scheduling.appointment_actions", ...))`` by
name only, without importing this app. The name, kind and subject are the public contract of the
app (``docs/service-api.md``): renaming one silently switches its contributions off. (This module is
not ``slots.py``: that one holds the free time slots of a schedule.)

| Slot | Kind | Subject | Where |
|---|---|---|---|
| ``med_scheduling.appointment_actions`` | action | ``appointment_id`` | Appointment page toolbar; the reception board row of an appointment that arrived, is in progress or is over |

The subject is only the appointment's ``sysid``. A contribution says in which states of the
appointment it fits through ``visible(*, actor, appointment_id)``, reading the state by
``SchedulingService`` (a dependency of the contributing app): the core hides what ``visible``
refuses. ``context``, optional, may still disable an action (``False``), as the core says.

The actions keep the screens' own frame (the first one is the main action of the appointment page,
the icon of the concept, a form with CSRF for ``method="post"``), so ``SchedulingService.
appointment_actions`` lists them, next to the legacy ``register_appointment_action``, with
``visible_actions``: the same filter the core applies, through public services and without a
request; it never runs ``context``. The views draw them, running through the core
(``resolve_slot``) only a contribution that has a ``context``.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from django.utils.translation import gettext_lazy

from skeleton.system.slots import Slot, SlotContribution

logger = logging.getLogger(__name__)

APPOINTMENT_ACTIONS = "med_scheduling.appointment_actions"

SLOTS = (
    Slot(
        name=APPOINTMENT_ACTIONS,
        owner_app="med_scheduling",
        kind="action",
        subject=("appointment_id",),
        label=gettext_lazy("Ações da consulta"),
        description=gettext_lazy(
            "Botões na página da consulta (o primeiro é a ação principal) e na linha da consulta no quadro "
            "da recepção, depois da chegada."
        ),
        audience="member",
        limit=6,
    ),
)
BY_NAME = {slot.name: slot for slot in SLOTS}

# The concept whose icon (#144) a suite action shows, by contribution name. The core's contribution
# has no icon: an action of another app shows its label alone.
ACTION_ICONS = {
    "med_records.attend": "encounter",
    "med_finance.collect": "payment",
}


def declare_slots() -> None:
    """Called in ``ready()``: the slot of the appointment actions."""
    from skeleton.system.slots import declare_slot

    for slot in SLOTS:
        declare_slot(slot)


def _candidates() -> list[SlotContribution]:
    from skeleton.service_api.inspection import app_slots

    rows = [item for found in app_slots().values() for item in found.contributions if item.slot == APPOINTMENT_ACTIONS]
    return sorted(rows, key=lambda item: (item.order, item.name))


def _declared() -> bool:
    from skeleton.service_api.inspection import app_slots

    found = app_slots().get("med_scheduling")
    return found is not None and any(slot.name == APPOINTMENT_ACTIONS for slot in found.slots)


def contribution_of(name: str) -> SlotContribution | None:
    """The contribution to the slot named ``name``, or ``None`` (an action of the legacy registry)."""
    return next((item for item in _candidates() if item.name == name), None)


def _passes_gate(contribution: SlotContribution, *, actor: Any, capabilities: list[tuple[str, ...]]) -> bool:
    from skeleton.service_api.access import AccessService

    if contribution.table_key and not AccessService().can(
        actor=actor, action=contribution.action, table_key=contribution.table_key
    ):
        return False
    if contribution.capability:
        if not capabilities:
            capabilities.append(AccessService().capabilities(actor=actor))
        if contribution.capability not in capabilities[0]:
            return False
    return True


def _shown(contribution: SlotContribution, *, actor: Any, appointment_id: UUID) -> bool:
    """``visible`` in a savepoint: a refusal hides the action, any other error hides it and is logged."""
    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    from skeleton.service_api import Forbidden, NotFound, Unavailable

    if contribution.visible is None:
        return True
    try:
        with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
            return bool(contribution.visible(actor=actor, appointment_id=appointment_id))
    except (PermissionDenied, NotFound, Forbidden, Unavailable):
        return False
    except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the appointment page
        logger.warning(
            "med_scheduling.contribution_failed", extra={"contribution": contribution.name, "error": type(exc).__name__}
        )
        return False


def visible_actions(*, actor: Any, appointment_id: UUID) -> tuple[SlotContribution, ...]:
    """The contributions to the slot the actor sees for the appointment, by ``order`` then name.

    The same filter the core applies (both apps effective in the organization, a route to go to,
    the optional gate, ``visible``), through public services, cut at the slot's limit. It never
    runs ``context``. Empty when the slot is not declared (a test without contributions).
    """
    from skeleton.service_api.applications import ApplicationService

    slot = BY_NAME[APPOINTMENT_ACTIONS]
    if not _declared():
        return ()
    applications = ApplicationService()
    enabled: dict[str, bool] = {}
    capabilities: list[tuple[str, ...]] = []
    shown = []
    for contribution in _candidates():
        if len(shown) >= slot.limit:
            break
        app = contribution.owner_app
        if app not in enabled:
            enabled[app] = applications.is_enabled(actor=actor, app_id=app)
        if not enabled[app] or not contribution.url_name:
            continue
        if not _passes_gate(contribution, actor=actor, capabilities=capabilities):
            continue
        if not _shown(contribution, actor=actor, appointment_id=appointment_id):
            continue
        shown.append(contribution)
    return tuple(shown)
