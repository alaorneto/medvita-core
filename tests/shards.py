"""Slices of the suite for parallel CI jobs: ``pytest --shard I/N`` (#252).

A slice is made of whole test files, so the snapshots of a module (``tests/snapshots.py``) are built
once per worker. The slices are balanced by cost: a test that asks for ``skeleton_db`` recreates the
schema and costs seconds, any other test milliseconds. Each file goes, heaviest first, to the
lightest slice so far, so the result depends only on the collected tests: a new file joins a slice by
itself, and the N slices are disjoint and together are the whole suite.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

_SHARD = re.compile(r"([1-9][0-9]{0,2})/([1-9][0-9]{0,2})")
# Cost of a database test in units of a test without one: a worker spends seconds on the first and
# milliseconds on the second, so the exact ratio matters little.
DATABASE_COST = 25


def parse(value: str | None) -> tuple[int, int]:
    """``"2/3"`` is ``(2, 3)``: the second of three slices."""
    match = _SHARD.fullmatch(value or "")
    if not match or int(match[1]) > int(match[2]):
        raise ValueError(f"--shard expects I/N with 1 <= I <= N, for example 1/2; got {value!r}.")
    return int(match[1]), int(match[2])


def file_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0].replace("\\", "/")


def assign(weights: Mapping[str, int], total: int) -> dict[str, int]:
    """Slice (1..total) of each file: heaviest first, each to the lightest slice (ties: path, lowest slice)."""
    load = [0] * total
    assignment = {}
    for path in sorted(weights, key=lambda path: (-weights[path], path)):
        lightest = min(range(total), key=lambda position: (load[position], position))
        assignment[path] = lightest + 1
        load[lightest] += weights[path]
    return assignment


def select(costs: Iterable[tuple[str, int]], index: int, total: int) -> set[str]:
    """Node ids of slice ``index`` of ``total``, from ``(node id, cost)`` pairs."""
    pairs = list(costs)
    weights: dict[str, int] = {}
    for nodeid, cost in pairs:
        weights[file_of(nodeid)] = weights.get(file_of(nodeid), 0) + cost
    assignment = assign(weights, total)
    return {nodeid for nodeid, _ in pairs if assignment[file_of(nodeid)] == index}
