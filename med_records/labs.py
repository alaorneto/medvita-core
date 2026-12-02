"""Pure rules of the lab catalog (#186): decimals, the catalog file and the choice of a reference range.

The lab results (#188) use them too: the age in months on the collection day and the mark of a
value against the photographed range.

Nothing here touches the database, so the rules are tested without it. The service and the
``load_lab_catalog`` command call these functions; other apps never import this module.

The catalog file is a ``;`` separated CSV with a header and one row per marker, range or panel
(``kind``): see ``refdata/README.md``.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

SEXES = ("female", "male", "any")
PREGNANCIES = ("none", "t1", "t2", "t3", "any")
TRIMESTERS = ("t1", "t2", "t3")
CATEGORIES = (
    "glucose",
    "lipids",
    "liver",
    "kidney",
    "blood_count",
    "iron",
    "vitamins",
    "minerals",
    "thyroid",
    "hormones",
    "inflammation",
    "proteins",
    "other",
)
MARKER_CODE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
LOINC = re.compile(r"^[0-9]{1,7}-[0-9]$")
VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$")
MAX_DECIMALS = 4
MAX_AGE_MONTHS = 1800
LIMIT = Decimal("10") ** 10
COLUMNS = (
    "kind",
    "code",
    "name",
    "unit",
    "decimals",
    "category",
    "loinc",
    "sex",
    "age_min_months",
    "age_max_months",
    "pregnancy",
    "low",
    "high",
    "label",
    "source",
    "markers",
)
MAX_ROWS = 5_000


class CatalogError(ValueError):
    """A line of the catalog file is invalid: ``line`` is its number (0 for the whole file)."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"Line {line}: {message}" if line else message)
        self.line = line


# ------------------------------------------------------------------------------------ decimals


def parse_decimal(value: object) -> Decimal | None:
    """A limit as ``Decimal``: text with a point (or a comma) or a ``Decimal``; ``None`` or ``""`` is open.

    Raises ``ValueError`` for anything else, ``float`` included (never a binary float), for more than
    four decimal places and for magnitudes of 10^10 or more.
    """
    if value is None or value == "":
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("float")
    if isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, Decimal):
        number = value
    elif isinstance(value, str):
        text = value.strip().replace(",", ".")
        if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", text):
            raise ValueError("format")
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise ValueError("format") from None
    else:
        raise ValueError("type")
    if not number.is_finite() or abs(number) >= LIMIT:
        raise ValueError("range")
    exponent = number.normalize().as_tuple().exponent
    if isinstance(exponent, int) and -exponent > MAX_DECIMALS:
        raise ValueError("decimals")
    return number


def decimal_text(value: Decimal | None) -> str:
    """The canonical text of a decimal: point, no exponent, no trailing zeros (``"0.5"``, ``"150"``); open is ``""``."""
    if value is None:
        return ""
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


# ------------------------------------------------------------------------------ range choice


@dataclass(frozen=True, slots=True)
class RangeCandidate:
    """One reference range as the choice sees it; ``key`` identifies it to the caller."""

    key: Any
    sex: str = "any"
    age_min_months: int | None = None
    age_max_months: int | None = None
    pregnancy: str = "any"
    tiebreak: tuple = ()


def applies(candidate: RangeCandidate, *, sex: str, age_months: int | None, pregnancy: str) -> bool:
    """Whether the range is for this person: sex, age in ``[min, max)`` months and pregnancy.

    A range for ``any`` sex fits everyone; a range for one sex fits only a person recorded with it
    (``intersex`` and ``unknown`` fit only ``any``). A range for ``any`` pregnancy situation fits
    everyone; ``none`` fits only who is not pregnant; a trimester fits only that trimester. An
    unknown age (``None``: a patient without birth date) fits only a range without age limits.
    """
    if candidate.sex != "any" and candidate.sex != sex:
        return False
    if age_months is None:
        if candidate.age_min_months is not None or candidate.age_max_months is not None:
            return False
    elif (candidate.age_min_months is not None and age_months < candidate.age_min_months) or (
        candidate.age_max_months is not None and age_months >= candidate.age_max_months
    ):
        return False
    return candidate.pregnancy in ("any", pregnancy)


def specificity(candidate: RangeCandidate) -> tuple:
    """Pregnancy first, then age, then sex: the higher tuple is the more specific range.

    Pregnancy: a trimester beats ``none``, which beats ``any``. Age: the narrower span beats the
    wider (an open bound counts as unbounded). Sex: one sex beats ``any``.
    """
    pregnancy = 2 if candidate.pregnancy in TRIMESTERS else 1 if candidate.pregnancy == "none" else 0
    low = candidate.age_min_months or 0
    high = candidate.age_max_months if candidate.age_max_months is not None else 10 * MAX_AGE_MONTHS
    return (pregnancy, -(high - low), 0 if candidate.sex == "any" else 1)


def choose_range(
    candidates: Iterable[RangeCandidate], *, sex: str, age_months: int | None, pregnancy: str
) -> RangeCandidate | None:
    """The most specific range that applies, or ``None``; ties go to the lowest ``tiebreak``."""
    fitting = [item for item in candidates if applies(item, sex=sex, age_months=age_months, pregnancy=pregnancy)]
    if not fitting:
        return None
    best = max(specificity(item) for item in fitting)
    return min((item for item in fitting if specificity(item) == best), key=lambda item: item.tiebreak)


# ------------------------------------------------------------------------------ lab results (#188)

FLAGS = ("low", "normal", "high", "unknown")


def age_in_months(born: date, on: date) -> int:
    """Whole months from ``born`` to ``on``: a month is complete on the same day of the month or after.

    Raises ``ValueError`` when ``on`` comes before ``born``; the result is capped at ``MAX_AGE_MONTHS``.
    """
    if on < born:
        raise ValueError("before birth")
    months = (on.year - born.year) * 12 + on.month - born.month - (1 if on.day < born.day else 0)
    return min(months, MAX_AGE_MONTHS)


def result_flag(value: Decimal | None, low: Decimal | None, high: Decimal | None) -> str:
    """``low``, ``normal`` or ``high`` of a value against a range with inclusive limits; else ``unknown``.

    Without a numeric value (a qualitative result) or without a range (both limits open) there is
    nothing to compare: ``unknown``. An open limit never marks the value.
    """
    if value is None or (low is None and high is None):
        return "unknown"
    if low is not None and value < low:
        return "low"
    if high is not None and value > high:
        return "high"
    return "normal"


def trend(values: Sequence[Decimal | None]) -> str:
    """``up``, ``down`` or ``stable`` from the next to last numeric value to the last one (#189).

    ``values`` go oldest first; a qualitative result (``None``) is skipped. With fewer than two
    numeric values there is no trend: ``""``.
    """
    numbers = [value for value in values if value is not None]
    if len(numbers) < 2:
        return ""
    last, before = numbers[-1], numbers[-2]
    if last > before:
        return "up"
    if last < before:
        return "down"
    return "stable"


# ------------------------------------------------------------------------------ catalog file


@dataclass(frozen=True, slots=True)
class MarkerRow:
    line: int
    code: str
    name: str
    unit: str
    decimals: int
    category: str
    loinc: str


@dataclass(frozen=True, slots=True)
class RangeRow:
    line: int
    marker: str
    sex: str
    age_min_months: int | None
    age_max_months: int | None
    pregnancy: str
    low: Decimal | None
    high: Decimal | None
    label: str
    source: str

    @property
    def selector(self) -> tuple:
        return (self.marker, self.sex, self.age_min_months, self.age_max_months, self.pregnancy)


@dataclass(frozen=True, slots=True)
class PanelRow:
    line: int
    code: str
    name: str
    markers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Catalog:
    markers: tuple[MarkerRow, ...] = ()
    ranges: tuple[RangeRow, ...] = ()
    panels: tuple[PanelRow, ...] = ()


def check_version(value: object) -> str:
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise CatalogError(0, "The version has 1 to 20 letters, digits, '.', '_' or '-' (v1, 2026.1).")
    return value


def _text(line: int, value: str, name: str, limit: int, *, required: bool) -> str:
    value = value.strip()
    if required and not value:
        raise CatalogError(line, f"{name} is required.")
    if len(value) > limit:
        raise CatalogError(line, f"{name} has more than {limit} characters.")
    return value


def _age(line: int, value: str, name: str) -> int | None:
    value = value.strip()
    if not value:
        return None
    if not value.isdigit() or int(value) > MAX_AGE_MONTHS:
        raise CatalogError(line, f"{name} is a whole number of months from 0 to {MAX_AGE_MONTHS}.")
    return int(value)


def _limit(line: int, value: str, name: str) -> Decimal | None:
    try:
        return parse_decimal(value.strip())
    except ValueError:
        raise CatalogError(line, f"{name} is a decimal with a point and up to four places.") from None


def check_range_values(
    *,
    sex: str,
    age_min_months: int | None,
    age_max_months: int | None,
    pregnancy: str,
    low: Decimal | None,
    high: Decimal | None,
) -> str | None:
    """The problem of a range's selector and limits (in English, for the command), or ``None``."""
    if sex not in SEXES:
        return "unknown sex (female, male or any)."
    if pregnancy not in PREGNANCIES:
        return "unknown pregnancy (none, t1, t2, t3 or any)."
    if pregnancy in TRIMESTERS and sex == "male":
        return "a pregnancy range cannot be for the male sex."
    if age_min_months is not None and age_max_months is not None and age_min_months >= age_max_months:
        return "age_min_months must be below age_max_months."
    if low is None and high is None:
        return "a range needs low, high or both."
    if low is not None and high is not None and low > high:
        return "low is above high."
    return None


def _marker(line: int, row: dict[str, str]) -> MarkerRow:
    code = row["code"].strip()
    if not MARKER_CODE.fullmatch(code):
        raise CatalogError(line, "invalid marker code (lower case letters, digits and _, up to 40).")
    decimals = row["decimals"].strip() or "0"
    if not decimals.isdigit() or int(decimals) > MAX_DECIMALS:
        raise CatalogError(line, f"decimals is a whole number from 0 to {MAX_DECIMALS}.")
    category = row["category"].strip() or "other"
    if category not in CATEGORIES:
        raise CatalogError(line, "unknown category.")
    loinc = row["loinc"].strip()
    if loinc and not LOINC.fullmatch(loinc):
        raise CatalogError(line, "invalid LOINC code (leave it empty when unsure).")
    return MarkerRow(
        line,
        code,
        _text(line, row["name"], "name", 120, required=True),
        _text(line, row["unit"], "unit", 20, required=True),
        int(decimals),
        category,
        loinc,
    )


def _range(line: int, row: dict[str, str]) -> RangeRow:
    values = {
        "sex": row["sex"].strip() or "any",
        "age_min_months": _age(line, row["age_min_months"], "age_min_months"),
        "age_max_months": _age(line, row["age_max_months"], "age_max_months"),
        "pregnancy": row["pregnancy"].strip() or "any",
        "low": _limit(line, row["low"], "low"),
        "high": _limit(line, row["high"], "high"),
    }
    problem = check_range_values(**values)
    if problem:
        raise CatalogError(line, problem)
    return RangeRow(
        line,
        row["code"].strip(),
        label=_text(line, row["label"], "label", 120, required=False),
        source=_text(line, row["source"], "source", 200, required=True),
        **values,
    )


def _panel(line: int, row: dict[str, str]) -> PanelRow:
    code = row["code"].strip()
    if not MARKER_CODE.fullmatch(code):
        raise CatalogError(line, "invalid panel code (lower case letters, digits and _, up to 40).")
    markers = tuple(item.strip() for item in row["markers"].split("|") if item.strip())
    if not markers or len(markers) > 60:
        raise CatalogError(line, "a panel lists 1 to 60 marker codes separated by |.")
    if len(set(markers)) != len(markers):
        raise CatalogError(line, "repeated marker in the panel.")
    return PanelRow(line, code, _text(line, row["name"], "name", 120, required=True), markers)


def read_catalog(lines: Sequence[str]) -> Catalog:
    """The validated catalog of a file's lines; ``CatalogError`` names the first bad line.

    The first line is the header with the columns of ``COLUMNS``, in any order. Blank lines and
    lines whose first cell starts with ``#`` are skipped. Every range and panel refers to a marker
    of the same file; markers, panels and range selectors (marker, sex, ages, pregnancy) never repeat.
    """
    reader = csv.reader(lines, delimiter=";")
    header: list[str] | None = None
    markers: dict[str, MarkerRow] = {}
    ranges: list[RangeRow] = []
    panels: dict[str, PanelRow] = {}
    count = 0
    for number, cells in enumerate(reader, start=1):
        if not cells or not "".join(cells).strip() or cells[0].lstrip().startswith("#"):
            continue
        if header is None:
            header = [cell.strip().lower() for cell in cells]
            missing = [name for name in COLUMNS if name not in header]
            if missing:
                raise CatalogError(number, f"the header lacks the columns {', '.join(missing)}.")
            continue
        if len(cells) != len(header):
            raise CatalogError(number, f"use exactly {len(header)} columns separated by ';'.")
        count += 1
        if count > MAX_ROWS:
            raise CatalogError(number, f"more than {MAX_ROWS} rows.")
        row = dict(zip(header, cells, strict=True))
        kind = row["kind"].strip()
        if kind == "marker":
            marker = _marker(number, row)
            if marker.code in markers:
                raise CatalogError(number, "repeated marker.")
            markers[marker.code] = marker
        elif kind == "range":
            ranges.append(_range(number, row))
        elif kind == "panel":
            panel = _panel(number, row)
            if panel.code in panels:
                raise CatalogError(number, "repeated panel.")
            panels[panel.code] = panel
        else:
            raise CatalogError(number, "kind is marker, range or panel.")
    if header is None or not markers:
        raise CatalogError(0, "The file has no marker.")
    seen: dict[tuple, int] = {}
    for item in ranges:
        if item.marker not in markers:
            raise CatalogError(item.line, "range of a marker that is not in the file.")
        if item.selector in seen:
            raise CatalogError(
                item.line, f"repeated range (same marker, sex, ages and pregnancy as line {seen[item.selector]})."
            )
        seen[item.selector] = item.line
    for panel in panels.values():
        unknown = [code for code in panel.markers if code not in markers]
        if unknown:
            raise CatalogError(panel.line, "panel with a marker that is not in the file.")
    return Catalog(tuple(markers.values()), tuple(ranges), tuple(panels.values()))


# ------------------------------------------------------------------------------ lab order text


@dataclass(frozen=True, slots=True)
class OrderLine:
    """One item of a lab order as its text sees it: the marker's name and the panel that brought it."""

    marker_name: str
    panel_code: str = ""
    panel_name: str = ""


def lab_order_text(lines: Sequence[OrderLine], *, indication: str = "") -> str:
    """The canonical text of a lab order (#187): the same lines in the same order give the same text.

    The lines are grouped under the name of their panel, the panels in the order they first appear
    and the markers in their order; the lines without a panel come last, under "Outros exames" when
    some panel came before (alone, they need no heading). A name repeated in a group is listed once.
    The clinical indication, when given, closes the text. ``{{patient_name}}`` stays a placeholder:
    ``draft_document`` replaces it, so this function never sees the patient.
    """
    from django.utils.translation import gettext

    panels: dict[str, tuple[str, list[str]]] = {}
    loose: list[str] = []
    for line in lines:
        name = " ".join(str(line.marker_name).split())
        if not name:
            continue
        if line.panel_code:
            title = " ".join(str(line.panel_name).split()) or line.panel_code
            names = panels.setdefault(line.panel_code, (title, []))[1]
        else:
            names = loose
        if name not in names:
            names.append(name)
    parts = [gettext("Paciente: {{patient_name}}"), "", gettext("Solicito:")]
    for title, names in panels.values():
        parts += ["", title, *(f"- {name}" for name in names)]
    if loose:
        parts += ["", gettext("Outros exames")] if panels else [""]
        parts += [f"- {name}" for name in loose]
    text = "\n".join(line.rstrip() for line in str(indication).strip().splitlines())
    if text:
        parts += ["", gettext("Indicação clínica:"), text]
    return "\n".join(parts) + "\n"


def day_columns(sets: Sequence[tuple[Any, Any]], exams: Mapping[Any, set[Any]]) -> list[list[Any]]:
    """The columns of the exams table (#201): the sets, oldest first, as ``(sysid, day)``; ``exams`` by set.

    A set joins the last column of its day when they have no exam in common, so two reports of the
    same collection read as one column; a repeated exam opens another column of the same day, and no
    value is hidden. Each column is the list of its sets, in order.
    """
    columns: list[list[Any]] = []
    days: list[Any] = []
    held: list[set[Any]] = []
    for sysid, day in sets:
        mine = set(exams.get(sysid, ()))
        if columns and days[-1] == day and not (held[-1] & mine):
            columns[-1].append(sysid)
            held[-1] |= mine
            continue
        columns.append([sysid])
        days.append(day)
        held.append(mine)
    return columns
