"""The reference tables that come with the installation (#353): ICD-10, TUSS laboratory exams, marker catalog.

The files live in ``refdata/`` (origin, version and license in its README). ``load_after_migrate`` runs after
every ``migrate`` of the app and loads what is still missing, through the same reading and validation as the
commands (``load_icd10``, ``load_tuss``, ``load_lab_catalog``): a table already loaded is left as it is, so a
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
TUSS_FILE = REFDATA / "tuss_22_laboratorio.csv"
TUSS_VERSION = "202611"
CATALOG_FILE = REFDATA / "lab_catalog_v1.csv"
CATALOG_VERSION = "v1"
SWITCH = "MED_RECORDS_REFERENCE_DATA"

ICD10_CODE = re.compile(r"^[A-Z][0-9]{2}(\.[0-9])?$")
TUSS_CODE = re.compile(r"^403[0-9]{5}$")
TUSS_RELEASE = re.compile(r"^[0-9]{6}$")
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


def missing() -> list[str]:
    """What the installation still lacks, by name: ``icd10``, ``tuss`` and ``catalog``."""
    from .models import Icd10Code, LabExam, LabMarker

    names = []
    if not Icd10Code.objects.exists() and ICD10_FILE.is_file():
        names.append("icd10")
    if not LabExam.objects.exists() and TUSS_FILE.is_file():
        names.append("tuss")
    if not LabMarker.all_objects.filter(catalog_version=CATALOG_VERSION).exists() and CATALOG_FILE.is_file():
        names.append("catalog")
    return names


def load_missing() -> list[str]:
    """Load what the installation still lacks; the names of what was loaded."""
    from django.core.management import call_command

    commands = {
        "icd10": ("load_icd10", str(ICD10_FILE), "--confirm"),
        "tuss": ("load_tuss", str(TUSS_FILE), "--version", TUSS_VERSION, "--confirm"),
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
