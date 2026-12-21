"""Internal rules of the scheduling app. Only ``service_api.py`` (and its jobs and consumers) call this."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.utils.translation import gettext

from skeleton.service_api import InvalidInput

from . import validators
from .models import COLORS, REGIONAL_COUNCILS, AppointmentType, Modality, PaymentKind, Professional, Room

PRACTICE_FIELDS = ("name", "legal_name", "tax_id", "phone", "email", "address", "city", "state", "timezone")
PROFESSIONAL_FIELDS = (
    "display_name",
    "council",
    "council_number",
    "council_state",
    "council_region",
    "specialty",
    "rqe",
    "tax_id",
    "cns",
)
COUNCIL_FIELDS = ("council", "council_number", "council_state", "council_region")
ROOM_FIELDS = ("name", "kind", "is_active")
TYPE_FIELDS = (
    "name",
    "duration_minutes",
    "payment_kind",
    "modality",
    "color",
    "billing_code",
    "requires_room",
    "is_active",
    "online_booking",
    "discreet",
)
LIMITS = {
    "name": 120,
    "legal_name": 200,
    "phone": 20,
    "address": 300,
    "city": 80,
    "display_name": 200,
    "council_number": 20,
    "specialty": 120,
    "rqe": 20,
    "billing_code": 40,
}


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _limit(values: dict[str, Any], errors: dict[str, list[str]]) -> None:
    for name, size in LIMITS.items():
        if name in values and isinstance(values[name], str) and len(values[name]) > size:
            errors[name] = [gettext("Use até %(limit)s caracteres.") % {"limit": size}]


def tax_id_message(value: str) -> str:
    """Why a CPF or CNPJ (its digits) is refused, without repeating it (#159)."""
    if len(value) not in (11, 14):
        return gettext("Informe o CPF (11 dígitos) ou o CNPJ (14 dígitos).")
    return gettext("Os dígitos verificadores não batem. Confira o número.")


def clean_practice(values: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    errors: dict[str, list[str]] = {}
    clean: dict[str, Any] = {}
    for name, raw in values.items():
        if name == "tax_id":
            clean[name] = validators.digits(raw)
            if not validators.valid_tax_id(clean[name]):
                errors[name] = [tax_id_message(clean[name])]
        elif name == "phone":
            clean[name] = validators.normalize_phone(raw)
            if not validators.valid_phone(clean[name]):
                errors[name] = [gettext("Informe DDD e número, com 10 ou 11 dígitos.")]
        elif name == "state":
            clean[name] = _text(raw).upper()
            if not validators.valid_state(clean[name]):
                errors[name] = [gettext("Escolha a UF na lista.")]
        elif name == "timezone":
            clean[name] = _text(raw)
            if not validators.valid_timezone(clean[name]):
                errors[name] = [gettext("Fuso horário desconhecido.")]
        elif name == "email":
            clean[name] = _text(raw).lower()
        else:
            clean[name] = _text(raw)
    if (not partial or "name" in values) and not clean.get("name"):
        errors["name"] = [gettext("Informe o nome do consultório.")]
    _limit(clean, errors)
    if errors:
        raise InvalidInput(errors)
    return clean


def _region(raw: object) -> int | None | str:
    """The number of a council's region; ``"invalid"`` for anything but 1 to 99 (empty is ``None``)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, bool):
        return "invalid"
    try:
        number = int(str(raw).strip())
    except ValueError:
        return "invalid"
    return number if 1 <= number <= 99 else "invalid"


def clean_professional(
    values: dict[str, Any], *, partial: bool, current: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The values of a professional; ``current`` is what a professional being changed has now.

    The council is checked as a whole when it is new or one of its fields changes (#210): a
    council by region takes the region (1 to 99) and never the UF; a council by UF never keeps a
    region. A change that leaves the council alone keeps an old UF in a regional council valid.
    """
    errors: dict[str, list[str]] = {}
    clean: dict[str, Any] = {}
    for name, raw in values.items():
        if name == "tax_id":
            clean[name] = validators.digits(raw)
            if clean[name] and not validators.valid_cpf(clean[name]):
                errors[name] = [
                    gettext("O CPF tem 11 dígitos.")
                    if len(clean[name]) != 11
                    else gettext("Os dígitos verificadores não batem. Confira o número.")
                ]
        elif name == "cns":
            clean[name] = validators.digits(raw)
            if clean[name] and not validators.valid_cns(clean[name]):
                errors[name] = [gettext("O CNS tem 15 dígitos e começa com 1, 2, 7, 8 ou 9. Confira o número.")]
        elif name == "council":
            clean[name] = _text(raw) or Professional.Council.CRM
            if clean[name] not in Professional.Council.values:
                errors[name] = [gettext("Escolha um conselho.")]
        elif name == "council_state":
            clean[name] = _text(raw).upper()
            if not validators.valid_state(clean[name]):
                errors[name] = [gettext("Escolha a UF na lista.")]
        elif name == "council_region":
            region = _region(raw)
            if region == "invalid":
                errors[name] = [gettext("Informe a região do conselho, de 1 a 99.")]
            else:
                clean[name] = region
        else:
            clean[name] = _text(raw)
    if (not partial or "display_name" in values) and not clean.get("display_name"):
        errors["display_name"] = [gettext("Informe o nome do profissional.")]
    if not errors and (not partial or any(name in values for name in COUNCIL_FIELDS)):
        _check_council(clean, current or {}, errors)
    _limit(clean, errors)
    if errors:
        raise InvalidInput(errors)
    return clean


def _check_council(clean: dict[str, Any], current: dict[str, Any], errors: dict[str, list[str]]) -> None:
    """A council by region takes its region and drops the UF; one by UF drops the region."""
    council = clean.get("council", current.get("council", Professional.Council.CRM))
    region = clean.get("council_region", current.get("council_region"))
    state = clean.get("council_state", current.get("council_state", ""))
    number = clean.get("council_number", current.get("council_number", ""))
    if council not in REGIONAL_COUNCILS:
        clean["council_region"] = None
        return
    if region is None and (number or state):
        name = Professional.Council(council).label
        errors["council_region"] = [
            gettext("O %(council)s é organizado por região: informe o número da região (1 a 99), não a UF.")
            % {"council": name}
            if state
            else gettext("Informe a região do conselho, de 1 a 99.")
        ]
        return
    clean["council_state"] = ""


def room_key(name: str) -> str:
    """The name of a room as two names compare (#211): without case and with the spaces folded."""
    return " ".join(str(name).split()).casefold()


def clean_room(values: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    errors: dict[str, list[str]] = {}
    clean: dict[str, Any] = {}
    if "name" in values or not partial:
        clean["name"] = " ".join(_text(values.get("name")).split())
        if not clean["name"] or len(clean["name"]) > 80:
            errors["name"] = [gettext("Informe o nome (até 80 caracteres).")]
    if "kind" in values or not partial:
        clean["kind"] = _text(values.get("kind")) or Room.Kind.ROOM
        if clean["kind"] not in Room.Kind.values:
            errors["kind"] = [gettext("Escolha sala ou equipamento.")]
    if "is_active" in values:
        clean["is_active"] = bool(values["is_active"])
    if errors:
        raise InvalidInput(errors)
    return clean


def clean_type(values: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    import re

    errors: dict[str, list[str]] = {}
    clean: dict[str, Any] = {}
    if "code" in values:
        clean["code"] = _text(values["code"]).lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", clean["code"]):
            errors["code"] = [gettext("Use letras minúsculas, dígitos, hífen ou sublinhado (até 40).")]
    for name in ("name", "billing_code", "color"):
        if name in values or (not partial and name != "billing_code"):
            clean[name] = _text(values.get(name))
    if "color" in clean:
        clean["color"] = clean["color"] or "blue"
        if clean["color"] not in COLORS:
            errors["color"] = [gettext("Cor desconhecida.")]
    if "duration_minutes" in values or not partial:
        duration = values.get("duration_minutes", 30)
        if type(duration) is not int or not 5 <= duration <= 480:
            errors["duration_minutes"] = [gettext("Use de 5 a 480 minutos.")]
        clean["duration_minutes"] = duration
    if "payment_kind" in values or not partial:
        # Absent on creation is the private default; a value that came, even empty, is what was asked.
        clean["payment_kind"] = _text(values["payment_kind"]) if "payment_kind" in values else "private"
        if clean["payment_kind"] not in PaymentKind.values:
            errors["payment_kind"] = [gettext("Forma de pagamento desconhecida.")]
    if "modality" in values or not partial:
        clean["modality"] = _text(values["modality"]) if "modality" in values else "in_person"
        if clean["modality"] not in Modality.values:
            errors["modality"] = [gettext("Modalidade desconhecida.")]
    for name in ("requires_room", "is_active", "online_booking", "discreet"):
        if name in values:
            clean[name] = bool(values[name])
    if (not partial or "name" in values) and not clean.get("name"):
        errors["name"] = [gettext("Informe o nome do tipo de atendimento.")]
    if not partial and "code" not in values:
        errors["code"] = [gettext("Informe o código.")]
    _limit(clean, errors)
    if errors:
        raise InvalidInput(errors)
    return clean


__all__ = ["AppointmentType", "Room"]


def valid_coverages(coverages: Any, day: date) -> tuple[Any, ...]:
    """The health plan cards valid on ``day`` (#207): without an end, or ending that day or later."""
    return tuple(item for item in coverages if item.valid_until is None or item.valid_until >= day)
