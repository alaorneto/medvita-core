"""Pure validators of the scheduling app: no database."""

from __future__ import annotations

import re

STATES = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())


def digits(value: object) -> str:
    return "".join(char for char in str(value or "") if char.isdigit())


def valid_cpf(value: str) -> bool:
    if not re.fullmatch(r"[0-9]{11}", value or "") or len(set(value)) == 1:
        return False
    numbers = [int(char) for char in value]
    for size in (9, 10):
        total = sum(number * (size + 1 - index) for index, number in enumerate(numbers[:size]))
        if (total * 10) % 11 % 10 != numbers[size]:
            return False
    return True


def valid_cnpj(value: str) -> bool:
    if not re.fullmatch(r"[0-9]{14}", value or "") or len(set(value)) == 1:
        return False
    numbers = [int(char) for char in value]
    for size, weights in ((12, (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)), (13, (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2))):
        rest = sum(number * weight for number, weight in zip(numbers[:size], weights, strict=True)) % 11
        if (0 if rest < 2 else 11 - rest) != numbers[size]:
            return False
    return True


def valid_cns(value: str) -> bool:
    """Cartão Nacional de Saúde: 15 digits; definitive numbers start with 1 or 2, provisional with 7, 8 or 9.

    The same rule as the patient's card in Pacientes (#447): a definitive number is rebuilt from
    its first 11 digits; a provisional one has its weighted sum, 15 down to 1, a multiple of 11.
    """
    if not re.fullmatch(r"[0-9]{15}", value or ""):
        return False
    if value[0] in "12":
        base = value[:11]
        total = sum(int(char) * (15 - index) for index, char in enumerate(base))
        check = 11 - total % 11
        if check == 11:
            check = 0
        if check == 10:
            total += 2
            check = 11 - total % 11
            expected = f"{base}001{check}"
        else:
            expected = f"{base}000{check}"
        return expected == value
    if value[0] in "789":
        return sum(int(char) * (15 - index) for index, char in enumerate(value)) % 11 == 0
    return False


def valid_tax_id(value: str) -> bool:
    """CPF (a person) or CNPJ (a company); empty is accepted."""
    return not value or valid_cpf(value) or valid_cnpj(value)


def normalize_phone(value: object) -> str:
    """Digits with an optional leading ``+`` (country code); empty stays empty."""
    text = str(value or "").strip()
    if not text:
        return ""
    return ("+" if text.startswith("+") else "") + digits(text)


def valid_phone(value: str) -> bool:
    """Area code and number (10 or 11 digits), with an optional country code; empty is accepted."""
    return not value or bool(re.fullmatch(r"\+?[0-9]{10,13}", value))


def valid_state(value: str) -> bool:
    return not value or value in STATES


def valid_timezone(value: str) -> bool:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True
