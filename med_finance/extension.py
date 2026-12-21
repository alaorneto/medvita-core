"""Registries other apps use to plug into the finance app (docs/extension-points.md of the repository).

The functions are re-exported by ``service_api``, the only module other apps may import, and are
called in ``ready()`` of the app that plugs in.

- ``register_charge_origin`` declares an app that creates charges through
  ``FinanceService.create_charge(origin_app=...)``; the label is shown next to the charge. An
  origin registered again with something else is refused (``ValueError``).
- ``register_bill_origin`` does the same for the bills to pay, through
  ``FinanceService.create_bill(origin_app=...)`` (the payout of Medvita Business, for example).

The panels of the charge and of the receipt go through the core's slots (``slots.py``, #177). The
DTOs ``ChargePanel`` and ``ReceiptPanel`` stay here for the deprecated ``register_charge_panel`` and
``register_receipt_panel`` of ``service_api``, which turn them into slot contributions (#178).
Their codes are ``<app_label>.<name>`` of the calling app (``check_code``).
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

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
