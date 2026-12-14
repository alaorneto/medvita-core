"""Fixtures shared by every test of the repository (the four apps and tests/).

``skeleton_db`` is the isolated PostgreSQL database of the core kit (``skeleton.testing.database``)
with two additions the distributed fixture does not have:

- each pytest-xdist worker uses a database of its own (``<base>_gwN_skeleton_test``), so the suite
  runs in parallel (``-n``);
- schema ``skeleton`` is migrated only when the code that shapes it changed: the ``pg_dump`` of
  the migrated schema is kept between runs in ``var/test-template-cache`` by the core's test kit
  (``skeleton.testing.schema``, #369), and one worker builds it while the others wait. Before each
  test the kit deletes the rows the previous test wrote and checks the schema against the
  template, or recreates the schema from it. Without ``pg_dump`` (or with
  ``MED_TEST_SCHEMA_TEMPLATE=0``) every test migrates, exactly as the core fixture does;
  ``SKELETON_TEST_TEMPLATE_CACHE=0`` turns the cache off and ``SKELETON_TEST_SCHEMA_REUSE=0`` the
  reuse;
- a test that asks for ``clinic`` (and the plain fixtures built only on it, such as ``ready``)
  starts from a snapshot of the database right after them, when the worker already has one
  (``tests/snapshots.py``; ``MED_TEST_SNAPSHOTS=0`` turns it off). A snapshot is one more template
  of the kit: tests that start from the same one reuse the schema between them;
- ``--shard I/N`` keeps one of N slices of the test files, for parallel CI jobs (``tests/shards.py``).

The barriers are the core's: ``disposable_database_pair()`` refuses a database that is not a
disposable ``*_skeleton_test`` one, migrations run as ``skeleton_owner`` and every assertion runs as
``skeleton_runtime``. Nothing here creates a database or a role.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

RUNTIME_ENV = "TEST_DATABASE_URL"
OWNER_ENV = "TEST_MIGRATION_DATABASE_URL"
SELECTED_ENV = "SKELETON_TEST_WORKER_DATABASE_SELECTED"
SUFFIX = "_skeleton_test"
PG_DUMP_ENV = "SKELETON_TEST_PG_DUMP"
TEMPLATE_ENV = "MED_TEST_SCHEMA_TEMPLATE"
ROOT = Path(__file__).resolve().parent
# What shapes the migrated schema, besides the installed core: the four apps, the apps of the
# tests and this file. Broad on purpose: an edit costs one migrate, a missed input a wrong schema.
CACHE_SOURCES = ("med_patients", "med_scheduling", "med_records", "med_finance", "tests/apps", "conftest.py")
_WORKER = re.compile(r"gw(0|[1-9][0-9]{0,2})")
_RESTRICT = re.compile(r"^\\(un)?restrict [A-Za-z0-9]+$")
_CREATE_SCHEMA = "CREATE SCHEMA skeleton;"
# A newer pg_dump than the server writes settings the server does not know; they only tune the restore.
_NEWER_CLIENT_SETTINGS = ("SET transaction_timeout = 0;",)


def _worker_url(url: str, worker: str) -> str:
    parts = urlsplit(url)
    database = parts.path[1:]
    if not database.endswith(SUFFIX) or database == SUFFIX:
        raise RuntimeError(f"The test database name must end with {SUFFIX}.")
    return parts._replace(path=f"/{database[: -len(SUFFIX)]}_{worker}{SUFFIX}").geturl()


def _select_worker_database() -> None:
    """Point this pytest-xdist worker at its own database (gw3 -> <base>_gw3_skeleton_test)."""
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if not worker or os.environ.get(SELECTED_ENV) == worker:
        return
    if not _WORKER.fullmatch(worker):
        raise RuntimeError(f"Unexpected parallel worker id {worker!r}.")
    for name in (RUNTIME_ENV, OWNER_ENV):
        if os.environ.get(name):
            os.environ[name] = _worker_url(os.environ[name], worker)
    os.environ[SELECTED_ENV] = worker


_select_worker_database()
# The reference tables (#353) are not loaded by the migration of the test schema: the tests start from empty
# tables and load what they need, as test_reference_data does.
os.environ.setdefault("MED_RECORDS_REFERENCE_DATA", "off")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--shard",
        metavar="I/N",
        default=None,
        help="Run only slice I of N of the test files, balanced by cost (tests/shards.py); the N slices are the suite.",
    )


def pytest_configure(config: pytest.Config) -> None:
    from skeleton.testing.schema import register_schema_summary
    from tests import shards, snapshots

    # The run ends with one line of how its schemas were built: migrated, cached, recreated, reused.
    register_schema_summary(config.pluginmanager)
    if config.getoption("shard"):
        try:
            shards.parse(config.getoption("shard"))
        except ValueError as exc:
            raise pytest.UsageError(str(exc)) from exc
    snapshots.register(config.pluginmanager)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """--shard I/N: keep the files of one slice; the other slices run the rest, none is skipped."""
    from tests import shards

    if not config.getoption("shard"):
        return
    index, total = shards.parse(config.getoption("shard"))
    costs = [
        (item.nodeid, shards.DATABASE_COST if "skeleton_db" in getattr(item, "fixturenames", ()) else 1)
        for item in items
    ]
    keep = shards.select(costs, index, total)
    deselected = [item for item in items if item.nodeid not in keep]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [item for item in items if item.nodeid in keep]


def _postgres_config(dsn: str) -> dict[str, Any]:
    import environ

    config: dict[str, Any] = environ.Env.db_url_config(dsn)
    config["OPTIONS"] = {"options": "-c search_path=skeleton,public"}
    return config


def _configure(config: dict[str, Any]) -> None:
    from django.conf import settings
    from django.db import connections
    from django.db.utils import ConnectionHandler

    connections.close_all()
    normalized = ConnectionHandler({"default": config}).settings["default"]
    settings.DATABASES["default"] = normalized
    connections.databases["default"] = normalized
    connections["default"].settings_dict = normalized


def _migrate(pair: Any) -> None:
    from django.contrib.contenttypes.models import ContentType
    from django.core.management import call_command
    from django.db import connections

    from skeleton.testing.database import SCHEMA_STATS, reset_schema

    reset_schema(pair)
    _configure(_postgres_config(pair.owner))
    call_command("migrate", verbosity=0, interactive=False)
    connections.close_all()
    ContentType.objects.clear_cache()
    SCHEMA_STATS["migrate"] += 1


def _pg_dump() -> str | None:
    return shutil.which(os.environ.get(PG_DUMP_ENV, "pg_dump"))


def _dump(pair: Any) -> str | None:
    """Plain SQL of the migrated schema skeleton, or None when pg_dump is not available."""
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    executable = _pg_dump()
    if executable is None:
        return None
    params = conninfo_to_dict(pair.owner)
    password = params.pop("password", None)
    environment = {key: value for key, value in os.environ.items() if key != "PGPASSWORD"}
    if password is not None:
        environment["PGPASSWORD"] = password
    argv = [
        executable,
        "--dbname",
        make_conninfo(**params),
        "--schema=skeleton",
        "--format=plain",
        "--column-inserts",
        "--rows-per-insert=500",
        "--no-password",
    ]
    result = subprocess.run(argv, env=environment, capture_output=True, text=True, encoding="utf-8", check=False)  # noqa: S603
    if result.returncode != 0:
        warnings.warn(f"pg_dump failed, every test migrates: {result.stderr.strip()[:200]}", stacklevel=1)
        return None
    lines = [
        line for line in result.stdout.splitlines() if not _RESTRICT.match(line) and line not in _NEWER_CLIENT_SETTINGS
    ]
    if any(line.startswith("\\") for line in lines) or lines.count(_CREATE_SCHEMA) != 1:
        warnings.warn("Unexpected pg_dump output, every test migrates.", stacklevel=1)
        return None
    lines.remove(_CREATE_SCHEMA)
    return "\n".join(lines) + "\n"


def _template(pair: Any) -> Any:
    """The schema as it is now, as a template of the core's kit, or None when it cannot be dumped."""
    from skeleton.testing.database import SchemaTemplate, schema_fingerprint

    sql = _dump(pair)
    return SchemaTemplate(sql=sql, fingerprint=schema_fingerprint(pair)) if sql is not None else None


class _NoTemplate(Exception):
    """pg_dump failed: every test migrates."""


def _pair() -> Any:
    from skeleton.testing.database import disposable_database_pair

    try:
        return disposable_database_pair()
    except RuntimeError as exc:
        raise pytest.UsageError(str(exc)) from exc


@pytest.fixture(scope="session")
def _schema_template(django_db_blocker: Any) -> Any:
    """The template of the migrated schema: from the cache of a previous run, or migrated and dumped.

    One worker builds it while the others wait and read it (the core's kit, #369). None (every
    test migrates) without ``pg_dump``, when it fails or with ``MED_TEST_SCHEMA_TEMPLATE=0``.
    """
    from skeleton.testing.database import SCHEMA_STATS, template_enabled
    from skeleton.testing.schema import cached_schema_template, template_cache_dir

    if os.environ.get(TEMPLATE_ENV, "1") == "0" or not template_enabled() or _pg_dump() is None:
        return None

    def build() -> Any:
        _migrate(pair)
        template = _template(pair)
        if template is None:
            raise _NoTemplate
        return template

    with django_db_blocker.unblock():
        pair = _pair()
        try:
            template, cached = cached_schema_template(
                pair,
                template_cache_dir(ROOT / "var" / "test-template-cache"),
                build=build,
                sources=[ROOT / source for source in CACHE_SOURCES],
                root=ROOT,
            )
        except _NoTemplate:
            return None
    if cached:
        SCHEMA_STATS["cached"] += 1
    return template


@pytest.fixture
def skeleton_db(
    _schema_template: Any, tmp_path: Path, django_db_blocker: Any, request: pytest.FixtureRequest
) -> Iterator[None]:
    """Per-test database: schema skeleton as freshly migrated, assertions as skeleton_runtime.

    With a template, the schema starts from the deepest snapshot of the test's ``clinic`` chain
    already kept by this worker (``tests/snapshots.py``), or from the migrated schema: the core's
    kit deletes the rows the previous test wrote when it started from the same one, and recreates
    the schema otherwise (``template_schema``).
    """
    from django.contrib.contenttypes.models import ContentType
    from django.db import connections
    from django.test import override_settings

    from skeleton.testing.database import SCHEMA_STATS
    from skeleton.testing.schema import template_schema
    from tests import snapshots

    original = connections["default"].settings_dict.copy()
    with django_db_blocker.unblock():
        pair = _pair()
        if _schema_template is None:
            _migrate(pair)
        else:
            plan = snapshots.plan(request.node, lambda: _template(pair))
            connections.close_all()
            SCHEMA_STATS[template_schema(pair, (plan and plan.restore_template) or _schema_template)] += 1
            ContentType.objects.clear_cache()
        _configure(_postgres_config(pair.runtime))
        try:
            # A locmem cache per test: never share a configured cache or rate limits between tests.
            with override_settings(
                CACHES={
                    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": str(tmp_path)}
                }
            ):
                yield
        finally:
            snapshots.forget(request.node)
            connections.close_all()
            _configure(original)


@pytest.fixture
def clinic(skeleton_db: None) -> Any:
    """Organizations A and B with the suite apps active and admin, reception, doctor and finance in each.

    Each organization has the groups of the suite's access profiles (#181), with the people in them:
    Recepção (reception), Profissional de saúde and Médico (doctor), Financeiro (finance) and
    Administrador da clínica (admin). No container exists: each app creates its own through its
    setup service.
    """
    from tests.support import build_clinic

    return build_clinic()


@pytest.fixture
def native_clients(clinic: Any, settings: Any) -> Any:
    """Access tokens of a native client of the core's OIDC provider for the clinic's people (#61).

    ``native_clients.client(clinic.a.doctor)`` is a ``Client`` that authenticates only by the access
    token, like the Medvita Desktop; ``scope=`` asks for core scopes and ``register(scopes=...)``
    limits the client to them, as the operator does with ``native_client register --scope``.
    """
    from tests.support import NativeClients, oidc_signing_key

    settings.IDP_OIDC_PRIVATE_KEY = oidc_signing_key()
    return NativeClients()
