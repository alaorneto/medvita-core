"""The reference tables that come with the installation (#353): TUSS laboratory exams, ICD-10, marker catalog."""

import json
from pathlib import Path
from unittest.mock import ANY

import pytest
from django.core.management import CommandError, call_command

from skeleton.service_api import InvalidInput

from .. import reference_data
from ..models import Icd10Code, LabExam, LabMarker
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare
from .test_lab_orders import client_for, current, draft, issue, url

HEMOGRAMA = "40304361"


@pytest.fixture(autouse=True)
def without_loinc(tmp_path, monkeypatch):
    """LOINC has its own tests (test_loinc.py): its full load takes some 20 s, so these leave it out."""
    monkeypatch.setattr(reference_data, "LOINC_FILE", tmp_path / "absent.csv")


def test_the_shipped_tuss_file_is_valid_and_only_laboratory():
    rows = reference_data.read_tuss(reference_data.TUSS_FILE)
    codes = [code for code, _term in rows]
    assert len(rows) >= 1400 and len(set(codes)) == len(codes)
    assert all(code.startswith("403") and len(code) == 8 for code in codes)
    assert dict(rows)[HEMOGRAMA].startswith("Hemograma com contagem de plaquetas")


@pytest.mark.skipif(not reference_data.ICD10_FILE.is_file(), reason="refdata/cid10_datasus.csv not built yet")
def test_the_shipped_icd10_file_is_valid():
    rows = dict(reference_data.read_icd10(reference_data.ICD10_FILE))
    assert len(rows) > 12000 and rows["J45.0"].startswith("Asma predominantemente")


def test_a_broken_tuss_file_is_refused_with_its_line(skeleton_db, tmp_path):
    broken = tmp_path / "tuss.csv"
    broken.write_text("code;term\n40304361;Hemograma\n10101012;Consulta\n", encoding="utf-8")
    with pytest.raises(CommandError, match="Line 3"):
        call_command("load_tuss", str(broken), "--version", "202611", "--confirm")
    with pytest.raises(CommandError, match="AAAAMM"):
        call_command("load_tuss", str(broken), "--version", "v1", "--confirm")
    assert not LabExam.objects.exists()


def test_the_installation_loads_what_is_missing_once(skeleton_db, monkeypatch):
    assert not LabExam.objects.exists()
    loaded = reference_data.load_missing()
    expected = ["tuss", "catalog"] + (["icd10"] if reference_data.ICD10_FILE.is_file() else [])
    assert sorted(loaded) == sorted(expected)
    exams = LabExam.objects.count()
    assert exams >= 1400 and LabMarker.all_objects.filter(catalog_version="v1").exists()
    stamp = LabExam.objects.get(code=HEMOGRAMA).updated_at
    assert reference_data.load_missing() == []  # A second migration changes nothing.
    assert LabExam.objects.count() == exams and LabExam.objects.get(code=HEMOGRAMA).updated_at == stamp
    if reference_data.ICD10_FILE.is_file():
        assert Icd10Code.objects.filter(code="J45.0").exists()


def test_the_switch_turns_the_load_off(skeleton_db, monkeypatch):
    monkeypatch.setenv(reference_data.SWITCH, "off")
    reference_data.load_after_migrate(sender=None)
    assert not LabExam.objects.exists()
    monkeypatch.setenv(reference_data.SWITCH, "on")
    reference_data.load_after_migrate(sender=None, using="other")
    assert not LabExam.objects.exists()


@pytest.fixture
def loaded(clinic):
    ready = prepare(clinic)
    reference_data.load_missing()
    return ready


def test_exams_are_searched_by_words_and_code(loaded):
    with loaded.as_user(loaded.a.reception) as actor:
        found = RecordsService().search_lab_exams(actor=actor, query="hemograma plaquetas")
        assert found[0].code == HEMOGRAMA and found[0].ref == f"t:{HEMOGRAMA}"
        assert [item.code for item in RecordsService().search_lab_exams(actor=actor, query="4030436")] == [HEMOGRAMA]
        assert RecordsService().search_lab_exams(actor=actor, query="tireoestimulante")
        with pytest.raises(InvalidInput):
            RecordsService().search_lab_exams(actor=actor, query=" ")


def test_a_tuss_exam_is_ordered_and_printed_with_its_code(loaded):
    chart = open_chart(loaded, new_patient(loaded, full_name="Maria Exame"))
    order = draft(loaded, chart)
    with loaded.as_user(loaded.a.doctor) as actor:
        service = RecordsService()
        with pytest.raises(InvalidInput):
            service.add_lab_order_items(
                actor=actor,
                order_id=order.header.sysid,
                exam_codes=("10101012",),
                expected_revision=order.header.revision,
            )
        order = service.add_lab_order_items(
            actor=actor,
            order_id=order.header.sysid,
            exam_codes=(HEMOGRAMA, HEMOGRAMA),
            expected_revision=order.header.revision,
        )
    (item,) = order.items
    assert item.marker_ref == f"t:{HEMOGRAMA}" and item.marker_name.endswith(f"(TUSS {HEMOGRAMA})")
    issued = issue(loaded, order)
    assert f"TUSS {HEMOGRAMA}" in issued.text
    printed = client_for(loaded.a.doctor).get(url(loaded, "lab_order_print", order.header.sysid)).content.decode()
    assert f"TUSS {HEMOGRAMA}" in printed and current(loaded, order.header.sysid).header.status == "issued"


def test_the_exam_search_of_the_editor_offers_tuss(loaded):
    chart = open_chart(loaded, new_patient(loaded))
    found = client_for(loaded.a.doctor).post(url(loaded, "live_exams", chart.sysid), {"q": "hemograma"})
    assert {"value": f"t:{HEMOGRAMA}", "label": ANY, "detail": f"TUSS {HEMOGRAMA}"} in json.loads(found.content)[
        "results"
    ]


def test_the_refdata_readme_names_origin_and_version():
    readme = (Path(reference_data.REFDATA) / "README.md").read_text("utf-8")
    assert "tuss_22_laboratorio.csv" in readme and reference_data.TUSS_VERSION in readme and "ANS" in readme
    assert "cid10_datasus.csv" in readme and "DATASUS" in readme
