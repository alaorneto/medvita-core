"""Which fixtures start from a snapshot of the database (``tests/snapshots.py``, #252)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from . import snapshots


def _function(name, module="tests.test_module", generator=False):
    if generator:

        def function():
            yield

    else:

        def function():
            return None

    function.__name__ = function.__qualname__ = name
    function.__module__ = module
    return function


def _definition(name, argnames, *, module="tests.test_module", generator=False, scope="function", params=None):
    return SimpleNamespace(
        func=_function(name, module, generator),
        argnames=tuple(argnames),
        scope=scope,
        params=params,
        baseid="tests/test_module.py",
    )


def _item(fixturenames, **definitions):
    """A test asking for ``fixturenames``; ``clinic`` and ``skeleton_db`` are the root conftest's."""
    known = {
        "skeleton_db": _definition("skeleton_db", ("request",), module="conftest"),
        "clinic": _definition("clinic", ("skeleton_db",), module="conftest"),
        "monkeypatch": _definition("monkeypatch", (), module="_pytest.monkeypatch"),
        **definitions,
    }
    return SimpleNamespace(
        fixturenames=list(fixturenames),
        _fixtureinfo=SimpleNamespace(name2fixturedefs={name: [value] for name, value in known.items()}),
    )


def _names(item):
    return [name for name, _ in snapshots.eligible_chain(item)]


def test_clinic_and_the_plain_fixtures_built_only_on_it_form_the_chain():
    item = _item(
        ["monkeypatch", "chart", "ready", "clinic", "skeleton_db"],
        ready=_definition("ready", ("clinic",)),
        chart=_definition("chart", ("ready",)),
    )
    assert _names(item) == ["clinic", "ready", "chart"]


def test_a_fixture_with_another_argument_or_a_generator_ends_the_chain():
    with_monkeypatch = _item(
        ["ready", "clinic", "skeleton_db", "monkeypatch"], ready=_definition("ready", ("clinic", "monkeypatch"))
    )
    generator = _item(["ready", "clinic", "skeleton_db"], ready=_definition("ready", ("clinic",), generator=True))
    parametrized = _item(["ready", "clinic", "skeleton_db"], ready=_definition("ready", ("clinic",), params=[1, 2]))
    module_scope = _item(["ready", "clinic", "skeleton_db"], ready=_definition("ready", ("clinic",), scope="module"))
    for item in (with_monkeypatch, generator, parametrized, module_scope):
        assert _names(item) == ["clinic"]


def test_two_fixtures_on_the_same_link_end_the_chain():
    item = _item(
        ["ready", "client", "clinic", "skeleton_db"],
        ready=_definition("ready", ("clinic",)),
        client=_definition("client", ("clinic",)),
    )
    assert _names(item) == ["clinic"]


def test_a_fixture_set_up_before_a_link_keeps_it_from_the_snapshot():
    # The clock is frozen before the clinic: nothing of the clinic comes from a snapshot.
    before_clinic = _item(
        ["afternoon", "ready", "clinic", "skeleton_db"],
        afternoon=_definition("afternoon", ("monkeypatch",)),
        ready=_definition("ready", ("clinic",)),
    )
    assert _names(before_clinic) == []
    # Another fixture writes after the clinic and before ready: only the clinic.
    before_ready = _item(
        ["extra", "ready", "clinic", "skeleton_db"],
        extra=_definition("extra", ("clinic",), generator=True),
        ready=_definition("ready", ("clinic",)),
    )
    assert _names(before_ready) == ["clinic"]


def test_parameters_of_the_test_are_neutral():
    item = _item(
        ["value", "ready", "clinic", "skeleton_db"],
        value=_definition("get_direct_param_fixture_func", (), module="_pytest.fixtures"),
        ready=_definition("ready", ("clinic",)),
    )
    assert _names(item) == ["clinic", "ready"]


def test_a_neutral_name_from_a_test_module_is_not_neutral():
    item = _item(
        ["settings", "ready", "clinic", "skeleton_db"],
        settings=_definition("settings", ()),
        ready=_definition("ready", ("clinic",)),
    )
    assert _names(item) == []


def test_without_clinic_there_is_no_chain():
    assert _names(_item(["ready", "skeleton_db"], ready=_definition("ready", ("skeleton_db",)))) == []


def test_a_value_that_cannot_be_copied_turns_the_snapshot_off(monkeypatch):
    monkeypatch.setattr(snapshots, "_SNAPSHOTS", {})
    dumps = []
    plan = snapshots.Plan(
        definitions=(object(), object()),
        keys=(("clinic",), ("clinic", "ready")),
        dump=lambda: dumps.append(1) or "SQL",
    )
    clinic = SimpleNamespace(name="A")
    plan.record(0, clinic)
    plan.record(1, (clinic, (n for n in ())))
    assert snapshots._SNAPSHOTS[("clinic",)] == snapshots.Snapshot("SQL", (clinic,))
    assert snapshots._SNAPSHOTS[("clinic",)].values[0] is not clinic
    assert snapshots._SNAPSHOTS[("clinic", "ready")] is None
    assert dumps == [1]


def test_the_tests_of_a_snapshot_ask_for_the_same_template(monkeypatch):
    """The core's kit reuses the schema only for the template object it holds (#369): a snapshot is kept, never dumped again."""
    monkeypatch.setattr(snapshots, "_SNAPSHOTS", {})
    template = object()
    keys = (("clinic",),)
    first = snapshots.Plan(definitions=(object(),), keys=keys, dump=lambda: template)
    assert first.restore_template is None, "The first test starts from the migrated schema."
    first.record(0, SimpleNamespace(name="A"))

    for _ in range(2):
        seeded = snapshots._SNAPSHOTS[keys[0]].values
        later = snapshots.Plan(
            definitions=(object(),), keys=keys, dump=lambda: pytest.fail("dumped again"), seeded=seeded
        )
        assert later.restore_template is template


def test_turned_off_by_the_environment(monkeypatch):
    monkeypatch.setenv(snapshots.ENV, "0")
    item = _item(["ready", "clinic", "skeleton_db"], ready=_definition("ready", ("clinic",)))
    assert snapshots.plan(item, dump=lambda: None) is None


def test_the_test_gets_the_clinic_of_its_plan(request, clinic):
    plan = request.node.stash[snapshots._PLAN]
    assert plan.values[0] is clinic
    assert plan.keys[0][0].startswith("conftest:clinic:")
