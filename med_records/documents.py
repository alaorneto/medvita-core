"""The five basic kinds of clinical document, the literal placeholder replacement (no template engine) and the
allergy check of the text (#198)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from django.utils.translation import gettext_lazy as _

from .extension import DocumentKind

PLACEHOLDERS = ("patient_name", "date", "professional_name")
_PLACEHOLDER = re.compile(r"\{\{\s*(" + "|".join(PLACEHOLDERS) + r")\s*\}\}")


def render_placeholders(body: str, values: Mapping[str, str]) -> str:
    """Replace the known ``{{name}}`` markers by their text; everything else stays literal.

    Only the names in ``PLACEHOLDERS`` are replaced, by plain substitution: no template engine,
    ``format`` or ``eval``, so ``{{ other }}``, ``{%`` and braces in the values stay as they are.
    """
    return _PLACEHOLDER.sub(lambda match: str(values.get(match.group(1), match.group(0))), body)


def folded(text: str) -> str:
    """The text without accents and case, for comparing names ("Dipirôna" and "DIPIRONA" are "dipirona")."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def cites(text: str, substance: str) -> bool:
    """Whether ``text`` names ``substance`` as a whole word, without accents and case (#198).

    "Dipirona 500 mg" cites "Dipirona"; "Dipironato" does not. A substance of several words matches
    them in order with any spacing between them.
    """
    words = folded(substance).split()
    if not words:
        return False
    pattern = r"(?<!\w)" + r"\s+".join(re.escape(word) for word in words) + r"(?!\w)"
    return re.search(pattern, folded(text)) is not None


def cited_allergies(text: str, allergies: Iterable[Any]) -> list[Any]:
    """The allergies (anything with a ``substance``) whose substance ``text`` cites, in their order."""
    return [item for item in allergies if cites(text, item.substance)]


BASIC_KINDS = (
    DocumentKind(
        "med_records.certificate",
        _("Atestado"),
        _("Atesto, para os devidos fins, que {{patient_name}} esteve sob meus cuidados em {{date}}."),
    ),
    DocumentKind(
        "med_records.attendance_statement",
        _("Declaração de comparecimento"),
        _("Declaro que {{patient_name}} compareceu a atendimento neste consultório em {{date}}."),
    ),
    DocumentKind(
        "med_records.simple_prescription",
        _("Receita simples"),
        _("Paciente: {{patient_name}}\n\nUso:\n\n"),
        notice=_("Receita simples: não serve para medicamentos sujeitos a controle especial."),
    ),
    DocumentKind(
        "med_records.exam_request",
        _("Pedido de exame"),
        _("Paciente: {{patient_name}}\n\nSolicito:\n\n"),
    ),
    DocumentKind(
        "med_records.referral",
        _("Encaminhamento"),
        _("Encaminho {{patient_name}} para avaliação.\n\nMotivo:\n\n"),
    ),
)
