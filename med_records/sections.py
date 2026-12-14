"""Validation of structured sections and the eight basic section types (pure functions, no ORM)."""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from skeleton.service_api import InvalidInput

from .extension import SectionField, SectionType

TEXT_LIMIT = 500
LONG_TEXT_LIMIT = 20_000
FREE_TEXT_LIMIT = 50_000
ICD10_CODE = re.compile(r"^[A-Z][0-9]{2}(\.[0-9A-Z]{1,2})?$")
ICD10_LIMIT = 20


def _error(name: str, message: str) -> InvalidInput:
    return InvalidInput({f"data.{name}": [message]})


# The messages say what to type and never repeat the value typed, which is health data (#157).
def _decimal(field: SectionField, value: Any) -> str:
    message = gettext("Use só números, com vírgula para decimais (ex.: 36,5).")
    if isinstance(value, bool):
        raise _error(field.name, message)
    try:
        number = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        raise _error(field.name, message) from None
    if not number.is_finite():
        raise _error(field.name, message)
    _range(field, number)
    return format(number.normalize(), "f")


def _shown(number: Any) -> str:
    """A bound of a field as the page writes it: a comma for decimals ("0,3")."""
    return format(Decimal(str(number)).normalize(), "f").replace(".", ",")


def _range(field: SectionField, number: Any) -> None:
    low = field.min is not None and number < Decimal(str(field.min))
    high = field.max is not None and number > Decimal(str(field.max))
    if not (low or high):
        return
    values = {
        "min": _shown(field.min) if field.min is not None else "",
        "max": _shown(field.max) if field.max is not None else "",
        "unit": f" {field.unit}" if field.unit else "",
    }
    if field.min is not None and field.max is not None:
        text = gettext("Use um valor entre %(min)s e %(max)s%(unit)s.")
    elif field.min is not None:
        text = gettext("Use um valor a partir de %(min)s%(unit)s.")
    else:
        text = gettext("Use um valor até %(max)s%(unit)s.")
    raise _error(field.name, text % values)


def _integer(field: SectionField, value: Any) -> int:
    message = gettext("Use só números inteiros.")
    if isinstance(value, bool):
        raise _error(field.name, message)
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,9}", value.strip()):
        value = int(value.strip())
    if type(value) is not int:
        raise _error(field.name, message)
    _range(field, Decimal(value))
    return value


def _text(field: SectionField, value: Any, limit: int) -> str:
    if not isinstance(value, str):
        raise _error(field.name, gettext("Informe um texto."))
    if len(value) > limit:
        raise _error(field.name, gettext("Use até %(limit)s caracteres.") % {"limit": f"{limit:,}".replace(",", ".")})
    return value


def _icd10_list(field: SectionField, value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list | tuple) or len(value) > ICD10_LIMIT:
        raise _error(field.name, gettext("Informe até 20 diagnósticos."))
    result = []
    for line, item in enumerate(value, start=1):
        if not isinstance(item, dict) or set(item) - {"code", "description", "primary"}:
            raise _error(field.name, gettext("Cada diagnóstico tem código, descrição e se é o principal."))
        code = str(item.get("code") or "").strip().upper()
        description = str(item.get("description") or "").strip()
        if not ICD10_CODE.fullmatch(code):
            raise _error(
                field.name,
                gettext(
                    "Confira o código da linha %(line)s: letra, dois números e, se houver, ponto e detalhe "
                    "(ex.: J45.0)."
                )
                % {"line": line},
            )
        if len(description) > 300:
            raise _error(field.name, gettext("Use até 300 caracteres na descrição da linha %(line)s.") % {"line": line})
        result.append({"code": code, "description": description, "primary": item.get("primary") is True})
    if sum(1 for item in result if item["primary"]) > 1:
        raise _error(field.name, gettext("Só um diagnóstico pode ser o principal."))
    return result


def _value(field: SectionField, value: Any) -> Any:
    if field.kind == "text":
        return _text(field, value, TEXT_LIMIT)
    if field.kind == "long_text":
        return _text(field, value, LONG_TEXT_LIMIT)
    if field.kind == "integer":
        return _integer(field, value)
    if field.kind == "decimal":
        return _decimal(field, value)
    if field.kind == "boolean":
        if value in (True, False, "true", "false", "1", "0", "on"):
            return value in (True, "true", "1", "on")
        raise _error(field.name, gettext("Informe sim ou não."))
    if field.kind == "choice":
        if value not in {code for code, _label in field.choices}:
            raise _error(field.name, gettext("Escolha uma das opções."))
        return value
    if field.kind == "date":
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise _error(field.name, gettext("Informe uma data válida.")) from None
    return _icd10_list(field, value)


def _empty(value: Any) -> bool:
    return (
        value is None
        or (isinstance(value, str) and not value.strip())
        or (isinstance(value, list | tuple) and not value)
    )


def field_errors(section_type: SectionType, data: dict[str, Any]) -> dict[str, str]:
    """The first mistake of each field typed, every field at once: the editor shows them all on their fields (#157).

    The same rules as ``validate_section``; an empty field is not checked (its form tells a missing value).
    """
    errors: dict[str, str] = {}
    data = _prepared(section_type, data)
    for field in section_type.fields:
        value = data.get(field.name)
        if _empty(value):
            continue
        try:
            _value(field, value)
        except InvalidInput as error:
            errors[field.name] = next(iter(error.errors.values()))[0]
    return errors


def validate_section(section_type: SectionType, data: Any, text: Any = "") -> tuple[dict[str, Any], str]:
    """The normalized structured data and free text of a section, or ``InvalidInput`` naming the field.

    Unknown keys, wrong types and values out of range are refused; empty optional values are
    dropped. Decimals become text with a dot, so the stored JSON is stable.
    """
    if not isinstance(data, dict):
        raise InvalidInput({"data": [gettext("Os dados da seção são um objeto.")]})
    data = _prepared(section_type, data)
    known = {field.name: field for field in section_type.fields}
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise InvalidInput({f"data.{name}": [gettext("Campo desconhecido nesta seção.")] for name in unknown})
    clean: dict[str, Any] = {}
    for name, field in known.items():
        value = data.get(name)
        if _empty(value):
            if field.required:
                raise _error(name, gettext("Preencha este campo."))
            continue
        clean[name] = _value(field, value)
    if not isinstance(text, str) or len(text) > FREE_TEXT_LIMIT:
        raise InvalidInput({"text": [gettext("Texto longo demais.")]})
    if text and not section_type.has_text:
        raise InvalidInput({"text": [gettext("Esta seção não aceita texto livre.")]})
    if section_type.code == ANTHROPOMETRY:
        bmi = body_mass_index(clean)
        if bmi:
            clean[BMI] = bmi  # Computed here, from what was stored: the seal covers it with the measures (#200).
    return clean, text


ANTHROPOMETRY = "med_records.anthropometry"
BMI = "bmi"
METRES_BELOW = Decimal(10)


def _prepared(section_type: SectionType, data: dict[str, Any]) -> dict[str, Any]:
    """What the anthropometry takes before its rules (#200): never a BMI, and a height in metres becomes centimetres.

    The BMI is the service's: one sent with the measures is dropped, not refused (a saved template
    brings the one computed before). A height under 10 is in metres ("1,75"), so 3,5 m is 350 cm and
    the range of the field refuses it.
    """
    if section_type.code != ANTHROPOMETRY:
        return data
    data = {name: value for name, value in data.items() if name != BMI}
    height = data.get("height")
    if isinstance(height, str | int | float | Decimal) and not isinstance(height, bool) and not _empty(height):
        try:
            number = Decimal(str(height).strip().replace(",", "."))
        except InvalidOperation:
            return data  # The field's own rule tells the mistake.
        if number.is_finite() and 0 < number < METRES_BELOW:
            data["height"] = format((number * 100).normalize(), "f")
    return data


def body_mass_index(data: dict[str, Any]) -> str:
    """Weight (kg) / height (m)², one decimal, from stored values (Decimal, never float): "31.3" or ""."""
    try:
        weight = Decimal(str(data["weight"]))
        height = Decimal(str(data["height"])) / 100
    except (KeyError, InvalidOperation):
        return ""
    if not (weight.is_finite() and height.is_finite()) or weight <= 0 or height <= 0:
        return ""
    return format((weight / (height * height)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP), "f")


# The adult classification of the BMI (WHO), shown as a help next to the value, never stored.
BMI_CLASSES = (
    (Decimal("18.5"), _("baixo peso")),
    (Decimal("25"), _("peso adequado")),
    (Decimal("30"), _("sobrepeso")),
    (Decimal("35"), _("obesidade grau I")),
    (Decimal("40"), _("obesidade grau II")),
)


def bmi_class(bmi: str) -> str:
    """The adult range of a BMI ("obesidade grau I"), or "" for no BMI."""
    try:
        value = Decimal(bmi)
    except (InvalidOperation, TypeError):
        return ""
    for limit, label in BMI_CLASSES:
        if value < limit:
            return str(label)
    return gettext("obesidade grau III")


def shown_decimal(value: Any) -> str:
    """A stored decimal as the page writes it: a comma for decimals ("96,5")."""
    return str(value).replace(".", ",")


def derived_rows(section_type: str, data: dict[str, Any]) -> list[dict[str, str]]:
    """What the page reads next to a section's fields and nobody types: the BMI and its adult range.

    The anthropometry shows the BMI the service stored with it (#200); the vital signs, the one
    computed from their weight and height, never stored.
    """
    if section_type == ANTHROPOMETRY:
        bmi = str(data.get(BMI) or "")
    elif section_type == "med_records.vitals":
        bmi = body_mass_index(data)
    else:
        return []
    if not bmi:
        return []
    note = gettext("Faixa de adulto: %(range)s.") % {"range": bmi_class(bmi)}
    return [{"label": gettext("IMC (calculado)"), "value": f"{shown_decimal(bmi)} kg/m²", "note": note}]


BASIC_TYPES = (
    SectionType(
        "med_records.anamnesis",
        _("Anamnese"),
        (
            SectionField("chief_complaint", _("Queixa principal"), "text"),
            SectionField("history", _("História da doença atual"), "long_text"),
            SectionField("past_history", _("Antecedentes pessoais"), "long_text"),
            SectionField("family_history", _("Antecedentes familiares"), "long_text"),
            SectionField("habits", _("Hábitos de vida"), "long_text"),
        ),
    ),
    SectionType(
        "med_records.vitals",
        _("Sinais vitais"),
        (
            SectionField("systolic", _("Pressão sistólica"), "integer", unit="mmHg", min=30, max=300),
            SectionField("diastolic", _("Pressão diastólica"), "integer", unit="mmHg", min=20, max=200),
            SectionField("heart_rate", _("Frequência cardíaca"), "integer", unit="bpm", min=20, max=300),
            SectionField("respiratory_rate", _("Frequência respiratória"), "integer", unit="irpm", min=4, max=80),
            SectionField("temperature", _("Temperatura"), "decimal", unit="°C", min=30, max=45),
            SectionField("spo2", _("Saturação de oxigênio"), "integer", unit="%", min=50, max=100),
            SectionField("weight", _("Peso"), "decimal", unit="kg", min=0.3, max=500),
            SectionField("height", _("Altura"), "integer", unit="cm", min=20, max=260),
            SectionField("glucose", _("Glicemia capilar"), "integer", unit="mg/dL", min=10, max=1000),
        ),
    ),
    SectionType("med_records.physical_exam", _("Exame físico")),
    SectionType(
        "med_records.assessment",
        _("Hipóteses diagnósticas"),
        (SectionField("diagnoses", _("Diagnósticos (CID-10)"), "icd10_list"),),
    ),
    SectionType("med_records.plan", _("Conduta")),
    SectionType(
        "med_records.evolution",
        _("Evolução (SOAP)"),
        (
            SectionField("subjective", _("Subjetivo"), "long_text"),
            SectionField("objective", _("Objetivo"), "long_text"),
            SectionField("assessment", _("Avaliação"), "long_text"),
            SectionField("plan", _("Plano"), "long_text"),
        ),
        has_text=False,
    ),
    # #348: the code stays; the label says what the section holds.
    SectionType("med_records.free_text", _("Observações adicionais")),
    # #200: the measures of a nutrition or medical assessment; the BMI is computed on saving, never typed.
    SectionType(
        ANTHROPOMETRY,
        _("Antropometria"),
        (
            SectionField("weight", _("Peso"), "decimal", unit="kg", min=0.3, max=500),
            SectionField("height", _("Altura"), "decimal", unit="cm", min=20, max=260),
            SectionField("abdominal", _("Circunferência abdominal"), "decimal", unit="cm", min=10, max=300),
            SectionField("waist", _("Circunferência da cintura"), "decimal", unit="cm", min=10, max=300),
            SectionField("hip", _("Circunferência do quadril"), "decimal", unit="cm", min=10, max=300),
        ),
    ),
)
