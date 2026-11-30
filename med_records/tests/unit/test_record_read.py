"""The arguments of ``RecordsService.record_read`` (#183), checked without the database."""

import pytest

from skeleton.service_api import InvalidInput

from ...extension import calling_app
from ...service_api import EXTERNAL_READ_ACTIONS, _external_table, _via


@pytest.mark.parametrize(
    ("app", "table"),
    [
        ("med_example", "med_example.examplenote"),
        ("med_example", "med_example.exampleboard"),
        ("med_records", "med_records.encounter"),
    ],
)
def test_a_table_of_the_app_with_a_spec_is_accepted(app, table):
    assert _external_table(app, table) == table


@pytest.mark.parametrize(
    ("app", "table"),
    [
        ("med_example", "med_records.encounter"),  # A table of another app.
        ("med_example", "med_example.nothing"),  # No such table.
        ("med_records", "med_records.icd10code"),  # A global table: no access route, no clinical content.
        ("med_example", "med_example"),
        ("med_example", "Med_Example.ExampleNote"),
        ("med_example", "med_example.examplenote; drop"),
        ("med_example", "med_example." + "x" * 60),
        ("med_example", None),
    ],
)
def test_a_table_outside_the_app_or_without_access_is_refused(app, table):
    with pytest.raises(InvalidInput) as error:
        _external_table(app, table)
    assert "target_table" in error.value.errors


@pytest.mark.parametrize("value", ["", "slot:med_patients.header_highlights", "page:plan", "api", "a" * 80])
def test_an_internal_code_is_a_valid_via(value):
    assert _via(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "Maria da Silva",
        "maria@example.test",
        "slot:12345678900",
        "123.456.789-00",
        "slot:Med_Patients",
        "slot:" + "a" * 80,
        "slot::double",
        None,
        42,
    ],
)
def test_free_text_or_a_long_via_is_refused(value):
    with pytest.raises(InvalidInput) as error:
        _via(value)
    assert "via" in error.value.errors


def test_the_actions_are_a_closed_set():
    assert EXTERNAL_READ_ACTIONS == ("read", "print", "export")


def test_the_calling_app_comes_from_the_stack():
    assert calling_app() == "med_records"  # This module belongs to the records app.
