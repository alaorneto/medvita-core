"""Build ``med_records/refdata/tuss_22_laboratorio.csv`` from the ANS package (#353). Development only.

The ANS publishes the TUSS (Terminologia Unificada da Saúde Suplementar) in the TISS standard, component
"Representação de Conceitos em Saúde": a zip with one workbook per table. Table 22 (procedures and events in
health) holds the laboratory exams under the group 4.03 (codes ``403xxxxx``). This script reads that workbook
with the standard library only, keeps the active laboratory terms and writes ``code;term`` sorted by code.

    py -3 -I tools/refdata_tuss.py <Padrao_TISS_Representacao_de_Conceitos_em_Saude_AAAAMM.zip> <AAAAMM>

Run it with ``-I`` and outside the folder of the download: the zip is data, never code.
"""

from __future__ import annotations

import csv
import io
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CODE = re.compile(r"403\d{5}")


def _column(ref: str) -> int:
    number = 0
    for char in ref:
        if char.isalpha():
            number = number * 26 + ord(char.upper()) - 64
    return number - 1


def _xml(data: bytes) -> ET.Element:
    """A part of the workbook, refused if it declares a DTD: no entity of the file is ever expanded."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("A workbook part declares a DTD: refused.")
    return ET.fromstring(data)  # noqa: S314 - no DTD (checked above), and expat limits the expansion anyway.


def workbook_rows(data: bytes):
    """Every row of every sheet of an .xlsx, as lists of strings."""
    book = zipfile.ZipFile(io.BytesIO(data))
    shared: list[str] = []
    if "xl/sharedStrings.xml" in book.namelist():
        for item in _xml(book.read("xl/sharedStrings.xml")).findall(f"{SHEET}si"):
            shared.append("".join(text.text or "" for text in item.iter(f"{SHEET}t")))
    sheets = sorted(n for n in book.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
    for sheet in sheets:
        for row in _xml(book.read(sheet)).iter(f"{SHEET}row"):
            cells: dict[int, str] = {}
            for cell in row.findall(f"{SHEET}c"):
                value = cell.find(f"{SHEET}v")
                kind = cell.get("t")
                if kind == "s" and value is not None:
                    text = shared[int(value.text or 0)]
                elif kind == "inlineStr":
                    text = "".join(part.text or "" for part in cell.iter(f"{SHEET}t"))
                else:
                    text = value.text if value is not None and value.text else ""
                cells[_column(cell.get("r", "A"))] = text
            if cells:
                yield [cells.get(index, "") for index in range(max(cells) + 1)]


def lab_terms(package: Path) -> list[tuple[str, str]]:
    outer = zipfile.ZipFile(package)
    member = next(name for name in outer.namelist() if "TUSS 22" in name and name.endswith(".xlsx"))
    terms: dict[str, str] = {}
    for row in workbook_rows(outer.read(member)):
        code = row[0].strip() if row else ""
        if not CODE.fullmatch(code):
            continue
        term = " ".join((row[1] if len(row) > 1 else "").split())
        ended = row[4].strip() if len(row) > 4 else ""
        if term and not ended:  # A term with an end of validity is no longer ordered.
            terms[code] = term
    return sorted(terms.items())


def main(argv: list[str]) -> int:
    if len(argv) != 3 or not re.fullmatch(r"\d{6}", argv[2]):
        print(__doc__)
        return 2
    rows = lab_terms(Path(argv[1]))
    if len(rows) < 1000:
        print(f"Only {len(rows)} laboratory terms: is it the right package?")
        return 1
    # The release goes in reference_data.TUSS_VERSION and in refdata/README.md, not in the file name.
    target = ROOT / "med_records" / "refdata" / "tuss_22_laboratorio.csv"
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", lineterminator="\n")
        writer.writerow(("code", "term"))
        writer.writerows(rows)
    print(f"{len(rows)} terms written to {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
