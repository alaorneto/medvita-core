"""Registries of rules other apps use to plug into the patients app (docs/extension-points.md of the repository).

The functions are re-exported by ``service_api``, the only module other apps may import, and are
called in ``ready()`` of the app that plugs in. Every registry:

- accepts only codes ``<app_label>.<name>`` whose app label is the calling app;
- refuses (``ValueError``) a code registered again with something else;
- shows a contribution only while its app is active in the current organization.

What other apps put on the patient page goes through the core's slots (``slots.py``, #175). The
DTOs ``PatientSection`` and ``SummaryPanel`` stay here for the deprecated ``register_patient_section``
and ``register_summary_panel`` of ``service_api``, which turn them into slot contributions (#178).
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

logger = logging.getLogger(__name__)

_CODE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
# Frames of this app's own plumbing: the caller is the first frame outside them.
_PLUMBING = ("applications.med_patients.extension", "applications.med_patients.service_api")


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


def _app_enabled(actor: Any, app: str) -> bool:
    """Whether ``app`` is active in the organization: by the actor, or by the context's tenant.

    The system context (a job, a consumer) and the portal's external context read the activation of
    the organization of the context: the external person asks the core's ``ApplicationService``
    nothing, it is not a member (#217: the clinic's clock in the portal pages).
    """
    from skeleton.tenancy.context import current_context

    context = current_context()
    if actor is None or context.external:
        from django.core.exceptions import PermissionDenied

        from skeleton.system.applications import require_application_enabled

        if not (context.system or context.external):
            return False
        try:
            require_application_enabled(app)
        except PermissionDenied:
            return False
        return True
    from skeleton.service_api.applications import ApplicationService

    return ApplicationService().is_enabled(actor=actor, app_id=app)


class Registry:
    """Contributions of the apps, by code; read back only for the apps active in the organization."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._items: dict[str, Any] = {}

    def add(self, code: str, value: Any, *, caller: str | None) -> Any:
        if not isinstance(code, str) or not _CODE.fullmatch(code):
            raise ValueError(f"{self.kind}: code must look like '<app_label>.<name>' (got {code!r}).")
        owner = code.split(".", 1)[0]
        if caller is not None and owner != caller:
            raise ValueError(f"{self.kind}: {caller} cannot register {code!r}, which belongs to {owner}.")
        existing = self._items.get(code)
        if existing is not None and existing != value:
            raise ValueError(f"{self.kind}: {code!r} is already registered.")
        self._items[code] = value
        return value

    def all(self) -> tuple[tuple[str, Any], ...]:
        return tuple(sorted(self._items.items()))

    def active(self, actor: Any) -> tuple[tuple[str, Any], ...]:
        """The contributions of apps active in the organization (the actor's context).

        With ``actor=None`` (a job or a consumer, in ``system_context``, #293) the activation is
        read from the organization of the context.
        """
        enabled: dict[str, bool] = {}
        result = []
        for code, value in self.all():
            app = code.split(".", 1)[0]
            if app not in enabled:
                enabled[app] = _app_enabled(actor, app)
            if enabled[app]:
                result.append((code, value))
        return tuple(result)

    def snapshot(self) -> dict[str, Any]:
        return dict(self._items)

    def restore(self, items: dict[str, Any]) -> None:
        self._items = dict(items)


@dataclass(frozen=True)
class ConsentPurpose:
    """A purpose of data processing a patient may consent to (beyond care itself)."""

    code: str
    label: Any  # Lazy gettext text.
    description: Any = ""
    utility_notices: bool = False


@dataclass(frozen=True)
class PatientSection:
    """A tab or shortcut on the patient page; ``url_name`` receives ``organization_id`` and ``patient_id``.

    Deprecated since 0.4.0 with ``register_patient_section`` (#178): contribute to the slot
    ``med_patients.tabs`` instead.

    The tabs go by use (#136): Resumo is 0 and Cadastro 50 (#461); an ``order`` below 50 puts the
    section before Cadastro (the suite uses 20, 30 and 40), one above it after.

    ``visible(actor=..., patient_id=...)``, when given, hides the tab from who would only find an
    empty page (a clinical tab for the reception, for example); a failure hides it too.

    ``icon`` names the concept whose icon the tab shows (#144): one of the suite
    (``med_icons.MED_CONCEPT_ICONS``) or of the core (``"privacy"|concept_icon``); empty, no icon.
    """

    code: str
    label: Any
    url_name: str
    order: int = 100
    visible: Callable[..., bool] | None = None
    icon: str = ""


@dataclass(frozen=True)
class SummaryPanel:
    """A panel of the "Resumo" tab, the first one of the patient page (#136).

    Deprecated since 0.4.0 with ``register_summary_panel`` (#178): contribute to the slot
    ``med_patients.summary`` instead.

    ``template`` is rendered in the page with ``organization_id``, ``patient_id`` and what
    ``context(actor=..., patient_id=...)`` returns (a mapping of names to values, read by the
    app's own service with the actor's access). ``visible(actor=..., patient_id=...)``, when given,
    hides the panel from who would read nothing in it (the allergies from the reception, for
    example); a failure of either, or of the template, hides the panel too.
    """

    code: str
    label: Any  # Lazy gettext text.
    template: str
    order: int = 100
    visible: Callable[..., bool] | None = None
    context: Callable[..., Mapping[str, Any]] | None = None
    icon: str = ""  # The concept whose icon the panel title shows (#144), as PatientSection.icon.

    def __post_init__(self) -> None:
        if not isinstance(self.template, str) or not self.template.endswith(".html"):
            raise ValueError(f"SummaryPanel {self.code!r}: template is the name of an .html template.")
        if type(self.order) is not int:
            raise ValueError(f"SummaryPanel {self.code!r}: order is an integer.")
        for name in ("visible", "context"):
            value = getattr(self, name)
            if value is not None and not callable(value):
                raise ValueError(f"SummaryPanel {self.code!r}: {name} is a callable.")


@dataclass(frozen=True, slots=True)
class TimelineEntry:
    """One item of the patient timeline. ``title`` never carries health data ("Consulta realizada")."""

    at: datetime
    source: str
    kind: str
    title: str
    url_name: str = ""
    url_args: tuple[str, ...] = ()


# The apps a clinic starts with (``suite.json``): their setup steps are the ones to follow, in order, and
# the only ones the counter counts. A step of any other app is turned on whenever the clinic wants (#463).
CORE_SETUP_APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")


@dataclass(frozen=True)
class SetupStep:
    """A step of the clinic setup list; ``is_done(actor=...)`` says whether it is complete.

    ``description`` says in a few words what the step turns on: the assistant shows it with the steps of
    the add-ons, which are optional and come after the clinic is ready ("Ligue quando quiser").
    """

    code: str
    label: Any
    url_name: str
    is_done: Callable[..., bool]
    order: int = 100
    description: Any = ""

    @property
    def optional(self) -> bool:
        return self.code.split(".", 1)[0] not in CORE_SETUP_APPS


CONSENT_PURPOSES = Registry("consent purpose")
NOTICE_SENDERS = Registry("notice sender")
RETENTION_GUARDS = Registry("retention guard")
TIMELINE_PROVIDERS = Registry("timeline provider")
DATA_PROVIDERS = Registry("patient data provider")
SETUP_STEPS = Registry("setup step")
PORTAL_PATIENTS = Registry("portal patients resolver")
# What a person of the portal sees and does for a patient (#423): a resolver gives the bare ``sysid``
# for all of it, or ``(sysid, scopes)`` for part of it, as the portal app decided (a companion who
# only follows the patient, say). ``act`` is acting for the patient: booking, answering, consenting.
PORTAL_SCOPES = ("appointments", "documents", "receipts", "act")
CLINIC_TIMEZONES = Registry("clinic time zone")
REGISTRIES = [
    CONSENT_PURPOSES,
    NOTICE_SENDERS,
    RETENTION_GUARDS,
    TIMELINE_PROVIDERS,
    DATA_PROVIDERS,
    SETUP_STEPS,
    PORTAL_PATIENTS,
    CLINIC_TIMEZONES,
]


def register_consent_purpose(purpose: ConsentPurpose) -> ConsentPurpose:
    """Declare a consent purpose; call it in ``ready()`` of the app that uses the consent."""
    if not isinstance(purpose, ConsentPurpose):
        raise TypeError("register_consent_purpose takes a ConsentPurpose.")
    return CONSENT_PURPOSES.add(purpose.code, purpose, caller=_caller_label())


def register_notice_sender(channel: str, sender: Callable[..., str]) -> Callable[..., str]:
    """Register a utility notice queue in the providing app's ready() (#409).

    The sender receives actor, patient_id, purpose, channel, destination, text and idempotency_key
    as keywords. It queues in the caller's transaction and returns "queued" or "duplicate".
    A reused key with different content must raise Conflict("idempotency_mismatch").
    """
    owner = _caller_label()
    if not owner or channel not in ("phone", "whatsapp", "email"):
        raise ValueError("A notice sender belongs to an app and a supported contact channel.")
    if not callable(sender):
        raise TypeError("register_notice_sender takes a callable.")
    return NOTICE_SENDERS.add(f"{owner}.{channel}", sender, caller=owner)


def notice_sender(actor: Any, channel: str) -> Callable[..., str] | None:
    """Resolve only this channel's active contributions. Never guess who may receive contact data."""
    from skeleton.service_api import Unavailable

    senders = [
        sender
        for code, sender in NOTICE_SENDERS.all()
        if code.endswith(f".{channel}") and _app_enabled(actor, code.split(".", 1)[0])
    ]
    if len(senders) > 1:
        raise Unavailable(code="ambiguous_notice_sender")
    if senders:
        return senders[0]
    return _queue_email if channel == "email" else None


def _queue_email(*, actor: Any, destination: str, text: str, idempotency_key: str, **kwargs: Any) -> str:
    from django.utils.translation import gettext

    from skeleton.service_api.mail import MailService

    receipt = MailService().send(
        actor=actor,
        to=destination,
        subject=gettext("Aviso da clínica"),
        text=text,
        idempotency_key=idempotency_key,
    )
    return "duplicate" if receipt.duplicate else "queued"


@dataclass(frozen=True, slots=True)
class RetentionHold:
    """Why a patient is kept, and until when (#461): what a retention guard returns to veto.

    ``until`` is the first day the guard no longer vetoes, as the law counts it from the last record
    known today (a new record moves it); ``None`` when the guard cannot tell. The page of the patient's
    privacy shows both to who manages the registry, so ``reason`` says the rule, never a clinical datum.
    """

    reason: str
    until: date | None = None

    def __str__(self) -> str:
        return self.reason


def register_retention_guard(
    code: str, guard: Callable[..., RetentionHold | str | None]
) -> Callable[..., RetentionHold | str | None]:
    """Declare a guard that may veto deleting or anonymizing a patient.

    ``guard(patient_id=...)`` returns a ``RetentionHold`` (the reason to keep the patient, shown to the
    administrator, and the day it ends), the reason alone as text, or ``None``. It runs inside the
    caller's organization context and must not open another one.
    """
    if not callable(guard):
        raise TypeError("register_retention_guard takes a callable.")
    return RETENTION_GUARDS.add(code, guard, caller=_caller_label())


def register_timeline_provider(code: str, provider: Callable[..., tuple[TimelineEntry, ...]]) -> Callable[..., Any]:
    """Add items to the patient timeline.

    ``provider(*, actor, patient_id, before, limit)`` returns at most ``limit`` entries with
    ``at <= before`` (``before`` is ``None`` on the first page), newest first. It authorizes with
    its own service and returns ``()`` when the actor reads nothing.
    """
    if not callable(provider):
        raise TypeError("register_timeline_provider takes a callable.")
    return TIMELINE_PROVIDERS.add(code, provider, caller=_caller_label())


def register_patient_data_provider(
    code: str, provider: Callable[..., tuple[tuple[str, str], ...]]
) -> Callable[..., Any]:
    """Add a section to the data subject report: ``provider(*, actor, patient_id)`` returns (label, value) pairs."""
    if not callable(provider):
        raise TypeError("register_patient_data_provider takes a callable.")
    return DATA_PROVIDERS.add(code, provider, caller=_caller_label())


def register_setup_step(step: SetupStep) -> SetupStep:
    """Add a step to the clinic setup list."""
    if not isinstance(step, SetupStep):
        raise TypeError("register_setup_step takes a SetupStep.")
    return SETUP_STEPS.add(step.code, step, caller=_caller_label())


def register_portal_patients(code: str, resolver: Callable[..., Any]) -> Callable[..., Any]:
    """Say for which patients an external person of the portal acts (the portal app's link).

    ``resolver(*, actor, access_id)`` runs inside the portal (``external_context``) and returns the
    patients the person may act for (the patient, a child): only the ones the app linked to that
    access. Each item is the patient's ``sysid``, for everything the portal shows of them, or
    ``(sysid, scopes)``, for only the scopes of ``PORTAL_SCOPES`` given (#423): a scope it does not
    know gives nothing. Only the resolvers of the app that admitted the person
    (``ExternalAccessInfo.app_label``) are asked. It reads with its own app's service, marked
    ``allow_external``, so a disabled app answers nothing.
    """
    if not callable(resolver):
        raise TypeError("register_portal_patients takes a callable.")
    return PORTAL_PATIENTS.add(code, resolver, caller=_caller_label())


def register_clinic_timezone(code: str, provider: Callable[..., str | None]) -> Callable[..., str | None]:
    """Say which time zone the clinic's clock keeps (the scheduling's practice, #217).

    ``provider(*, actor)`` returns the IANA name of the clinic's zone, read with its own app's
    service, or ``None`` when the actor's organization has none (no practice set up, none readable).
    The pages of the suite show their hours in the first zone a provider of an active app gives
    (``clock.clinic_timezone``); a provider that fails, or gives a name the server does not know, is
    skipped.
    """
    if not callable(provider):
        raise TypeError("register_clinic_timezone takes a callable.")
    return CLINIC_TIMEZONES.add(code, provider, caller=_caller_label())


def call_safely(code: str, function: Callable[..., Any], **arguments: Any) -> tuple[bool, Any]:
    """Run a contribution; a failure is logged (by code and error type only) and reported as ``(False, None)``."""
    try:
        return True, function(**arguments)
    except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the patient page
        logger.warning("med_patients.contribution_failed", extra={"contribution": code, "error": type(exc).__name__})
        return False, None


def retention_vetoes(*, actor: Any, patient: Any) -> list[str]:
    """The reasons of ``retention_holds``, as text."""
    return [hold.reason for hold in retention_holds(actor=actor, patient=patient)]


def retention_holds(*, actor: Any, patient: Any) -> list[RetentionHold]:
    """What the guards of active apps say to keep the patient (empty: nothing vetoes).

    A guard that fails vetoes too: keeping a patient by mistake is reversible, erasing it is not.
    """
    from django.utils.translation import gettext

    holds = []
    for code, guard in RETENTION_GUARDS.active(actor):
        ok, found = call_safely(code, guard, patient_id=patient.pk)
        if not ok:
            holds.append(RetentionHold(gettext("Não foi possível confirmar a retenção ({code}).").format(code=code)))
        elif isinstance(found, RetentionHold):
            holds.append(found)
        elif found:
            holds.append(RetentionHold(str(found)))
    return holds


@contextmanager
def isolated_registries(*, empty: bool = False) -> Iterator[None]:
    """Tests only: changes to the registries inside the block are undone afterwards.

    With ``empty=True`` the block starts without the contributions the installed apps registered.
    """
    saved = [(registry, registry.snapshot()) for registry in REGISTRIES]
    if empty:
        for registry, _items in saved:
            registry.restore({})
    try:
        yield
    finally:
        for registry, items in saved:
            registry.restore(items)
