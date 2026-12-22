"""The interface slot of the appointment (#177): the actions other apps put on it through the core.

``med_scheduling`` declares one slot of the core (``skeleton.system.slots``) in ``ready()``; any app
fills it with ``contribute(SlotContribution(slot="med_scheduling.appointment_actions", ...))`` by
name only, without importing this app. The name, kind and subject are the public contract of the
app (``docs/service-api.md``): renaming one silently switches its contributions off. (This module is
not ``slots.py``: that one holds the free time slots of a schedule.)

| Slot | Kind | Subject | Where |
|---|---|---|---|
| ``med_scheduling.appointment_actions`` | action | ``appointment_id`` | Appointment page toolbar; the reception board row of an appointment that arrived, is in progress or is over |
| ``med_scheduling.appointment_panels`` | panel | ``appointment_id`` | Appointment page, below the details (#302); drawn by the core |
| ``med_scheduling.reception_highlights`` | highlight | ``practice_id`` | Reception counts, after the app's own three (#319): the first highlight of the first contribution |
| ``med_scheduling.tabs`` | tab | ``organization_id`` | The strip of tabs of the agenda, between "Recepção" and "Lista de espera" (#462): a list of another app about the day's work |
| ``med_scheduling.turn_highlights`` | highlight | ``appointment_id``, ``patient_id`` | The patient in turn on the professional's home (#460), on the "Dia" and on the appointment page, "Antes de atender" (#462), once arrived: a neutral highlight is text of the detail line, any other tone is a chip |

The subject is only the appointment's ``sysid``. A contribution says in which states of the
appointment it fits through ``visible(*, actor, appointment_id)``, reading the state by
``SchedulingService`` (a dependency of the contributing app): the core hides what ``visible``
refuses. ``context``, optional, may still disable an action (``False``), as the core says.

The actions keep the screens' own frame (the first one is the main action of the appointment page,
the icon of the concept, a form with CSRF for ``method="post"``), so ``SchedulingService.
appointment_actions`` lists them with ``visible_actions``: the same filter the core applies, through
public services and without a request; it never runs ``context``. The views draw them, running
through the core (``resolve_slot``) only a contribution that has a ``context``.

The deprecated ``register_appointment_action`` (#178) turns an ``AppointmentAction`` into the
equivalent contribution here (``action_contribution``): ``<code>_action``, a POST, with its states as
``visible`` (``LegacyStatuses``) and the action's code as the page code.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.utils.translation import gettext_lazy

from skeleton.system.slots import Slot, SlotContribution

logger = logging.getLogger(__name__)

APPOINTMENT_ACTIONS = "med_scheduling.appointment_actions"
APPOINTMENT_PANELS = "med_scheduling.appointment_panels"
RECEPTION_HIGHLIGHTS = "med_scheduling.reception_highlights"
TURN_HIGHLIGHTS = "med_scheduling.turn_highlights"
AGENDA_TABS = "med_scheduling.tabs"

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
    # Panels about the appointment (#302): the state of a reminder, a confirmation, a payment of
    # another app. The core draws them (``{% render_slot %}``) with the subject only; each ``context``
    # authorizes through a service, as the actions do.
    Slot(
        name=APPOINTMENT_PANELS,
        owner_app="med_scheduling",
        kind="panel",
        subject=("appointment_id",),
        label=gettext_lazy("Painéis da consulta"),
        description=gettext_lazy("Painéis de outras apps na página da consulta, abaixo dos dados da consulta."),
        audience="member",
        limit=4,
    ),
    # A count of another app among the reception's (#319): "A receber hoje" of the finance app. The
    # subject is the practice; the reception draws one highlight as a card like its own counts.
    Slot(
        name=RECEPTION_HIGHLIGHTS,
        owner_app="med_scheduling",
        kind="highlight",
        subject=("practice_id",),
        label=gettext_lazy("Contagens da recepção"),
        description=gettext_lazy(
            "Um cartão de outra app ao lado das contagens da recepção, como o que há a receber hoje."
        ),
        audience="member",
        limit=1,
    ),
    # A list of another app about the day's work of the agenda (#462): the teleconsultations. A link of the
    # same strip of tabs in every page of the app.
    Slot(
        name=AGENDA_TABS,
        owner_app="med_scheduling",
        kind="tab",
        subject=("organization_id",),
        label=gettext_lazy("Abas da agenda"),
        description=gettext_lazy("Uma aba de outra app entre Recepção e Lista de espera, como as teleconsultas."),
        audience="member",
        limit=3,
    ),
    # What the professional needs to know before calling the patient in turn (#460): an allergy, an
    # exam out of range, the plan that expires. Only of a patient who arrived, so opening the home
    # reads nobody's record before there is an encounter to prepare; what a contribution reads of a
    # record leaves its trail through the service of that app.
    Slot(
        name=TURN_HIGHLIGHTS,
        owner_app="med_scheduling",
        kind="highlight",
        subject=("appointment_id", "patient_id"),
        label=gettext_lazy("Paciente da vez"),
        description=gettext_lazy(
            "O que o profissional precisa saber do paciente da vez, no destaque do início, depois da chegada."
        ),
        audience="member",
        limit=6,
    ),
)
BY_NAME = {slot.name: slot for slot in SLOTS}

# The concept whose icon (#144) a suite action shows, by page code. The core's contribution has no
# icon: an action of another app shows its label alone, unless it came with one through the
# deprecated ``register_appointment_action`` (#178).
ACTION_ICONS = {
    "med_records.attend": "encounter",
    "med_records.resume": "encounter",
    "med_finance.collect": "payment",
}


def declare_slots() -> None:
    """Called in ``ready()``: the slots of the appointment and of the reception."""
    from skeleton.system.slots import declare_slot

    for slot in SLOTS:
        declare_slot(slot)


def _candidates(name: str = APPOINTMENT_ACTIONS) -> list[SlotContribution]:
    from skeleton.service_api.inspection import app_slots

    rows = [item for found in app_slots().values() for item in found.contributions if item.slot == name]
    return sorted(rows, key=lambda item: (item.order, item.name))


def _declared() -> bool:
    from skeleton.service_api.inspection import app_slots

    found = app_slots().get("med_scheduling")
    return found is not None and any(slot.name == APPOINTMENT_ACTIONS for slot in found.slots)


def page_code(contribution: SlotContribution) -> str:
    """The code the screens and ``AppointmentActionInfo`` give an action: its name, or the code of a deprecated one."""
    visible = contribution.visible
    return visible.code if isinstance(visible, LegacyStatuses) else contribution.name


def icon_of(contribution: SlotContribution) -> str:
    return ACTION_ICONS.get(page_code(contribution), "")


def contribution_of(code: str) -> SlotContribution | None:
    """The contribution to the slot whose page code is ``code``, or ``None``."""
    return next((item for item in _candidates() if page_code(item) == code), None)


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


def visible_actions(*, actor: Any, appointment_id: UUID) -> tuple[SlotContribution, ...]:
    """The contributions to the slot the actor sees for the appointment, by ``order`` then name.

    The same filter the core applies (both apps effective in the organization, a route to go to,
    the optional gate, ``visible``), through public services, cut at the slot's limit. It never
    runs ``context``. Empty when the slot is not declared (a test without contributions).
    """
    return visible_actions_of(actor=actor, appointment_ids=(appointment_id,))[appointment_id]


def visible_actions_of(*, actor: Any, appointment_ids: tuple[UUID, ...]) -> dict[UUID, tuple[SlotContribution, ...]]:
    """``visible_actions`` for each appointment of a list (#462), with one savepoint per contribution."""
    from skeleton.service_api.applications import ApplicationService

    slot = BY_NAME[APPOINTMENT_ACTIONS]
    shown: dict[UUID, list[SlotContribution]] = {pk: [] for pk in appointment_ids}
    if not shown or not _declared():
        return {pk: () for pk in shown}
    applications = ApplicationService()
    enabled: dict[str, bool] = {}
    capabilities: list[tuple[str, ...]] = []
    for contribution in _candidates():
        asked = tuple(pk for pk, found in shown.items() if len(found) < slot.limit)
        if not asked:
            break
        app = contribution.owner_app
        if app not in enabled:
            enabled[app] = applications.is_enabled(actor=actor, app_id=app)
        if not enabled[app] or not contribution.url_name:
            continue
        if not _passes_gate(contribution, actor=actor, capabilities=capabilities):
            continue
        for pk in _shown_among(contribution, actor=actor, appointment_ids=asked):
            shown[pk].append(contribution)
    return {pk: tuple(found) for pk, found in shown.items()}


def reads_turn(*, actor: Any, appointment_id: UUID, patient_id: UUID) -> bool:
    """Whether some app has something for the actor to read before the visit (#462): it never runs ``context``.

    The appointment page asks for "Antes de atender" only then, so who reads no chart sees no place for it.
    """
    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    from skeleton.service_api import Forbidden, NotFound, Unavailable
    from skeleton.service_api.applications import ApplicationService

    applications, capabilities = ApplicationService(), []
    for contribution in _candidates(TURN_HIGHLIGHTS):
        if not applications.is_enabled(actor=actor, app_id=contribution.owner_app):
            continue
        if not _passes_gate(contribution, actor=actor, capabilities=capabilities):
            continue
        try:
            with transaction.atomic():
                if contribution.visible is None or contribution.visible(
                    actor=actor, appointment_id=appointment_id, patient_id=patient_id
                ):
                    return True
        except (PermissionDenied, NotFound, Forbidden, Unavailable):
            continue
        except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the appointment page
            _log_failure(contribution, exc)
    return False


def _shown_among(contribution: SlotContribution, *, actor: Any, appointment_ids: tuple[UUID, ...]) -> list[UUID]:
    """The appointments the contribution shows on; a database error on one is retried apart, so it costs only that one."""
    from django.db import DatabaseError, transaction

    if contribution.visible is None:
        return list(appointment_ids)
    if len(appointment_ids) > 1:
        try:
            with transaction.atomic():
                return [
                    pk
                    for pk in appointment_ids
                    if _asks_visible(contribution, actor=actor, appointment_id=pk, raising=DatabaseError)
                ]
        except DatabaseError:
            pass  # The savepoint was undone: each one is asked in its own below.
    found = []
    for pk in appointment_ids:
        try:
            with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
                if _asks_visible(contribution, actor=actor, appointment_id=pk, raising=DatabaseError):
                    found.append(pk)
        except DatabaseError as exc:
            _log_failure(contribution, exc)
    return found


def _log_failure(contribution: SlotContribution, exc: Exception) -> None:
    logger.warning(
        "med_scheduling.contribution_failed", extra={"contribution": contribution.name, "error": type(exc).__name__}
    )


def _asks_visible(contribution: SlotContribution, *, actor: Any, appointment_id: UUID, raising: type) -> bool:
    """``visible`` of one appointment: a refusal hides the action, any other error hides it and is logged."""
    from django.core.exceptions import PermissionDenied

    from skeleton.service_api import Forbidden, NotFound, Unavailable

    try:
        return bool(contribution.visible(actor=actor, appointment_id=appointment_id))
    except (PermissionDenied, NotFound, Forbidden, Unavailable):
        return False
    except raising:
        raise
    except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the appointment page
        _log_failure(contribution, exc)
        return False


# ----------------------------------------------------------------- deprecated registry (#178)


@dataclass(frozen=True)
class LegacyStatuses:
    """The ``visible`` of an action of ``register_appointment_action``: the states in which it fits.

    The appointment's state is read through ``SchedulingService`` with the actor's access (NotFound
    hides the action), as "Atender" and "Receber" do. It carries the action's code, the page code.
    """

    code: str
    statuses: tuple[str, ...]

    def __call__(self, *, actor: Any, appointment_id: UUID) -> bool:
        from .service_api import SchedulingService

        detail = SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
        return detail.appointment.status in self.statuses


def action_contribution(action: Any) -> SlotContribution:
    """The contribution to the slot equivalent to an ``AppointmentAction``: ``<code>_action``, a POST.

    Label, order and route are the action's; its ``statuses`` become ``visible``.
    """
    return SlotContribution(
        slot=APPOINTMENT_ACTIONS,
        name=action.code + "_action",
        owner_app=action.code.split(".", 1)[0],
        label=action.label,
        order=action.order,
        visible=LegacyStatuses(action.code, tuple(action.statuses)),
        url_name=action.url_name,
        method="post",
    )


def contribute_legacy(action: Any, *, caller: str | None) -> None:
    """Register a deprecated action as its slot contribution, with the rules of the old registry.

    A code ``<app_label>.<name>`` of the calling app; the same action again accepted, another one
    under the same code refused (``ValueError``). Its icon goes to ``ACTION_ICONS`` by code, unless
    the suite already gives one.
    """
    from django.core.exceptions import ImproperlyConfigured

    from skeleton.system.slots import contribute

    from .extension import check_code

    check_code(action.code, caller)
    try:
        contribute(action_contribution(action))
    except ImproperlyConfigured as error:
        raise ValueError(f"appointment action: {action.code!r} cannot be registered: {error}") from None
    if action.icon:
        ACTION_ICONS.setdefault(action.code, action.icon)
