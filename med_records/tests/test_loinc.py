"""The LOINC laboratory terms that come with the installation (#377).

The table holds the official names only: the pt-BR fully specified name of the Linguistic Variant
(the parts joined by ":") or, for a term without translation, the LOINC long common name. A LOINC
code is shown only with that name, an own marker takes only a code of the loaded table, and the page
"Bases de referência" says what was loaded with the notice the license asks for (§10).
"""

import csv
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from django.test import Client

from skeleton.service_api import InvalidInput

from .. import reference_data
from ..models import LoincTerm
from ..service_api import RecordsService
from .helpers import prepare
from .test_lab_catalog import archive_of, page_url
from .test_lab_catalog import load as load_catalog
from .test_settings_pages import client_for, in_settings, url

ROOT = Path(__file__).resolve().parents[2]
GLUCOSE = "2345-7"
NOTICE = (Path(reference_data.REFDATA) / "LOINC_short_license.txt").read_text("utf-8").strip()
# The official package, when the developer has it (it is not in the repository: 93 MB).
PACKAGE = Path(os.environ.get("MED_RECORDS_LOINC_PACKAGE", ROOT / "var" / "loinc" / "Loinc_2.83.zip"))
HEADER = reference_data.LOINC_COLUMNS


def shipped_lines(count: int) -> list[str]:
    with reference_data.LOINC_FILE.open(encoding="utf-8", newline="") as handle:
        lines = handle.read().split("\n")
    return lines[: count + 1]


@pytest.fixture
def small_loinc(tmp_path, monkeypatch):
    """The first terms of the shipped file and glucose: the load of the installation, in a fraction of the time."""
    lines = shipped_lines(200)
    lines += [line for line in shipped_lines(40000) if line.startswith(f"{GLUCOSE};")]
    small = tmp_path / "loinc.csv"
    small.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(reference_data, "LOINC_FILE", small)
    return small


def load_small(small: Path) -> None:
    call_command("load_loinc", str(small), "--version", reference_data.LOINC_VERSION, "--confirm")


# ---------------------------------------------------------------------------- the shipped file


def test_the_shipped_file_is_valid_and_names_every_code_of_the_catalog():
    rows = reference_data.read_loinc(reference_data.LOINC_FILE)
    by_code = {row["code"]: row for row in rows}
    assert len(rows) >= 30_000 and len(by_code) == len(rows)
    glucose = by_code[GLUCOSE]
    assert glucose["long_common_name"] == "Glucose [Mass/volume] in Serum or Plasma"
    assert [glucose[part] for part in LoincTerm.PARTS] == ["Glicose", "MCnc", "Pt", "Sor/Plas", "Qn", ""]
    # Every LOINC code of the reference catalog has its term, translated.
    lines = [line for line in reference_data.CATALOG_FILE.read_text("utf-8").splitlines() if not line.startswith("#")]
    catalog = {row["loinc"] for row in csv.DictReader(lines, delimiter=";")} - {""}
    assert catalog and catalog <= set(by_code)
    assert all(by_code[code]["component_pt"] for code in catalog)


@pytest.mark.skipif(not PACKAGE.is_file(), reason="the official LOINC package is not here (var/loinc/)")
def test_the_shipped_file_is_what_the_tool_makes_of_the_official_package():
    spec = importlib.util.spec_from_file_location("refdata_loinc", ROOT / "tools" / "refdata_loinc.py")
    tool = importlib.util.module_from_spec(spec)
    sys.modules["refdata_loinc"] = tool
    spec.loader.exec_module(tool)
    made = tool.loinc_rows(PACKAGE, tool.catalog_codes())
    shipped = reference_data.read_loinc(reference_data.LOINC_FILE)
    assert [tuple(row[field] for _column, field, _size in HEADER) for row in shipped] == [tuple(row) for row in made]


def test_a_broken_file_is_refused_with_its_line_only(skeleton_db, tmp_path):
    header = ";".join(column for column, _field, _size in HEADER)
    good = f"{GLUCOSE};Glucose [Mass/volume] in Serum or Plasma;Glucose SerPl-mCnc;CHEM;Glicose;MCnc;Pt;Sor/Plas;Qn;"
    cases = (
        (f"{good}\n2345;Bad code;;CHEM;;;;;;\n", "Line 3"),
        (f"{good}\n{good}\n", "Line 3"),
        ("1-8;Name;;CHEM;Só a parte;;;;;\n", "Line 2"),
        ("1-8;Name;;CHEM;;;;;;Método\n", "Line 2"),
        ("1-8;;;CHEM;;;;;;\n", "Line 2"),
    )
    for body, line in cases:
        broken = tmp_path / "loinc.csv"
        broken.write_text(f"{header}\n{body}", encoding="utf-8")
        with pytest.raises(CommandError, match=line) as error:
            call_command("load_loinc", str(broken), "--version", "2.83", "--confirm")
        assert "Glicose" not in str(error.value) and "Método" not in str(error.value)
    (tmp_path / "other.csv").write_text("code;name\n1-8;x\n", encoding="utf-8")
    with pytest.raises(CommandError):
        call_command("load_loinc", str(tmp_path / "other.csv"), "--version", "2.83", "--confirm")
    with pytest.raises(CommandError):
        call_command("load_loinc", str(broken), "--version", "v2", "--confirm")
    assert not LoincTerm.objects.exists()


# ---------------------------------------------------------------------------- the load


def test_the_installation_loads_loinc_once_and_a_new_release_updates_it(skeleton_db, small_loinc):
    assert "loinc" in reference_data.missing()
    assert "loinc" in reference_data.load_missing()
    total = LoincTerm.objects.count()
    glucose = LoincTerm.objects.get(code=GLUCOSE)
    assert total == 201 and glucose.version == "2.83" and glucose.display_name == "Glicose:MCnc:Pt:Sor/Plas:Qn"
    assert reference_data.load_missing() == []  # A second migration changes nothing.
    assert LoincTerm.objects.get(code=GLUCOSE).updated_at == glucose.updated_at
    # A new release changes what changed and keeps the terms it no longer carries.
    lines = small_loinc.read_text("utf-8").splitlines()
    newer = [lines[0]] + [line.replace("Glicose;", "Glicose sérica;") for line in lines if line.startswith(GLUCOSE)]
    small_loinc.write_text("\n".join(newer) + "\n", encoding="utf-8")
    call_command("load_loinc", str(small_loinc), "--version", "2.84", "--confirm")
    glucose = LoincTerm.objects.get(code=GLUCOSE)
    assert glucose.version == "2.84" and glucose.display_name.startswith("Glicose sérica:")
    assert LoincTerm.objects.count() == total and "glicose serica" in glucose.search_text


def test_the_switch_leaves_loinc_unloaded(skeleton_db, monkeypatch, small_loinc):
    monkeypatch.setenv(reference_data.SWITCH, "off")
    reference_data.load_after_migrate(sender=None)
    assert not LoincTerm.objects.exists()


# ---------------------------------------------------------------------------- the service and the pages


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    load_catalog()
    return clinic


def test_the_terms_are_read_by_code_with_their_official_name(ready, small_loinc):
    service = RecordsService()
    with ready.as_user(ready.a.doctor) as actor:
        assert service.loinc_terms(actor=actor, codes=(GLUCOSE,)) == ()
        assert {item.key: item.size for item in service.reference_tables(actor=actor)}["loinc"] == 0
    load_small(small_loinc)
    with ready.as_user(ready.a.reception) as actor:
        (term,) = service.loinc_terms(actor=actor, codes=(GLUCOSE, "99999-9", GLUCOSE))
        assert (term.code, term.name, term.version) == (GLUCOSE, "Glicose:MCnc:Pt:Sor/Plas:Qn", "2.83")
        assert term.long_common_name == "Glucose [Mass/volume] in Serum or Plasma"
        with pytest.raises(InvalidInput):
            service.loinc_terms(actor=actor, codes=[f"{n}-0" for n in range(201)])
        tables = {item.key: item for item in service.reference_tables(actor=actor)}
    assert set(tables) == {"icd10", "tuss", "loinc"}
    assert (tables["loinc"].version, tables["loinc"].size) == ("2.83", 201)


def test_an_own_marker_takes_only_a_code_of_the_loaded_table(ready, small_loinc):
    archive = archive_of(ready)

    def create(code: str, key: str):
        with ready.as_user(ready.a.doctor) as actor:
            return RecordsService().create_lab_marker(
                actor=actor,
                archive_id=archive,
                code=key,
                name="Glicose própria",
                unit="mg/dL",
                loinc=code,
                idempotency_key=key,
            )

    with pytest.raises(InvalidInput) as error:
        create(GLUCOSE, "glicose_antes")
    assert set(error.value.errors) == {"loinc"}
    load_small(small_loinc)
    with pytest.raises(InvalidInput):
        create("99999-9", "glicose_inexistente")
    assert create(GLUCOSE, "glicose_propria").loinc == GLUCOSE
    html = client_for(ready.a.doctor).get(page_url(ready, "settings_lab_markers")).content.decode()
    assert f"LOINC {GLUCOSE} · Glicose:MCnc:Pt:Sor/Plas:Qn" in html


def test_the_code_of_an_own_marker_is_chosen_in_the_live_search(ready, small_loinc):
    """#377 with #378: the LOINC field searches the loaded table on the server and keeps only its terms."""
    live = url(ready, "live_loinc")
    client = client_for(ready.a.doctor)
    assert client.get(live, {"q": "glicose"}).status_code == 405
    assert json.loads(client.post(live, {"q": "glicose"}).content)["results"] == []  # Not loaded yet.
    load_small(small_loinc)
    official = {"value": GLUCOSE, "label": "Glicose:MCnc:Pt:Sor/Plas:Qn", "detail": GLUCOSE}
    for term in ("glicose sor", "Glicose", "glucose serum", GLUCOSE, "2345"):
        response = client.post(live, {"q": term})
        assert response.status_code == 200 and "no-store" in response["Cache-Control"], term
        assert official in json.loads(response.content)["results"], term
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(ready.a.doctor)
    assert strict.post(live, {"q": "glicose"}).status_code == 403
    archive = archive_of(ready)
    new = page_url(ready, "settings_lab_marker_new")
    html = client.get(f"{new}?archive={archive}").content.decode()
    assert f'data-combobox-source="{live}"' in html and 'name="loinc"' in html
    marker = {"archive": str(archive), "code": "glicose_propria", "name": "Glicose própria", "unit": "mg/dL"}
    marker |= {"decimals": "0", "category": "other"}
    outside = client.post(new, marker | {"loinc": "99999-9", "idempotency_key": "outside"})
    assert outside.status_code == 400 and "Escolha uma opção da lista." in outside.content.decode()
    chosen = client.post(new, marker | {"loinc": GLUCOSE, "idempotency_key": "chosen"})
    assert chosen.status_code == 302
    listing = client.get(chosen["Location"]).content.decode()
    assert f"LOINC {GLUCOSE} · Glicose:MCnc:Pt:Sor/Plas:Qn" in listing


def test_the_page_of_the_reference_tables(ready, small_loinc):
    page = url(ready, "settings_references")
    doctor = client_for(ready.a.doctor)
    empty = in_settings(doctor.get(page))
    assert empty.count("Não carregado") == 3 and NOTICE.split(" (")[0] in empty
    load_small(small_loinc)
    html = in_settings(doctor.get(page))
    for name, source in (("CID-10", "DATASUS"), ("TUSS", "ANS"), ("LOINC", "Regenstrief Institute")):
        assert f'<span class="cell-primary" translate="no">{name}</span>' in html and source in html
    assert html.count("Não carregado") == 2 and ">2.83<" in html and ">201<" in html
    assert 'href="http://loinc.org/license"' in html and "LOINC® is a registered United States trademark" in html
    # The tab sits with the other tabs of Configurações › Prontuário, marked on its page.
    assert f'href="{page}" aria-current="page"' in html
    assert f'href="{page}"' in doctor.get(url(ready, "settings_templates")).content.decode()
    assert client_for(ready.a.admin).get(page).status_code == 200
    assert client_for(ready.a.reception).get(page).status_code == 404


def test_the_refdata_readme_and_the_notice_name_loinc():
    readme = (Path(reference_data.REFDATA) / "README.md").read_text("utf-8")
    assert "loinc_laboratorio.csv" in readme and reference_data.LOINC_VERSION in readme and "Regenstrief" in readme
    assert NOTICE in readme.replace("\n", " ")
    assert NOTICE.startswith("This material contains content from LOINC (http://loinc.org).")
