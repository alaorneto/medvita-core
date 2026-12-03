"""Core libraries have no user-facing screens (#245, #247): no app reverses or links library routes.

No database: scans Python modules and HTML templates of the four suite apps for ``reverse`` or
``{% url %}`` targeting ``skeleton_calendar:*``, ``skeleton_calendar_me:*`` or ``skeleton_ledger:*``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
NAMESPACES = ("skeleton_calendar", "skeleton_calendar_me", "skeleton_ledger")
LIBRARY_ROUTE = re.compile(
    r"""(?:reverse\(\s*(?:f|r)?["']|\{%\s*url\s+["']|["'])(skeleton_calendar(?:_me)?|skeleton_ledger):[A-Za-z0-9_.-]+"""
)


def find_library_routes(text: str) -> list[str]:
    """Return every reference to a core library URL namespace found in ``text``."""
    return [match.group(0) for match in LIBRARY_ROUTE.finditer(text)]


def app_files() -> list[Path]:
    found: list[Path] = []
    for app in APPS:
        for path in sorted((ROOT / app).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or "migrations" in path.parts:
                continue
            if path.suffix in {".py", ".html"}:
                found.append(path)
    return found


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


@pytest.mark.parametrize("path", app_files(), ids=relative)
def test_apps_never_reverse_or_link_core_library_routes(path: Path):
    hits = find_library_routes(path.read_text(encoding="utf-8"))
    assert hits == [], f"{relative(path)} references core library route(s): {hits}"


def test_scanner_catches_library_route_references():
    assert find_library_routes('reverse("skeleton_ledger:entries", args=(org,))') != []
    assert find_library_routes("reverse('skeleton_calendar:home', args=(org,))") != []
    assert find_library_routes('reverse("skeleton_calendar_me:feed-token")') != []
    assert find_library_routes("{% url 'skeleton_ledger:home' organization_id %}") != []
    assert find_library_routes('{% url "skeleton_calendar:calendar-ics" organization_id cid %}') != []
    assert find_library_routes('reverse("med_scheduling:calendar-ics", args=(org, cid))') == []
    assert find_library_routes("{% url 'med_finance:accounting_entries' organization_id %}") == []
