"""The professional's CNS (#447): the same digit rule as the patient's card."""

import pytest

from ...services import clean_professional
from ...validators import valid_cns

VALID = ("123456789010000", "200000000000003", "270000000010018", "700000000000005", "900000000000008")
INVALID = ("123456789010006", "200000000000002", "700000000000004", "300000000000000", "12345678901000", "")


@pytest.mark.parametrize("value", VALID)
def test_a_valid_cns(value):
    assert valid_cns(value)


@pytest.mark.parametrize("value", INVALID)
def test_an_invalid_cns(value):
    assert not valid_cns(value)


def test_the_cns_is_kept_as_digits_and_refused_with_its_message():
    assert clean_professional({"cns": "700 0000 0000 0005"}, partial=True) == {"cns": "700000000000005"}
    assert clean_professional({"cns": ""}, partial=True) == {"cns": ""}
    from skeleton.service_api import InvalidInput

    with pytest.raises(InvalidInput) as error:
        clean_professional({"cns": "700000000000004"}, partial=True)
    assert error.value.errors["cns"][0].startswith("O CNS tem 15 dígitos")
