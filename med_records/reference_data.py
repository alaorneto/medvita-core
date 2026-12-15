"""The reference tables that come with the installation (#353, #377): ICD-10, TUSS and LOINC lab terms, marker catalog.

The files live in ``refdata/`` (origin, version and license in its README). ``load_after_migrate`` runs after
every ``migrate`` of the app and loads what is still missing, through the same reading and validation as the
commands (``load_icd10``, ``load_tuss``, ``load_loinc``, ``load_lab_catalog``): a table already loaded is left as it is, so a
second migration changes nothing. An operator who keeps tables of their own turns it off with the environment
variable ``MED_RECORDS_REFERENCE_DATA=off`` and runs the commands by hand.

The writes are the commands' own: only a management command may open the system context without organization
the core accepts for a global table.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
from pathlib import Path
from typing import Any

REFDATA = Path(__file__).resolve().parent / "refdata"
ICD10_FILE = REFDATA / "cid10_datasus.csv"
ICD10_VERSION = "2008"
TUSS_FILE = REFDATA / "tuss_22_laboratorio.csv"
TUSS_VERSION = "202611"
LOINC_FILE = REFDATA / "loinc_laboratorio.csv"
LOINC_VERSION = "2.83"
CATALOG_FILE = REFDATA / "lab_catalog_v1.csv"
CATALOG_VERSION = "v1"
SWITCH = "MED_RECORDS_REFERENCE_DATA"

ICD10_CODE = re.compile(r"^[A-Z][0-9]{2}(\.[0-9])?$")
TUSS_CODE = re.compile(r"^403[0-9]{5}$")
TUSS_RELEASE = re.compile(r"^[0-9]{6}$")
LOINC_CODE = re.compile(r"^[0-9]{1,7}-[0-9]$")
LOINC_RELEASE = re.compile(r"^[0-9]+\.[0-9]+$")
# The columns of ``loinc_laboratorio.csv`` (``tools/refdata_loinc.py``), each with the model field and its size.
LOINC_COLUMNS = (
    ("code", "code", 10),
    ("long_common_name", "long_common_name", 300),
    ("short_name", "short_name", 120),
    ("class", "loinc_class", 40),
    ("component_pt", "component_pt", 300),
    ("property_pt", "property_pt", 60),
    ("time_aspct_pt", "time_aspct_pt", 60),
    ("system_pt", "system_pt", 160),
    ("scale_typ_pt", "scale_typ_pt", 30),
    ("method_typ_pt", "method_typ_pt", 200),
)
LOINC_REQUIRED_PARTS = ("component_pt", "property_pt", "time_aspct_pt", "system_pt", "scale_typ_pt")
LOINC_MAX_ROWS = 80_000
LOINC_MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 50_000

logger = logging.getLogger(__name__)


class ReferenceDataError(ValueError):
    """A reference file that cannot be loaded; the message names the first bad line, never its content."""


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return path.read_text(encoding="cp1252")


def _rows(path: Path, header: set[str]) -> list[tuple[int, list[str]]]:
    lines = []
    for number, line in enumerate(csv.reader(_text(path).splitlines(), delimiter=";"), start=1):
        if not line or not "".join(line).strip():
            continue
        if number == 1 and line[0].strip().lower() in header:
            continue
        lines.append((number, line))
    return lines


def read_icd10(path: Path) -> list[tuple[str, str]]:
    """The ``(code, description)`` rows of a ``code;description`` file, or ``ReferenceDataError``."""
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for number, line in _rows(path, {"code", "codigo", "código"}):
        if len(line) != 2:
            raise ReferenceDataError(f"Line {number}: use exactly two columns, code;description.")
        code, description = line[0].strip().upper(), " ".join(line[1].split())
        if not ICD10_CODE.fullmatch(code):
            raise ReferenceDataError(f"Line {number}: invalid ICD-10 code.")
        if not description or len(description) > 300:
            raise ReferenceDataError(f"Line {number}: the description needs 1 to 300 characters.")
        if code in seen:
            raise ReferenceDataError(f"Line {number}: repeated code.")
        seen.add(code)
        rows.append((code, description))
        if len(rows) > MAX_ROWS:
            raise ReferenceDataError(f"More than {MAX_ROWS} codes.")
    return rows


def read_tuss(path: Path) -> list[tuple[str, str]]:
    """The ``(code, term)`` rows of a ``code;term`` file of TUSS laboratory exams, or ``ReferenceDataError``."""
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for number, line in _rows(path, {"code", "codigo", "código"}):
        if len(line) != 2:
            raise ReferenceDataError(f"Line {number}: use exactly two columns, code;term.")
        code, term = line[0].strip(), " ".join(line[1].split())
        if not TUSS_CODE.fullmatch(code):
            raise ReferenceDataError(f"Line {number}: a TUSS laboratory code has 8 digits and starts with 403.")
        if not term or len(term) > 300:
            raise ReferenceDataError(f"Line {number}: the term needs 1 to 300 characters.")
        if code in seen:
            raise ReferenceDataError(f"Line {number}: repeated code.")
        seen.add(code)
        rows.append((code, term))
        if len(rows) > MAX_ROWS:
            raise ReferenceDataError(f"More than {MAX_ROWS} exams.")
    return rows


def read_loinc(path: Path) -> list[dict[str, str]]:
    """The terms of a ``loinc_laboratorio.csv`` file, by model field, or ``ReferenceDataError``.

    The fields are LOINC's and stay exactly as written (no trimming): the file is read whole by the CSV
    reader, because a quoted field may hold a line break. The header is closed; the five required parts of
    the Portuguese name come all together or not at all.
    """
    if path.stat().st_size > LOINC_MAX_BYTES:
        raise ReferenceDataError(f"The file is larger than {LOINC_MAX_BYTES // (1024 * 1024)} MB.")
    reader = csv.reader(io.StringIO(_text(path), newline=""), delimiter=";")
    header = next(reader, None)
    if header != [column for column, _, _ in LOINC_COLUMNS]:
        raise ReferenceDataError("Line 1: the header is not the one of tools/refdata_loinc.py.")
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in reader:
        number = reader.line_num
        if not line:
            continue
        if len(line) != len(LOINC_COLUMNS):
            raise ReferenceDataError(f"Line {number}: use exactly {len(LOINC_COLUMNS)} columns.")
        row = {field: value for (_, field, _), value in zip(LOINC_COLUMNS, line, strict=True)}
        if not LOINC_CODE.fullmatch(row["code"]):
            raise ReferenceDataError(f"Line {number}: invalid LOINC code.")
        if not row["long_common_name"].strip() or not row["loinc_class"].strip():
            raise ReferenceDataError(f"Line {number}: the long common name and the class are required.")
        for column, field, size in LOINC_COLUMNS:
            if len(row[field]) > size:
                raise ReferenceDataError(f"Line {number}: {column} has more than {size} characters.")
        present = [bool(row[field].strip()) for field in LOINC_REQUIRED_PARTS]
        if any(present) and not all(present):
            raise ReferenceDataError(f"Line {number}: the Portuguese parts come all five or none.")
        if not any(present) and row["method_typ_pt"].strip():
            raise ReferenceDataError(f"Line {number}: a method without the other Portuguese parts.")
        if row["code"] in seen:
            raise ReferenceDataError(f"Line {number}: repeated code.")
        seen.add(row["code"])
        rows.append(row)
        if len(rows) > LOINC_MAX_ROWS:
            raise ReferenceDataError(f"More than {LOINC_MAX_ROWS} terms.")
    return rows


def missing() -> list[str]:
    """What the installation still lacks, by name: ``icd10``, ``tuss``, ``loinc`` and ``catalog``."""
    from .models import Icd10Code, LabExam, LabMarker, LoincTerm

    names = []
    if not Icd10Code.objects.exists() and ICD10_FILE.is_file():
        names.append("icd10")
    if not LabExam.objects.exists() and TUSS_FILE.is_file():
        names.append("tuss")
    if not LoincTerm.objects.exists() and LOINC_FILE.is_file():
        names.append("loinc")
    if not LabMarker.all_objects.filter(catalog_version=CATALOG_VERSION).exists() and CATALOG_FILE.is_file():
        names.append("catalog")
    return names


def load_missing() -> list[str]:
    """Load what the installation still lacks; the names of what was loaded."""
    from django.core.management import call_command

    commands = {
        "icd10": ("load_icd10", str(ICD10_FILE), "--confirm"),
        "tuss": ("load_tuss", str(TUSS_FILE), "--version", TUSS_VERSION, "--confirm"),
        "loinc": ("load_loinc", str(LOINC_FILE), "--version", LOINC_VERSION, "--confirm"),
        "catalog": ("load_lab_catalog", str(CATALOG_FILE), "--version", CATALOG_VERSION, "--confirm"),
    }
    loaded = missing()
    for name in loaded:
        # The commands open the system context the core accepts for a global table (only they may).
        call_command(*commands[name], stdout=io.StringIO())
    return loaded


def load_after_migrate(sender: Any = None, using: str = "default", verbosity: int = 1, **kwargs: Any) -> None:
    """``post_migrate`` of the app: load the reference tables still missing (#353), unless turned off."""
    if os.environ.get(SWITCH, "").strip().lower() in {"off", "0", "false", "no"}:
        return
    if using != "default":
        return
    loaded = load_missing()
    if loaded and verbosity:
        logger.info("med_records.reference_data_loaded", extra={"tables": ",".join(loaded)})
