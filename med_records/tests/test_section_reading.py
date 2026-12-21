"""The sections of an encounter as the page shows them, for the apps that read it (#457)."""

import json
import uuid

import pytest

from ..service_api import (
    RecordsService,
    SectionField,
    SectionInfo,
    SectionLine,
    SectionType,
    record_kind_label,
    section_reading,
)
from .helpers import new_patient, open_chart, prepare, save, start


def section(section_type, data=None, text="", version=1):
    return SectionInfo(uuid.uuid4(), section_type, version, 0, json.dumps(data if data is not None else {}), text)


def lines(info):
    return [(line.label, line.value) for line in section_reading(info).lines]


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    return clinic


def test_the_section_an_app_reads_has_the_labels_and_values_of_the_page(ready):
    draft = start(ready, open_chart(ready, new_patient(ready)))
    values = (("systolic", "120"), ("diastolic", "80"), ("temperature", "36,5"), ("weight", "70"))
    save(ready, draft, "med_records.vitals", values, "Aferido em repouso.")
    with ready.as_user(ready.a.doctor) as doctor:
        (stored,) = RecordsService().encounter(actor=doctor, encounter_id=draft.header.sysid).sections
    found = section_reading(stored)
    assert (found.label, found.text) == ("Sinais vitais", "Aferido em repouso.")
    # The field nobody filled is out, the pressure is one value and the unit comes with the number.
    assert SectionLine("Pressão arterial", "120/80 mmHg") in found.lines
    assert SectionLine("Temperatura", "36,5 °C") in found.lines and SectionLine("Peso", "70 kg") in found.lines
    assert not [line for line in found.lines if line.label in ("Frequência cardíaca", "Altura")]


def test_the_diagnoses_and_the_text_fields_read_as_text():
    diagnoses = [
        {"code": "I10", "description": "Hipertensão essencial", "primary": True},
        {"code": "E11", "description": "Diabetes mellitus tipo 2", "primary": False},
    ]
    assert lines(section("med_records.assessment", {"diagnoses": diagnoses})) == [
        ("Diagnósticos (CID-10)", "I10 Hipertensão essencial (principal); E11 Diabetes mellitus tipo 2")
    ]
    assert lines(section("med_records.anamnesis", {"chief_complaint": "Dor"})) == [("Queixa principal", "Dor")]


def test_the_version_the_section_was_saved_with_gives_the_labels():
    from ..extension import SECTION_TYPES, isolated_registries

    with isolated_registries():
        for version, label in ((1, "Fuma"), (2, "Tabagismo")):
            fields = (
                SectionField("smoker", label, "boolean"),
                SectionField("side", "Lado", "choice", choices=(("r", "Direito"),)),
                SectionField("since", "Desde", "date"),
            )
            SECTION_TYPES.add(SectionType("med_example.habits", "Hábitos", fields, version=version), caller=None)
        data = {"smoker": False, "side": "r", "since": "2026-12-01"}
        assert lines(section("med_example.habits", data)) == [
            ("Fuma", "Não"),
            ("Lado", "Direito"),
            ("Desde", "01/12/2026"),
        ]
        assert lines(section("med_example.habits", data, version=2))[0] == ("Tabagismo", "Não")


def test_an_unknown_type_or_kind_reads_with_its_own_code():
    found = section_reading(section("gone.type", {"note": "Texto", "count": 2, "empty": ""}, "Livre"))
    assert (found.label, found.text) == ("gone.type", "Livre")
    assert found.lines == (SectionLine("note", "Texto"), SectionLine("count", "2"))
    assert section_reading(section("gone.type", [1, 2])).lines == ()
    assert record_kind_label("gone.kind") == "gone.kind"


def test_the_kinds_of_encounter_and_of_document_have_their_labels():
    assert record_kind_label("remote_contact") == "Contato a distância"
    assert record_kind_label("med_records.certificate") == "Atestado"
