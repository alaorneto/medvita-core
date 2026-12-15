"""Build ``med_records/refdata/loinc_laboratorio.csv`` from the official LOINC package (#377). Development only.

The package ``Loinc_<version>.zip`` (loinc.org, login required) holds the LOINC Table (``LoincTable/Loinc.csv``)
and the Brazilian Portuguese linguistic variant (``AccessoryFiles/LinguisticVariants/ptBR*LinguisticVariant.csv``,
by the HL7 Brazil Institute). This script keeps the active laboratory terms (``CLASSTYPE=1``, ``STATUS=ACTIVE``)
whose five required parts exist in Portuguese, plus every code the marker catalog cites, and writes for each:

- from the table: ``LOINC_NUM``, ``LONG_COMMON_NAME``, ``SHORTNAME`` and ``CLASS``;
- from the variant: ``COMPONENT``, ``PROPERTY``, ``TIME_ASPCT``, ``SYSTEM``, ``SCALE_TYP`` and ``METHOD_TYP``,
  the parts of the Portuguese fully-specified name, which the license accepts as an official display name.

Every field is copied as it is (the license forbids changing them; the CSV quotes what needs quoting). Terms with
an ``EXTERNAL_COPYRIGHT_NOTICE`` are left out, so only LOINC's own notice applies. No name is translated here.

    py -3 -I tools/refdata_loinc.py <Loinc_X.YY.zip>

Run it with ``-I`` and outside the folder of the download: the zip is data, never code.
"""

from __future__ import annotations

import csv
import io
import re
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "med_records" / "refdata" / "loinc_laboratorio.csv"
CATALOG = ROOT / "med_records" / "refdata" / "lab_catalog_v1.csv"
TABLE = "LoincTable/Loinc.csv"
VARIANT = re.compile(r"^AccessoryFiles/LinguisticVariants/ptBR\d+LinguisticVariant\.csv$")
PACKAGE = re.compile(r"^Loinc_(?P<version>\d+\.\d+)\.zip$")
CODE = re.compile(r"^[0-9]{1,7}-[0-9]$")
TABLE_FIELDS = ("LOINC_NUM", "LONG_COMMON_NAME", "SHORTNAME", "CLASS")
PARTS = ("COMPONENT", "PROPERTY", "TIME_ASPCT", "SYSTEM", "SCALE_TYP", "METHOD_TYP")
# The fully-specified name needs the first five parts; the method is optional.
REQUIRED_PARTS = PARTS[:5]
HEADER = ("code", "long_common_name", "short_name", "class", *(f"{part.lower()}_pt" for part in PARTS))
MINIMUM_ROWS = 30_000


def _rows(package: zipfile.ZipFile, member: str) -> Iterator[dict[str, str]]:
    with package.open(member) as handle:
        yield from csv.DictReader(io.TextIOWrapper(handle, encoding="utf-8-sig", newline=""))


def catalog_codes(path: Path = CATALOG) -> set[str]:
    """The LOINC codes the marker catalog cites (its ``loinc`` column)."""
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if not line.startswith("#")]
    return {row["loinc"].strip() for row in csv.DictReader(lines, delimiter=";") if (row.get("loinc") or "").strip()}


def loinc_rows(path: Path, cited: set[str]) -> list[tuple[str, ...]]:
    """The rows of ``loinc_laboratorio.csv``, sorted by code; ``SystemExit`` when the package is not the expected one."""
    package = zipfile.ZipFile(path)
    variants = [name for name in package.namelist() if VARIANT.match(name)]
    if TABLE not in package.namelist() or len(variants) != 1:
        raise SystemExit("The package needs LoincTable/Loinc.csv and one Brazilian Portuguese linguistic variant.")
    terms = {
        row["LOINC_NUM"]: row
        for row in _rows(package, TABLE)
        if row["CLASSTYPE"] == "1" and row["STATUS"] == "ACTIVE" and not row["EXTERNAL_COPYRIGHT_NOTICE"].strip()
    }
    missing = sorted(code for code in cited if code not in terms)
    if missing:
        raise SystemExit(f"The catalog cites codes that are not active laboratory terms: {', '.join(missing)}.")
    portuguese = {row["LOINC_NUM"]: row for row in _rows(package, variants[0]) if row["LOINC_NUM"] in terms}
    rows = []
    for code, term in terms.items():
        variant = portuguese.get(code)
        complete = variant is not None and all(variant[part].strip() for part in REQUIRED_PARTS)
        if not complete and code not in cited:
            continue
        if not CODE.fullmatch(code):
            raise SystemExit("A code out of the LOINC format.")
        parts = tuple(variant[part] for part in PARTS) if complete else ("",) * len(PARTS)
        rows.append((*(term[field] for field in TABLE_FIELDS), *parts))
    return sorted(rows, key=lambda row: tuple(int(piece) for piece in row[0].split("-")))


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    path = Path(argv[1])
    found = PACKAGE.match(path.name)
    if found is None:
        print("Give the official package as downloaded: Loinc_<version>.zip.")
        return 2
    rows = loinc_rows(path, catalog_codes())
    if len(rows) < MINIMUM_ROWS:
        print(f"Only {len(rows)} terms: is it the right package?")
        return 1
    with TARGET.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)
    print(f"{len(rows)} terms of LOINC {found['version']} written to {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
