"""Build ``med_records/refdata/cid10_datasus.csv`` from the DATASUS package (#353). Development only.

DATASUS publishes the Portuguese ICD-10 (CID-10, version 2008) as ``CID10CSV.zip``, with
``CID-10-CATEGORIAS.CSV`` (three characters, ``A00``) and ``CID-10-SUBCATEGORIAS.CSV`` (four, ``A000``), separated
by ``;`` in ISO-8859-1. This script keeps the code and the full description of both, puts the dot of the
subcategories (``A00.0``) and writes ``code;description`` sorted by code, the format of ``load_icd10``.

    py -3 -I tools/refdata_icd10.py <CID10CSV.zip>

Run it with ``-I`` and outside the folder of the download: the zip is data, never code.
"""

from __future__ import annotations

import csv
import io
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "med_records" / "refdata" / "cid10_datasus.csv"
CATEGORY = re.compile(r"[A-Z]\d{2}")
SUBCATEGORY = re.compile(r"[A-Z]\d{3}")


def _table(package: zipfile.ZipFile, suffix: str) -> list[dict[str, str]]:
    member = next(name for name in package.namelist() if name.upper().endswith(suffix))
    text = package.read(member).decode("latin-1")
    return list(csv.DictReader(io.StringIO(text), delimiter=";"))


def icd10_rows(path: Path) -> list[tuple[str, str]]:
    package = zipfile.ZipFile(path)
    rows: dict[str, str] = {}
    for row in _table(package, "CID-10-CATEGORIAS.CSV"):
        code = (row.get("CAT") or "").strip().upper()
        if CATEGORY.fullmatch(code):
            rows[code] = " ".join((row.get("DESCRICAO") or "").split())
    for row in _table(package, "CID-10-SUBCATEGORIAS.CSV"):
        code = (row.get("SUBCAT") or "").strip().upper()
        if SUBCATEGORY.fullmatch(code):
            rows[f"{code[:3]}.{code[3]}"] = " ".join((row.get("DESCRICAO") or "").split())
    return sorted((code, text[:300]) for code, text in rows.items() if text)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    rows = icd10_rows(Path(argv[1]))
    if len(rows) < 12000:
        print(f"Only {len(rows)} codes: is it the right package?")
        return 1
    with TARGET.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", lineterminator="\n")
        writer.writerow(("code", "description"))
        writer.writerows(rows)
    print(f"{len(rows)} codes written to {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
