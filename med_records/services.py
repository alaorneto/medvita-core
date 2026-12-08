"""Internal rules of the records app: cleaning of the clinical lists and the kind of an encounter (never imported by other apps)."""

from __future__ import annotations

import functools
import re
import unicodedata
from datetime import date
from typing import Any

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVectorField
from django.db import connections
from django.db.models import BooleanField, F, FloatField, Func, Q, TextField, Value
from django.utils.translation import gettext

from skeleton.service_api import InvalidInput

from .models import Allergy, Medication

ALLERGY_FIELDS = ("substance", "category", "reaction", "severity", "status", "noted_on")
MEDICATION_FIELDS = ("name", "dose", "route", "frequency", "started_on", "ended_on", "status", "note")


def _text(errors: dict, values: dict, name: str, limit: int, *, required: bool = False) -> None:
    if name not in values:
        return
    value = values[name]
    if not isinstance(value, str) or len(value.strip()) > limit:
        errors[name] = [gettext("Use um texto de até %(limit)s caracteres.") % {"limit": limit}]
        return
    values[name] = value.strip()
    if required and not values[name]:
        errors[name] = [gettext("Campo obrigatório.")]


def _choice(errors: dict, values: dict, name: str, choices: Any) -> None:
    if name in values and values[name] not in choices.values:
        errors[name] = [gettext("Escolha uma das opções.")]


def _date(errors: dict, values: dict, name: str) -> None:
    if name in values and values[name] is not None and not isinstance(values[name], date):
        errors[name] = [gettext("Informe uma data.")]


def clean_allergy(values: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    values = dict(values)
    errors: dict[str, list[str]] = {}
    _text(errors, values, "substance", 200, required=True)
    _text(errors, values, "reaction", 300)
    _choice(errors, values, "category", Allergy.Category)
    _choice(errors, values, "severity", Allergy.Severity)
    _choice(errors, values, "status", Allergy.Status)
    _date(errors, values, "noted_on")
    if not partial and "substance" not in values:
        errors["substance"] = [gettext("Campo obrigatório.")]
    if errors:
        raise InvalidInput(errors)
    return values


def clean_medication(values: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    values = dict(values)
    errors: dict[str, list[str]] = {}
    _text(errors, values, "name", 200, required=True)
    _text(errors, values, "dose", 80)
    _text(errors, values, "route", 40)
    _text(errors, values, "frequency", 120)
    _text(errors, values, "note", 300)
    _choice(errors, values, "status", Medication.Status)
    _date(errors, values, "started_on")
    _date(errors, values, "ended_on")
    if not partial and "name" not in values:
        errors["name"] = [gettext("Campo obrigatório.")]
    if errors:
        raise InvalidInput(errors)
    return values


def fold(value: str) -> str:
    """Lower case without accents, for searching the ICD-10 descriptions."""
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).lower().split())


# ---------------------------------------------------------------------------------------------- ICD-10 search
#
# Migration 0031 installs, through the core's ``InstallSearchIndex``, a GIN index over the full-text
# vector of code and description and, over the description without accents, a trigram index
# (``gin_trgm_ops``) when ``pg_trgm`` exists or a prefix index otherwise. The expressions below are
# written exactly as the index has them, so PostgreSQL uses the indexes.

ICD10_CODE = re.compile(r"[A-Za-z][0-9][0-9A-Za-z.]{0,4}")
ICD10_MAX_WORDS = 5


class _Icd10Vector(Func):
    """``to_tsvector('portuguese', skeleton.immutable_unaccent(coalesce(code, '') || ' ' || coalesce(description, '')))``."""

    template = "to_tsvector('portuguese'::regconfig, skeleton.immutable_unaccent(coalesce(%(expressions)s, '')))"
    arg_joiner = ", '') || ' ' || coalesce("
    output_field = SearchVectorField()

    def __init__(self) -> None:
        super().__init__(F("code"), F("description"))


class _Unaccent(Func):
    """The core's lower-case, accent-free function: the expression of the description's trigram index."""

    function = "skeleton.immutable_unaccent"
    output_field = TextField()


class _Matches(Func):
    """``vector @@ query``."""

    template = "(%(expressions)s)"
    arg_joiner = " @@ "
    output_field = BooleanField()


class _WordSimilar(Func):
    """``word <% text`` of ``pg_trgm``: the word is similar to some part of the text (typos)."""

    template = "(%(expressions)s)"
    arg_joiner = " <%% "
    output_field = BooleanField()


class _WordSimilarity(Func):
    function = "word_similarity"
    output_field = FloatField()


@functools.lru_cache(maxsize=8)
def _icd10_trigram(alias: str, database: str) -> bool:
    """Whether the description's search index is the trigram one (``pg_trgm`` was there at migration)."""
    from .models import Icd10Code

    connection = connections[alias]
    table = Icd10Code._meta.db_table
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, table)
    return constraints.get(f"{table}_sk_label", {}).get("type") == "gin"


def icd10_trigram(alias: str = "default") -> bool:
    return _icd10_trigram(alias, str(connections[alias].settings_dict.get("NAME") or ""))


def search_words(text: str) -> list[str]:
    """The words of a search, without accents, punctuation or one-letter words (unless only those)."""
    words = re.findall(r"[a-z0-9]+", fold(text))
    return ([word for word in words if len(word) > 1] or words)[:ICD10_MAX_WORDS]


def search_icd10_codes(text: str, limit: int) -> list[Any]:
    """ICD-10 rows by code prefix (``J45``) or by words and parts of words of the description.

    Every word must match, in any of these ways: the full-text vector with the word as a prefix
    (Portuguese stemming, so ``diabetico`` finds ``diabetes``), the code as a prefix, or anywhere
    inside the description without accents (``spirose`` finds ``leptospirose``); with ``pg_trgm``,
    also a similar word (``leptopsirose``). The best full-text matches come first, shorter
    descriptions before longer ones.

    With ``pg_trgm`` one query, served by the indexes, does it all. Without it a part in the middle
    of a word has no index, so it is searched only when the indexed search finds nothing.
    """
    from .models import Icd10Code

    text = text.strip()
    if ICD10_CODE.fullmatch(text):
        return list(Icd10Code.objects.filter(code__startswith=text.upper()).order_by("code")[:limit])
    words = search_words(text)
    if not words:
        return []
    trigram = icd10_trigram(Icd10Code.objects.db)
    found = _icd10_rows(words, limit, infix=trigram, similar=trigram)
    if found or trigram:
        return found
    return _icd10_rows(words, limit, infix=True, similar=False)


def _prefix_query(words: list[str]) -> SearchQuery:
    # Words are [a-z0-9]+, so the raw tsquery holds no operator typed by the person.
    return SearchQuery(" & ".join(f"{word}:*" for word in words), search_type="raw", config="portuguese")


def _icd10_rows(words: list[str], limit: int, *, infix: bool, similar: bool) -> list[Any]:
    return list(icd10_queryset(words, infix=infix, similar=similar)[:limit])


def icd10_queryset(words: list[str], *, infix: bool, similar: bool) -> Any:
    """The ranked ICD-10 rows every word matches (``search_icd10_codes``)."""
    from .models import Icd10Code

    vector = _Icd10Vector()
    rows = Icd10Code.objects.alias(_label=_Unaccent(F("description")))
    for word in words:
        condition = Q(_Matches(vector, _prefix_query([word]))) | Q(code__startswith=word.upper())
        if infix:
            condition |= Q(_label__contains=word)
        if similar:
            condition |= Q(_WordSimilar(Value(word), F("_label")))
        rows = rows.filter(condition)
    rows = rows.annotate(_rank=SearchRank(vector, _prefix_query(words), normalization=Value(1)))
    order = ["-_rank"]
    if similar:
        rows = rows.annotate(_similarity=_WordSimilarity(Value(" ".join(words)), F("_label")))
        order.append("-_similarity")
    return rows.order_by(*order, "code")


# The kind of the encounter "Atender" starts (#199), by a word of the appointment kind's code or name
# (accents and case left out): the first word found wins, and a kind no word names is a consultation.
APPOINTMENT_KIND_WORDS = (
    ("retorno", "return"),
    ("return", "return"),
    ("avaliacao", "assessment"),
    ("assessment", "assessment"),
    ("procedimento", "procedure"),
    ("procedure", "procedure"),
)


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return "".join(letter if letter.isalnum() else " " for letter in plain).split()


def encounter_kind_for(code: str, name: str) -> str:
    """The kind of the encounter of an appointment of the kind ``code``/``name``: "consultation" by default.

    "Retorno" is a return, "Avaliação nutricional" an assessment, "Procedimento estético" a
    procedure; "Consulta", "Teleconsulta" or a kind no word names stay a consultation.
    """
    words = _words(f"{code} {name}")
    for word, kind in APPOINTMENT_KIND_WORDS:
        if word in words:
            return kind
    return "consultation"
