"""Validation of structured sections and the section type registry (no database)."""

import pytest

from skeleton.service_api import InvalidInput

from ...extension import SECTION_TYPES, SectionField, SectionType, isolated_registries, register_section_type
from ...sections import BASIC_TYPES, bmi_class, body_mass_index, derived_rows, field_errors, validate_section

TYPES = {item.code: item for item in BASIC_TYPES}


def test_valid_data_is_normalized():
    data, text = validate_section(
        TYPES["med_records.vitals"],
        {"systolic": "120", "diastolic": 80, "temperature": "36,50", "weight": 70.0, "height": 175, "spo2": None},
        "",
    )
    assert data == {"systolic": 120, "diastolic": 80, "temperature": "36.5", "weight": "70", "height": 175}
    assert text == ""
    assert body_mass_index(data) == "22.9"


@pytest.mark.parametrize(
    ("code", "data"),
    [
        ("med_records.vitals", {"pulse": 80}),
        ("med_records.vitals", {"systolic": 400}),
        ("med_records.vitals", {"systolic": "abc"}),
        ("med_records.vitals", {"systolic": True}),
        ("med_records.vitals", {"temperature": "nan"}),
        ("med_records.anamnesis", {"chief_complaint": 12}),
        ("med_records.anamnesis", {"chief_complaint": "x" * 501}),
        ("med_records.assessment", {"diagnoses": [{"code": "J45", "primary": True}, {"code": "I10", "primary": True}]}),
        ("med_records.assessment", {"diagnoses": [{"code": "XYZ"}]}),
        ("med_records.assessment", {"diagnoses": [{"code": "J45", "note": "x"}]}),
    ],
)
def test_invalid_data_is_refused(code, data):
    with pytest.raises(InvalidInput):
        validate_section(TYPES[code], data, "")


def test_choice_required_date_and_free_text():
    kind = SectionType(
        "med_records.test_kind",
        "Teste",
        (
            SectionField("side", "Lado", "choice", required=True, choices=(("left", "Esquerdo"), ("right", "Direito"))),
            SectionField("on", "Data", "date"),
            SectionField("ok", "Sim", "boolean"),
        ),
        has_text=False,
    )
    assert validate_section(kind, {"side": "left", "on": "2026-01-02", "ok": "on"}) == (
        {"side": "left", "on": "2026-01-02", "ok": True},
        "",
    )
    for data in ({}, {"side": "up"}, {"side": "left", "on": "02/01/2026"}, {"side": "left", "ok": "maybe"}):
        with pytest.raises(InvalidInput):
            validate_section(kind, data)
    with pytest.raises(InvalidInput):
        validate_section(kind, {"side": "left"}, "texto")
    with pytest.raises(InvalidInput):
        validate_section(TYPES["med_records.free_text"], {}, "x" * 50_001)


def test_diagnoses_are_normalized():
    data, _text = validate_section(
        TYPES["med_records.assessment"],
        {"diagnoses": [{"code": "j45.0", "description": " Asma ", "primary": True}, {"code": "I10"}]},
    )
    assert data["diagnoses"] == [
        {"code": "J45.0", "description": "Asma", "primary": True},
        {"code": "I10", "description": "", "primary": False},
    ]


def test_registry_refuses_foreign_and_duplicated_codes():
    with isolated_registries():
        with pytest.raises(ValueError):
            register_section_type(SectionType("med_patients.x", "X"))
        with pytest.raises(ValueError):
            register_section_type(SectionType("bad code", "X"))
        with pytest.raises(ValueError):
            register_section_type(SectionType(TYPES["med_records.vitals"].code, "Outro", version=1))


def test_versions_live_side_by_side():
    with isolated_registries():
        old = SECTION_TYPES.get("med_records.free_text")
        newer = SectionType("med_records.free_text", "Texto livre v2", (SectionField("title", "Título", "text"),), 2)
        register_section_type(newer)
        assert SECTION_TYPES.get("med_records.free_text") == newer
        assert SECTION_TYPES.get("med_records.free_text", 1) == old
    assert SECTION_TYPES.get("med_records.free_text") == old


# ------------------------------------------------------------------ #200: anthropometry


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"weight": "96", "height": "1,75"}, {"weight": "96", "height": "175", "bmi": "31.3"}),
        ({"weight": "96", "height": "175"}, {"weight": "96", "height": "175", "bmi": "31.3"}),
        ({"weight": "96,0", "height": 1.75}, {"weight": "96", "height": "175", "bmi": "31.3"}),
        ({"weight": "70", "height": "1.755"}, {"weight": "70", "height": "175.5", "bmi": "22.7"}),
        ({"height": "1,75", "abdominal": "108,5"}, {"height": "175", "abdominal": "108.5"}),
        ({"weight": "96", "bmi": "18"}, {"weight": "96"}),
    ],
)
def test_the_anthropometry_takes_metres_or_centimetres_and_computes_the_bmi(data, expected):
    assert validate_section(TYPES["med_records.anthropometry"], data, "") == (expected, "")


@pytest.mark.parametrize(
    ("data", "field"),
    [({"weight": "0"}, "weight"), ({"height": "3,5"}, "height"), ({"height": "350"}, "height"), ({"hip": "-1"}, "hip")],
)
def test_the_anthropometry_refuses_values_out_of_range(data, field):
    with pytest.raises(InvalidInput) as refused:
        validate_section(TYPES["med_records.anthropometry"], data, "")
    assert list(refused.value.errors) == [f"data.{field}"]
    assert set(field_errors(TYPES["med_records.anthropometry"], data)) == {field}


def test_the_bmi_is_decimal_rounded_half_up_with_its_adult_range():
    assert body_mass_index({"weight": "96", "height": "175"}) == "31.3"
    assert body_mass_index({"weight": "0.1", "height": "0"}) == ""
    assert body_mass_index({"weight": "70"}) == ""
    # 22.45 rounds up, as on paper (a float would give 22.4).
    assert body_mass_index({"weight": "22.45", "height": "100"}) == "22.5"
    assert [bmi_class(value) for value in ("18.4", "18.5", "24.9", "25", "30", "35", "39.9", "40")] == [
        "baixo peso",
        "peso adequado",
        "peso adequado",
        "sobrepeso",
        "obesidade grau I",
        "obesidade grau II",
        "obesidade grau II",
        "obesidade grau III",
    ]
    rows = derived_rows("med_records.anthropometry", {"bmi": "31.3"})
    assert rows == [{"label": "IMC (calculado)", "value": "31,3 kg/m²", "note": "Faixa de adulto: obesidade grau I."}]
    assert derived_rows("med_records.anthropometry", {"weight": "96"}) == []
    assert derived_rows("med_records.plan", {"bmi": "31.3"}) == []
