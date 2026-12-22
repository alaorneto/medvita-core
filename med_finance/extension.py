"""Registries other apps use to plug into the finance app (docs/extension-points.md of the repository).

The functions are re-exported by ``service_api``, the only module other apps may import, and are
called in ``ready()`` of the app that plugs in.

- ``register_charge_origin`` declares an app that creates charges through
  ``FinanceService.create_charge(origin_app=...)``; the label is shown next to the charge. An
  origin registered again with something else is refused (``ValueError``).
- ``register_bill_origin`` does the same for the bills to pay, through
  ``FinanceService.create_bill(origin_app=...)`` (the payout of Medvita Business, for example).
- ``register_payment_link`` gives the reminder of a charge the online payment link of an app, and
  ``register_charge_notices`` the notices an app already sent of the charges (#465).
- ``register_payment_consequence`` says what reversing a payment does to what an app keeps of it
  (the invoice, the health receipt), before the person confirms (#465).

- ``register_month_checks`` says what of the app still needs a look before the month goes to the
  accountant, and ``register_month_files`` adds its files to that download (#466).

The providers of the last five run only while their app is active in the organization, in a
savepoint: one that is refused or fails gives nothing, logged by code and error type.

The panels of the charge and of the receipt go through the core's slots (``slots.py``, #177). The
DTOs ``ChargePanel`` and ``ReceiptPanel`` stay here for the deprecated ``register_charge_panel`` and
``register_receipt_panel`` of ``service_api``, which turn them into slot contributions (#178).
Their codes are ``<app_label>.<name>`` of the calling app (``check_code``).
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

_LABEL = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_CODE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_PLUMBING = ("applications.med_finance.extension", "applications.med_finance.service_api")


@dataclass(frozen=True)
class ChargeOrigin:
    """An app that creates charges through ``FinanceService.create_charge(origin_app=...)``.

    ``third_party`` (#450) says its charges are owed by someone else, such as a health plan
    operator: they are the clinic's receivables, but never the patient's balance.
    """

    app_label: str
    label: Any
    third_party: bool = False


_origins: dict[str, ChargeOrigin] = {}


def register_charge_origin(origin: ChargeOrigin) -> ChargeOrigin:
    if not isinstance(origin, ChargeOrigin) or not _LABEL.fullmatch(origin.app_label or ""):
        raise ValueError(f"Invalid charge origin: {origin!r}.")
    existing = _origins.get(origin.app_label)
    if existing is not None and existing != origin:
        raise ValueError(f"The charge origin {origin.app_label} is already registered.")
    _origins[origin.app_label] = origin
    return origin


def charge_origin(app_label: str) -> ChargeOrigin | None:
    return _origins.get(app_label)


def third_party_origins() -> tuple[str, ...]:
    """The origins whose charges someone other than the patient owes (#450)."""
    return tuple(sorted(label for label, origin in _origins.items() if origin.third_party))


@dataclass(frozen=True)
class BillOrigin:
    """An app that creates bills to pay through ``FinanceService.create_bill(origin_app=...)`` (#231)."""

    app_label: str
    label: Any


_bill_origins: dict[str, BillOrigin] = {}


def register_bill_origin(origin: BillOrigin) -> BillOrigin:
    if not isinstance(origin, BillOrigin) or not _LABEL.fullmatch(origin.app_label or ""):
        raise ValueError(f"Invalid bill origin: {origin!r}.")
    existing = _bill_origins.get(origin.app_label)
    if existing is not None and existing != origin:
        raise ValueError(f"The bill origin {origin.app_label} is already registered.")
    _bill_origins[origin.app_label] = origin
    return origin


def bill_origin(app_label: str) -> BillOrigin | None:
    return _bill_origins.get(app_label)


# ------------------------------------------------------------- what other apps know of a charge (#465)


@dataclass(frozen=True)
class PaymentLink:
    """A live online payment link of a charge: its ``https://`` address and until when it takes a payment."""

    url: str
    expires_at: datetime | None = None


@dataclass(frozen=True)
class SentNotice:
    """A notice an app already sent of a charge (an automatic step, for example): when, how and what.

    ``channel`` is ``whatsapp``, ``email`` or ``phone``; ``label`` a short text of the app ("Cobrança
    automática"). Never the message, the contact or the patient's name.
    """

    charge_id: UUID
    sent_at: datetime
    channel: str
    label: Any


@dataclass(frozen=True)
class PaymentConsequence:
    """What reversing a payment does to what an app keeps of it: ``effects``, and ``follow_ups`` left to the person."""

    effects: tuple[Any, ...] = ()
    follow_ups: tuple[Any, ...] = ()


@dataclass(frozen=True)
class MonthCheck:
    """What still needs a look before the month goes to the accountant (#466), with where it is settled.

    ``label`` says what and how many ("3 notas fiscais por enviar"), without a patient; ``url`` is a path of
    the app's own page, which authorizes again, and ``action`` the text of its link.
    """

    label: Any
    url: str
    detail: Any = ""
    action: Any = ""


# The name of a file of the month: the subject and the period, never a person.
_FILE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,60}\.(csv|pdf|zip|xml|txt)")


@dataclass(frozen=True)
class MonthFile:
    """A file of the month for the accountant (#466): on its own, or with the others in one download.

    ``read()`` gives the bytes and runs only when the file is downloaded, in the request of who downloads:
    the provider already authorized the actor and ``read`` reads as the same actor. ``filename`` is lower
    case, without spaces, and never carries a person's data.
    """

    filename: str
    label: Any
    read: Callable[[], bytes]
    detail: Any = ""

    def __post_init__(self) -> None:
        if not _FILE_NAME.fullmatch(self.filename):
            raise ValueError(f"MonthFile: {self.filename!r} is not a file name of the month.")


# kind of provider -> code -> callable
_providers: dict[str, dict[str, Callable[..., Any]]] = {
    "link": {},
    "notices": {},
    "consequence": {},
    "month_checks": {},
    "month_files": {},
}


def _register(kind: str, code: str, provider: Callable[..., Any]) -> Callable[..., Any]:
    check_code(kind, code, _caller_label())
    if not callable(provider):
        raise ValueError(f"{kind}: the provider of {code!r} is a callable.")
    if _providers[kind].get(code, provider) != provider:
        raise ValueError(f"{kind}: {code!r} is already registered.")
    _providers[kind][code] = provider
    return provider


def register_payment_link(code: str, provider: Callable[..., Any]) -> Callable[..., Any]:
    """``provider(*, actor, charge_id)`` gives the live ``PaymentLink`` of the charge, or ``None``."""
    return _register("link", code, provider)


def register_charge_notices(code: str, provider: Callable[..., Any]) -> Callable[..., Any]:
    """``provider(*, actor, charge_ids)`` gives the ``SentNotice`` of up to 50 charges, read at once."""
    return _register("notices", code, provider)


def register_payment_consequence(code: str, provider: Callable[..., Any]) -> Callable[..., Any]:
    """``provider(*, actor, payment_id)`` gives a ``PaymentConsequence``, or ``None`` when there is nothing to say."""
    return _register("consequence", code, provider)


def register_month_checks(code: str, provider: Callable[..., Any]) -> Callable[..., Any]:
    """``provider(*, actor, start, end)`` gives the ``MonthCheck`` of a period, or none (#466).

    It runs with the page Resultado: a count or two, never a call to the outside.
    """
    return _register("month_checks", code, provider)


def register_month_files(code: str, provider: Callable[..., Any]) -> Callable[..., Any]:
    """``provider(*, actor, start, end)`` gives the ``MonthFile`` of a period that the actor may read (#466)."""
    return _register("month_files", code, provider)


def has_providers(kind: str) -> bool:
    return bool(_providers[kind])


def provided(kind: str, *, actor: Any, **arguments: Any) -> list[Any]:
    """What the providers of ``kind`` of the active apps answer, by code; a refusal or a failure gives nothing."""
    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    from skeleton.service_api import Forbidden, NotFound, Unavailable
    from skeleton.service_api.applications import ApplicationService

    found = []
    for code, provider in sorted(_providers[kind].items()):
        if not ApplicationService().is_enabled(actor=actor, app_id=code.split(".", 1)[0]):
            continue
        try:
            with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
                answer = provider(actor=actor, **arguments)
        except (PermissionDenied, NotFound, Forbidden, Unavailable):
            continue
        except Exception as exc:  # noqa: BLE001 - one app's failure never breaks the finance page
            logger.warning("med_finance.contribution_failed", extra={"contribution": code, "error": type(exc).__name__})
            continue
        if answer is not None:
            found.append(answer)
    return found


@dataclass(frozen=True)
class _Panel:
    code: str
    label: Any  # Lazy gettext text.
    template: str = ""
    url_name: str = ""
    order: int = 100
    visible: Callable[..., bool] | None = None
    context: Callable[..., Mapping[str, Any]] | None = None

    def __post_init__(self) -> None:
        if bool(self.template) == bool(self.url_name):
            raise ValueError(f"{type(self).__name__} {self.code!r}: give a template or a url_name, not both.")
        if type(self.order) is not int:
            raise ValueError(f"{type(self).__name__} {self.code!r}: order is an integer.")
        for name in ("visible", "context"):
            value = getattr(self, name)
            if value is not None and not callable(value):
                raise ValueError(f"{type(self).__name__} {self.code!r}: {name} is a callable.")


@dataclass(frozen=True)
class ChargePanel(_Panel):
    """A panel on the charge page, after the app's own content.

    Deprecated since 0.4.0 with ``register_charge_panel`` (#178): contribute to the slot
    ``med_finance.charge_panels`` instead.

    ``template`` is rendered in the page with ``organization_id``, ``charge_id`` and what
    ``context(actor=..., charge_id=...)`` returns; ``url_name``, instead, is a link to a page of the
    app that receives ``org`` and ``charge_id``. ``visible(actor=..., charge_id=...)``, when given,
    hides the panel; a failure of either hides it too. The panel gets the ``sysid`` only: what it
    shows comes from the service of the app that owns it.
    """


@dataclass(frozen=True)
class ReceiptPanel(_Panel):
    """A panel on the receipt page, like ``ChargePanel`` with ``receipt_id`` in place of ``charge_id``.

    Deprecated since 0.4.0 with ``register_receipt_panel`` (#178): contribute to the slot
    ``med_finance.receipt_panels`` instead.
    """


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


def check_code(kind: str, code: object, caller: str | None) -> str:
    """The rules of the old panel registries: ``<app_label>.<name>`` of the calling app (``ValueError`` otherwise)."""
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise ValueError(f"{kind}: code must look like '<app_label>.<name>' (got {code!r}).")
    owner = code.split(".", 1)[0]
    if caller is not None and owner != caller:
        raise ValueError(f"{kind}: {caller} cannot register {code!r}, which belongs to {owner}.")
    return code


@contextmanager
def isolated_origins() -> Iterator[dict[str, ChargeOrigin]]:
    """Tests only: registrations inside the block are undone afterwards."""
    saved = dict(_origins)
    try:
        yield _origins
    finally:
        _origins.clear()
        _origins.update(saved)


@contextmanager
def isolated_providers() -> Iterator[None]:
    """Tests only: the providers registered inside the block are undone afterwards."""
    saved = {kind: dict(items) for kind, items in _providers.items()}
    try:
        yield
    finally:
        for kind, items in saved.items():
            _providers[kind].clear()
            _providers[kind].update(items)
