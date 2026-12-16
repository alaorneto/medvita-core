"""Internal rules of the patients app. Only ``service_api.py`` (and the gateway operations) call this."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from django.utils import timezone
from django.utils.translation import gettext

from skeleton.tenancy.context import current_context

from . import validators
from .models import Patient, PatientRegistry

# Fields a person may write through PatientService.create/update; code, registry, status,
# anonymization and the processing restriction have their own operations.
WRITABLE_FIELDS = (
    "full_name",
    "social_name",
    "birth_date",
    "sex",
    "cpf",
    "national_health_card",
    "identity_document",
    "mother_name",
    "phone",
    "phone_secondary",
    "email",
    "contact_preference",
    "postal_code",
    "street",
    "number",
    "complement",
    "district",
    "city",
    "state",
    "notes",
)
TEXT_LIMITS = {
    "full_name": 200,
    "social_name": 200,
    "identity_document": 30,
    "mother_name": 200,
    "street": 120,
    "number": 20,
    "complement": 60,
    "district": 80,
    "city": 80,
    "notes": 4000,
}


def deterministic_id(kind: str, actor: Any, idempotency_key: str) -> uuid.UUID:
    """The sysid a repeatable creation gets from its idempotency key (same actor, same organization)."""
    organization = current_context().organization_id
    return uuid.uuid5(uuid.NAMESPACE_URL, f"med-patients:{kind}:{organization}:{actor.pk}:{idempotency_key}")


def update_registry_record(record: PatientRegistry, *, user: Any, values: dict[str, Any]) -> None:
    """Generic gateway update of a registry: only the name (the spec's write_fields)."""
    from django.core.exceptions import ValidationError

    name = str(values.get("name", record.name)).strip()
    if not name:
        raise ValidationError({"name": gettext("Informe o nome do cadastro.")})
    record.name = name
    record.save(update_fields={"name"})


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _date(value: object, field: str, errors: dict[str, list[str]]) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        errors[field] = [gettext("Informe uma data válida.")]
        return None


def clean_patient_values(values: dict[str, Any], *, partial: bool, today: date | None = None) -> dict[str, Any]:
    """Normalize and validate patient fields; errors name the field, never echo its value.

    ``partial`` validates only the fields given (an update); otherwise ``full_name`` is required.
    ``today`` is the clinic's (``clinic_today``, #217), which the service and the import jobs pass (#399);
    the active zone's when not given.
    """
    from skeleton.service_api import InvalidInput

    errors: dict[str, list[str]] = {}
    unknown = sorted(set(values) - set(WRITABLE_FIELDS))
    for name in unknown:
        errors[name] = [gettext("Campo não pode ser alterado por esta operação.")]
    clean: dict[str, Any] = {}
    for name, raw in values.items():
        if name in unknown:
            continue
        if name == "birth_date":
            value = _date(raw, name, errors)
            if value is not None and value > (today or timezone.localdate()):
                errors[name] = [gettext("A data de nascimento não pode ser futura.")]
            clean[name] = value
        elif name == "cpf":
            value = validators.digits(raw)
            if value and not validators.valid_cpf(value):
                errors[name] = [cpf_message(value)]
            clean[name] = value
        elif name == "national_health_card":
            value = validators.digits(raw)
            if value and not validators.valid_cns(value):
                errors[name] = [gettext("O CNS tem 15 dígitos e começa com 1, 2, 7, 8 ou 9. Confira o número.")]
            clean[name] = value
        elif name in ("phone", "phone_secondary"):
            value = validators.normalize_phone(raw)
            if not validators.valid_phone(value):
                errors[name] = [phone_message()]
            clean[name] = value
        elif name == "postal_code":
            value = validators.digits(raw)
            if not validators.valid_postal_code(value):
                errors[name] = [gettext("O CEP tem 8 dígitos.")]
            clean[name] = value
        elif name == "state":
            value = _text(raw).upper()
            if not validators.valid_state(value):
                errors[name] = [gettext("Escolha a UF na lista.")]
            clean[name] = value
        elif name == "email":
            value = _text(raw).lower()
            if value:
                from django.core.exceptions import ValidationError
                from django.core.validators import validate_email

                try:
                    validate_email(value)
                except ValidationError:
                    errors[name] = [email_message()]
            clean[name] = value
        elif name == "sex":
            value = _text(raw) or Patient.Sex.UNKNOWN
            if value not in Patient.Sex.values:
                errors[name] = [gettext("Escolha uma das opções.")]
            clean[name] = value
        elif name == "contact_preference":
            value = _text(raw) or Patient.ContactPreference.PHONE
            if value not in Patient.ContactPreference.values:
                errors[name] = [gettext("Escolha uma das opções.")]
            clean[name] = value
        else:
            value = _text(raw)
            if len(value) > TEXT_LIMITS.get(name, 200):
                errors[name] = [limit_message(TEXT_LIMITS.get(name, 200))]
            clean[name] = value
    if not partial or "full_name" in values:
        if not clean.get("full_name"):
            errors["full_name"] = [gettext("Informe o nome completo.")]
    if errors:
        raise InvalidInput(errors)
    return clean


# Messages that say what to fix and never repeat the value typed: a CPF is personal data (#159).
def cpf_message(value: str) -> str:
    """Why a CPF (its digits) is refused: how many digits are missing or left over, or the check digits."""
    from django.utils.translation import ngettext

    if len(value) < 11:
        missing = 11 - len(value)
        return ngettext("O CPF tem 11 dígitos; falta %(n)s.", "O CPF tem 11 dígitos; faltam %(n)s.", missing) % {
            "n": missing
        }
    if len(value) > 11:
        extra = len(value) - 11
        return ngettext("O CPF tem 11 dígitos; sobra %(n)s.", "O CPF tem 11 dígitos; sobram %(n)s.", extra) % {
            "n": extra
        }
    return gettext("Os dígitos verificadores não batem. Confira o número.")


def limit_message(limit: int) -> str:
    return gettext("Use até %(limit)s caracteres.") % {"limit": f"{limit:,}".replace(",", ".")}


def phone_message() -> str:
    return gettext("Informe DDD e número, com 10 ou 11 dígitos.")


def email_message() -> str:
    return gettext("Informe um e-mail como nome@exemplo.com.br.")


def apply_search_name(patient: Patient) -> None:
    patient.search_name = validators.search_name(patient.full_name, patient.social_name)


PHONE_END_DIGITS = 4


def search_filter(query: str) -> tuple[str, str]:
    """How a free-text query is matched: ``("cpf", value)``, ``("code", ...)``, ``("phone", ...)``,
    ``("short_phone", ...)`` or ``("name", ...)``.

    Only digits (with the marks of a phone or a CPF): 11 forming a valid CPF, or written with its
    dots, are a CPF; 4 or more are the end of a phone (#220), so "4321" finds "(21) 98765-4321";
    1 to 3 are too few to be one.
    """
    text = (query or "").strip()
    plain = validators.digits(text)
    if len(plain) == 11 and len(text.replace(".", "").replace("-", "").replace(" ", "")) == 11:
        if validators.valid_cpf(plain) or "." in text:
            return "cpf", plain
    if text[:1] in "Pp" and text[1:].isdigit():
        return "code", "P" + text[1:].zfill(6)
    if plain and plain == text.replace("(", "").replace(")", "").replace(" ", "").replace("-", "").lstrip("+"):
        return ("phone" if len(plain) >= PHONE_END_DIGITS else "short_phone"), plain
    return "name", validators.normalize_name(text)


def clean_guardian_values(values: dict[str, Any]) -> dict[str, Any]:
    from skeleton.service_api import InvalidInput

    from .models import PatientGuardian

    errors: dict[str, list[str]] = {}
    clean = {
        "name": _text(values.get("name")),
        "relationship": _text(values.get("relationship")) or PatientGuardian.Relationship.OTHER,
        "cpf": validators.digits(values.get("cpf")),
        "phone": validators.normalize_phone(values.get("phone")),
        "email": _text(values.get("email")).lower(),
        "is_legal_representative": bool(values.get("is_legal_representative")),
        "is_financial_responsible": bool(values.get("is_financial_responsible")),
        "notes": _text(values.get("notes")),
    }
    if not clean["name"] or len(clean["name"]) > 200:
        errors["name"] = [gettext("Informe o nome (até 200 caracteres).")]
    if clean["relationship"] not in PatientGuardian.Relationship.values:
        errors["relationship"] = [gettext("Escolha uma das opções.")]
    if clean["cpf"] and not validators.valid_cpf(clean["cpf"]):
        errors["cpf"] = [cpf_message(clean["cpf"])]
    if not validators.valid_phone(clean["phone"]):
        errors["phone"] = [phone_message()]
    if clean["email"]:
        from django.core.exceptions import ValidationError
        from django.core.validators import validate_email

        try:
            validate_email(clean["email"])
        except ValidationError:
            errors["email"] = [email_message()]
    if len(clean["notes"]) > 2000:
        errors["notes"] = [limit_message(2000)]
    if errors:
        raise InvalidInput(errors)
    return clean


def clean_coverage_values(values: dict[str, Any]) -> dict[str, Any]:
    from skeleton.service_api import InvalidInput

    errors: dict[str, list[str]] = {}
    clean = {
        "insurer_name": _text(values.get("insurer_name")),
        "insurer_code": validators.digits(values.get("insurer_code")),
        "plan_name": _text(values.get("plan_name")),
        "card_number": _text(values.get("card_number")),
        "holder_name": _text(values.get("holder_name")),
        "valid_until": _date(values.get("valid_until"), "valid_until", errors),
        "is_primary": bool(values.get("is_primary")),
    }
    if not clean["insurer_name"] or len(clean["insurer_name"]) > 120:
        errors["insurer_name"] = [gettext("Informe a operadora (até 120 caracteres).")]
    if clean["insurer_code"] and len(clean["insurer_code"]) != 6:
        errors["insurer_code"] = [gettext("O registro ANS tem 6 dígitos.")]
    if not clean["card_number"] or len(clean["card_number"]) > 40:
        errors["card_number"] = [gettext("Informe o número da carteirinha (até 40 caracteres).")]
    if len(clean["plan_name"]) > 120:
        errors["plan_name"] = [limit_message(120)]
    if len(clean["holder_name"]) > 200:
        errors["holder_name"] = [limit_message(200)]
    if errors:
        raise InvalidInput(errors)
    return clean


def needs_guardian(patient: Patient, actor: Any) -> bool:
    """A minor (by birth date) without a live legal representative: shown, never blocking."""
    from skeleton.access.policies import authorized_queryset

    from .models import PatientGuardian

    if patient.birth_date is None:
        return False
    from .clock import clinic_today

    today = clinic_today(actor=actor)
    born = patient.birth_date
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    if age >= 18:
        return False
    if actor is None:
        # In system_context (a notice, #294): the guardians of the patient found in the organization.
        rows = PatientGuardian.objects.all()
    else:
        rows = authorized_queryset(PatientGuardian, user=actor, action="read")
    return not rows.filter(patient=patient, is_legal_representative=True).exists()
