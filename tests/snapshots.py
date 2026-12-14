"""Snapshots of the test database after ``clinic`` and the fixtures built only on it (#252).

Every database test starts from schema ``skeleton`` as migrated (``skeleton_db``), and almost every
one then builds the clinic and the ``ready`` of its module: two organizations, eight people, four
apps and the setup of each app, the same rows test after test. Here the first test of a worker that
builds such a fixture keeps a template of the schema right after it (``pg_dump``, a
``SchemaTemplate`` of the core's kit), with a copy of the fixture's value; the next tests of the
worker that ask for the same fixture start from that template instead of the migrated schema and
get a fresh copy of the value, without running the fixture.

Every test still starts from exactly the template's schema and rows: the core's kit recreates the
schema from it, or deletes the rows the previous test wrote when that test started from the same
template (#369); only the starting rows are the ones the fixture would have written. A fixture takes part (a link of the chain) only when:

- it is ``clinic`` itself, or a plain function fixture whose only argument is the previous link
  (``ready(clinic)``, then ``chart(ready)``): no generator, no params, no other fixture, so nothing
  outside the database is left behind and nothing else changes what it builds;
- nothing set up before it in the test, apart from the previous links and fixtures that never touch
  the database (``NEUTRAL``) or test parameters, could have changed the database or the clock.

Anything else runs as before. A value that cannot be deep-copied turns the snapshot of that link off.
``MED_TEST_SNAPSHOTS=0`` turns them all off.
"""

from __future__ import annotations

import copy
import inspect
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

ENV = "MED_TEST_SNAPSHOTS"
ROOT = "clinic"
# Fixtures that do not touch the database or the clock when they are set up: pytest's and
# pytest-django's (the autouse ones act only on markers the suite does not use) and the database's.
NEUTRAL = frozenset(
    {
        "request",
        "monkeypatch",
        "tmp_path",
        "tmp_path_factory",
        "subtests",
        "settings",
        "capsys",
        "capfd",
        "caplog",
        "recwarn",
        "django_db_blocker",
        "django_test_environment",
        "_django_db_marker",
        "_django_setup_unittest",
        "_dj_autoclear_mailbox",
        "_django_clear_site_cache",
        "_django_isolate_apps",
        "_django_set_urlconf",
        "_fail_for_invalid_template_variable",
        "_template_string_if_invalid_marker",
        "_live_server_helper",
        "skeleton_db",
        "_schema_template",
    }
)
_NEUTRAL_MODULES = ("_pytest.", "pytest_django.", "xdist.", "conftest")


@dataclass(frozen=True)
class Snapshot:
    template: Any  # The SchemaTemplate of the core's kit: kept, so that the same object is asked for again.
    values: tuple[Any, ...]


# Per process (each pytest-xdist worker has its own database): link key -> snapshot, or None when
# the snapshot of that link is off (no pg_dump, or a value that cannot be copied).
_SNAPSHOTS: dict[tuple[str, ...], Snapshot | None] = {}
_PLAN = pytest.StashKey["Plan"]()


def enabled() -> bool:
    return os.environ.get(ENV, "1") != "0"


@dataclass
class Plan:
    """The links of one test, what was restored and what is still to be kept."""

    definitions: tuple[Any, ...]
    keys: tuple[tuple[str, ...], ...]
    dump: Callable[[], Any]
    seeded: tuple[Any, ...] = ()
    values: list[Any] = field(default_factory=list)

    @property
    def restore_template(self) -> Any:
        """The template of the deepest snapshot this test starts from, or None for the migrated schema."""
        snapshot = _SNAPSHOTS.get(self.keys[len(self.seeded) - 1]) if self.seeded else None
        return snapshot.template if snapshot else None

    def index(self, fixturedef: Any) -> int | None:
        return next((position for position, known in enumerate(self.definitions) if known is fixturedef), None)

    def record(self, position: int, value: Any) -> None:
        """Keep the value of link ``position`` and, the first time it is built, the snapshot after it."""
        if position != len(self.values):
            return  # Out of order: never expected, and never worth a wrong snapshot.
        self.values.append(value)
        key = self.keys[position]
        if position < len(self.seeded) or key in _SNAPSHOTS:
            return
        try:
            values = copy.deepcopy(tuple(self.values))
        except Exception:  # noqa: BLE001 - any value that cannot be copied only turns this snapshot off
            _SNAPSHOTS[key] = None
            return
        template = self.dump()
        _SNAPSHOTS[key] = Snapshot(template, values) if template is not None else None


def _definition(item: Any, name: str) -> Any:
    definitions = item._fixtureinfo.name2fixturedefs.get(name)
    return definitions[-1] if definitions else None


def _identity(definition: Any) -> str:
    function = definition.func
    return f"{function.__module__}:{function.__qualname__}:{definition.baseid}"


def _plain(definition: Any, argument: str) -> bool:
    function = definition.func
    return (
        definition.scope == "function"
        and definition.params is None
        and tuple(definition.argnames) == (argument,)
        and not inspect.isgeneratorfunction(function)
        and not inspect.isasyncgenfunction(function)
        and not inspect.iscoroutinefunction(function)
    )


def _chain(item: Any) -> list[tuple[str, Any]]:
    """``clinic`` and the plain fixtures of the test built each only on the previous one, in order."""
    names = list(getattr(item, "fixturenames", ()))
    root = _definition(item, ROOT) if ROOT in names else None
    if root is None or not _plain(root, "skeleton_db"):
        return []
    chain = [(ROOT, root)]
    while True:
        taken = {name for name, _ in chain}
        following = [
            (name, definition)
            for name in names
            if name not in taken
            and (definition := _definition(item, name)) is not None
            and _plain(definition, chain[-1][0])
        ]
        if len(following) != 1:
            return chain
        chain.append(following[0])


def _setup_order(item: Any) -> list[str]:
    """The fixtures of the test in the order pytest sets them up (each one after its arguments)."""
    order: list[str] = []
    seen: set[str] = set()

    def visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        definition = _definition(item, name)
        for argument in definition.argnames if definition is not None else ():
            visit(argument)
        order.append(name)

    for name in item.fixturenames:
        visit(name)
    return order


def _neutral(item: Any, name: str) -> bool:
    definition = _definition(item, name)
    if definition is None:
        return name == "request"
    if getattr(definition.func, "__name__", "") == "get_direct_param_fixture_func":
        return True  # A value of @pytest.mark.parametrize.
    return name in NEUTRAL and definition.func.__module__.startswith(_NEUTRAL_MODULES)


def eligible_chain(item: Any) -> list[tuple[str, Any]]:
    """The links of the chain set up before anything that could change the database or the clock."""
    order = _setup_order(item)
    eligible: list[tuple[str, Any]] = []
    allowed: set[str] = set()
    for name, definition in _chain(item):
        before = order[: order.index(name)]
        if any(other not in allowed and not _neutral(item, other) for other in before):
            break
        eligible.append((name, definition))
        allowed.add(name)
    return eligible


def plan(item: Any, dump: Callable[[], Any]) -> Plan | None:
    """Plan of ``item``, kept in its stash: the deepest snapshot to restore and the links to keep."""
    if not enabled():
        return None
    chain = eligible_chain(item)
    if not chain:
        return None
    definitions = tuple(definition for _, definition in chain)
    identities = [_identity(definition) for definition in definitions]
    keys = tuple(tuple(identities[: position + 1]) for position in range(len(identities)))
    seeded: tuple[Any, ...] = ()
    for key in reversed(keys):
        snapshot = _SNAPSHOTS.get(key)
        if snapshot is not None:
            seeded = copy.deepcopy(snapshot.values)
            break
    result = Plan(definitions=definitions, keys=keys, dump=dump, seeded=seeded)
    item.stash[_PLAN] = result
    return result


def forget(item: Any) -> None:
    if _PLAN in item.stash:
        del item.stash[_PLAN]


def _plan_of(request: Any) -> Plan | None:
    node = getattr(request, "node", None)
    return node.stash.get(_PLAN, None) if isinstance(node, pytest.Item) else None


class SeedPlugin:
    """Gives a link restored from a snapshot its copied value instead of running the fixture."""

    @pytest.hookimpl(tryfirst=True)
    def pytest_fixture_setup(self, fixturedef: Any, request: Any) -> Any:
        current = _plan_of(request)
        position = current.index(fixturedef) if current else None
        if current is None or position is None or position >= len(current.seeded):
            return None
        for argument in fixturedef.argnames:
            request.getfixturevalue(argument)
        value = current.seeded[position]
        fixturedef.cached_result = (value, fixturedef.cache_key(request), None)
        return value


class RecordPlugin:
    """Keeps the value of each link and, the first time a link is built, the snapshot after it."""

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(self, fixturedef: Any, request: Any) -> Any:
        value = yield
        current = _plan_of(request)
        position = current.index(fixturedef) if current else None
        if current is not None and position is not None:
            current.record(position, value)
        return value


def register(pluginmanager: Any) -> None:
    if not pluginmanager.has_plugin("med-snapshots-seed"):
        pluginmanager.register(SeedPlugin(), "med-snapshots-seed")
        pluginmanager.register(RecordPlugin(), "med-snapshots-record")
