"""Search fields of the suite (#351, docs/interface.md): the magnifier inside the box, the answer while typing.

- No routine template has a "Buscar" button beside a search box: the magnifier inside the box is the button.
- Every form that searches while typing (``data-live-search="<region>"``) names a region of the same
  template, marked ``data-live-region``, which the script swaps for the one of the page that comes back.
- The shared field (``med_patients/_search_field.html``) sends by POST with its own button, so the page
  answers without the script, and keeps the term out of every link.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
LIVE = re.compile(r'data-live-search="([\w-]+)"')
BUTTON_BESIDE = re.compile(r'\{% med_action_icon "search" "size-4" %\}\{% translate "Buscar')


def templates():
    for app in APPS:
        yield from sorted((ROOT / app / "templates").rglob("*.html"))


def test_no_search_box_has_a_button_beside_it():
    beside = [str(path.relative_to(ROOT)) for path in templates() if BUTTON_BESIDE.search(path.read_text("utf-8"))]
    assert beside == [], "Use a lupa dentro do campo (_search_field.html ou .search-field)."


def test_every_live_search_names_a_region_of_its_page():
    seen = 0
    for path in templates():
        text = path.read_text("utf-8")
        for region in LIVE.findall(text):
            seen += 1
            assert re.search(rf'id="{region}" data-live-region', text), (path.name, region)
            assert "med_patients/_search_field.html" in text, path.name
    assert seen >= 9  # Records home, patients, booking, waitlist and the five pages of the finance app.


def test_the_shared_field_posts_with_its_own_button_and_loads_the_optional_script():
    field = (ROOT / "med_patients/templates/med_patients/_search_field.html").read_text("utf-8")
    assert 'class="search-field-submit"' in field and 'type="search"' in field
    assert 'type="module"' in field and "med_patients/search.js" in field
    script = (ROOT / "med_patients/static/med_patients/search.js").read_text("utf-8")
    assert 'method: "POST"' in script and "history.pushState" not in script and "location.search" not in script


def test_the_live_forms_post():
    for path in templates():
        text = path.read_text("utf-8")
        for form in re.findall(r"<form\b[^>]*data-live-search[^>]*>", text):
            assert 'method="post"' in form, path.name
