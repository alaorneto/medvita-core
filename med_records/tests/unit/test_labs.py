"""The lab catalog rules (#186): range choice, decimals and the catalog file (no database)."""

from decimal import Decimal
from pathlib import Path

import pytest

from ...labs import (
    CatalogError,
    RangeCandidate,
    check_version,
    choose_range,
    decimal_text,
    parse_decimal,
    read_catalog,
)

YEARS = 12
# One marker's table: adult ranges by sex, older men, a child, pregnancy by trimester and "any".
TABLE = (
    RangeCandidate("adult_any", "any", 18 * YEARS, None, "any"),
    RangeCandidate("adult_female", "female", 18 * YEARS, None, "any"),
    RangeCandidate("adult_male", "male", 18 * YEARS, None, "any"),
    RangeCandidate("older_male", "male", 60 * YEARS, None, "any"),
    RangeCandidate("child", "any", 24, 12 * YEARS, "any"),
    RangeCandidate("pregnant_t2", "female", None, None, "t2"),
    RangeCandidate("not_pregnant_female", "female", 18 * YEARS, None, "none"),
)


@pytest.mark.parametrize(
    ("sex", "age_months", "pregnancy", "expected"),
    [
        ("female", 30 * YEARS, "none", "not_pregnant_female"),  # "none" beats "any" for who is not pregnant
        ("male", 70 * YEARS, "none", "older_male"),  # the narrower age span wins
        ("male", 30 * YEARS, "none", "adult_male"),  # one sex beats "any"
        ("female", 30 * YEARS, "t2", "pregnant_t2"),  # pregnancy beats age and sex
        ("female", 30 * YEARS, "t1", "adult_female"),  # no t1 range: the adult one for any situation
        ("female", 60, "none", "child"),  # a child of 60 months
        ("intersex", 30 * YEARS, "none", "adult_any"),  # only ranges for any sex
        ("unknown", 18 * YEARS, "none", "adult_any"),  # the minimum age is inclusive
        ("female", 12 * YEARS, "none", None),  # the maximum is exclusive: 12 years is past the child range
        ("female", 12, "none", None),  # no range for a baby
    ],
)
def test_the_most_specific_range_wins(sex, age_months, pregnancy, expected):
    chosen = choose_range(TABLE, sex=sex, age_months=age_months, pregnancy=pregnancy)
    assert (chosen.key if chosen else None) == expected


def test_a_child_of_60_months_gets_nothing_from_adult_ranges_and_ties_are_stable():
    adults = [item for item in TABLE if item.key.startswith("adult")]
    assert choose_range(adults, sex="female", age_months=60, pregnancy="none") is None
    assert choose_range((), sex="female", age_months=60, pregnancy="none") is None
    twins = [RangeCandidate("b", tiebreak=("b",)), RangeCandidate("a", tiebreak=("a",))]
    assert choose_range(twins, sex="male", age_months=400, pregnancy="none").key == "a"


@pytest.mark.parametrize(
    ("value", "text"),
    [("4.50", "4.5"), ("150", "150"), (" 0,51 ", "0.51"), (Decimal("1E+2"), "100"), (7, "7"), ("-0.0", "0")],
)
def test_decimals_are_canonical_text(value, text):
    assert decimal_text(parse_decimal(value)) == text


@pytest.mark.parametrize("value", [1.5, True, "1.23456", "abc", "1e3", "10000000000", [1]])
def test_decimals_refuse_floats_and_bad_text(value):
    with pytest.raises(ValueError):
        parse_decimal(value)


def test_open_limits():
    assert parse_decimal("") is None and parse_decimal(None) is None and decimal_text(None) == ""


HEADER = "kind;code;name;unit;decimals;category;loinc;sex;age_min_months;age_max_months;pregnancy;low;high;label;source;markers"


def marker(code="ferritin", name="Ferritina"):
    return f"marker;{code};{name};ng/mL;0;iron;2276-4;;;;;;;;;"


def range_(code="ferritin", sex="female", low="15", high="150", pregnancy="any", ages=("216", "")):
    return f"range;{code};;;;;;{sex};{ages[0]};{ages[1]};{pregnancy};{low};{high};Adulta;Fonte;"


def panel(code="iron_panel", markers="ferritin"):
    return f"panel;{code};Ferro;;;;;;;;;;;;;{markers}"


def test_a_valid_file():
    catalog = read_catalog(["# comment; ignored", HEADER, "", marker(), range_(), range_(sex="male"), panel()])
    assert [item.code for item in catalog.markers] == ["ferritin"]
    assert [(item.sex, item.low, item.high) for item in catalog.ranges] == [
        ("female", Decimal("15"), Decimal("150")),
        ("male", Decimal("15"), Decimal("150")),
    ]
    assert catalog.panels[0].markers == ("ferritin",)


@pytest.mark.parametrize(
    ("lines", "line", "message"),
    [
        ([marker(), range_(low="200", high="150")], 3, "low is above high"),
        ([marker(), marker()], 3, "repeated marker"),
        ([marker(), range_(sex="woman")], 3, "unknown sex"),
        ([marker(), range_(sex="male", pregnancy="t2")], 3, "male sex"),
        ([marker(), range_(pregnancy="t4")], 3, "unknown pregnancy"),
        ([marker(), range_(low="", high="")], 3, "low, high or both"),
        ([marker(), range_(ages=("120", "60"))], 3, "below age_max_months"),
        ([marker(), range_(low="1.5.0")], 3, "decimal"),
        ([marker(), range_(code="tsh")], 3, "not in the file"),
        ([marker(), range_(), range_()], 4, "repeated range"),
        ([marker(), panel(markers="ferritin|tsh")], 3, "not in the file"),
        ([marker(), panel(markers="ferritin|ferritin")], 3, "repeated marker in the panel"),
        ([marker(), panel(), panel()], 4, "repeated panel"),
        ([marker("Ferritin")], 2, "invalid marker code"),
        ([marker().replace("2276-4", "LOINC")], 2, "LOINC"),
        ([marker().replace(";iron;", ";bones;")], 2, "unknown category"),
        ([marker() + ";extra"], 2, "exactly 16 columns"),
        (["exam;x;;;;;;;;;;;;;;"], 2, "kind is marker, range or panel"),
    ],
)
def test_an_invalid_line_is_named(lines, line, message):
    with pytest.raises(CatalogError, match=message) as error:
        read_catalog([HEADER, *lines])
    assert error.value.line == line and str(error.value).startswith(f"Line {line}:")


def test_the_whole_file_is_checked():
    with pytest.raises(CatalogError, match="lacks the columns"):
        read_catalog(["kind;code;name", marker()])
    with pytest.raises(CatalogError, match="no marker"):
        read_catalog([HEADER])
    for version in ("", "v 1", "x" * 21, None):
        with pytest.raises(CatalogError):
            check_version(version)
    assert check_version("2026.1") == "2026.1"


REQUESTED = {
    "glucose_fasting",
    "hba1c",
    "insulin_fasting",
    "cholesterol_total",
    "hdl",
    "ldl",
    "triglycerides",
    "ast",
    "alt",
    "ggt",
    "urea",
    "creatinine",
    "uric_acid",
    "hemoglobin",
    "hematocrit",
    "mcv",
    "mch",
    "leukocytes",
    "platelets",
    "ferritin",
    "iron",
    "transferrin",
    "transferrin_saturation",
    "vitamin_b12",
    "folate",
    "vitamin_d_25oh",
    "pth",
    "calcium",
    "magnesium",
    "zinc",
    "tsh",
    "free_t4",
    "crp_hs",
    "albumin",
    "total_protein",
    "sodium",
    "potassium",
    "testosterone_total",
    "estradiol",
    "cortisol",
}


def test_the_shipped_catalog_is_valid_and_complete():
    path = Path(__file__).resolve().parents[2] / "refdata" / "lab_catalog_v1.csv"
    catalog = read_catalog(path.read_text(encoding="utf-8").splitlines())
    codes = {item.code for item in catalog.markers}
    assert REQUESTED <= codes
    with_range = {item.marker for item in catalog.ranges}
    assert codes == with_range, "every marker has a range"
    assert all(item.source for item in catalog.ranges), "every range says its source"
    assert {"lipid_profile", "anemia", "thyroid", "nutrology_routine", "pregnancy_t1"} <= {
        item.code for item in catalog.panels
    }
