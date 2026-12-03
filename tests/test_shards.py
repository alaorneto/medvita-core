"""CI slices of the suite (``pytest --shard I/N``) never lose nor repeat a test (#252). No database."""

import pytest

from . import shards

NODEIDS = [
    *(f"med_patients/tests/test_a.py::test_{n}" for n in range(30)),
    *(f"med_records/tests/test_b.py::test_{n}" for n in range(12)),
    *(f"med_records/tests/unit/test_c.py::test_{n}[{n}]" for n in range(40)),
    *(f"tests/test_d.py::Test::test_{n}" for n in range(5)),
    "tests/test_e.py::test_one",
]
COSTS = [(nodeid, shards.DATABASE_COST if "unit" not in nodeid else 1) for nodeid in NODEIDS]


@pytest.mark.parametrize("total", [1, 2, 3, 4, 6])
def test_slices_are_disjoint_and_together_the_suite(total):
    slices = [shards.select(COSTS, index, total) for index in range(1, total + 1)]
    assert sum(len(part) for part in slices) == len(NODEIDS)
    assert set().union(*slices) == set(NODEIDS)


def test_a_file_never_spans_two_slices():
    for index in (1, 2, 3):
        files = {shards.file_of(nodeid) for nodeid in shards.select(COSTS, index, 3)}
        others = {shards.file_of(n) for i in (1, 2, 3) if i != index for n in shards.select(COSTS, i, 3)}
        assert not files & others


def test_slices_are_balanced_by_cost_and_deterministic():
    weights = {"a": 100, "b": 60, "c": 50, "d": 10}
    assert shards.assign(weights, 2) == {"a": 1, "b": 2, "c": 2, "d": 1}
    assert shards.select(list(reversed(COSTS)), 2, 4) == shards.select(COSTS, 2, 4)


def test_node_ids_with_backslashes_name_the_same_file():
    assert shards.file_of("tests\\test_d.py::test_x") == "tests/test_d.py"


@pytest.mark.parametrize("value", ["", "0/2", "3/2", "1/0", "a/b", "1-2", "1/2/3", None])
def test_invalid_slices_are_refused(value):
    with pytest.raises(ValueError, match="--shard"):
        shards.parse(value)


def test_parse():
    assert shards.parse("2/3") == (2, 3)
