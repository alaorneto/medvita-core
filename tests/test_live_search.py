"""Search fields of the suite (#351, #378, docs/interface.md): the core's, with the answer while typing.

- No routine template has a "Buscar" button beside a search box: the magnifier inside the box is the button.
- A list filter is the core's ``components/search-field.html`` in a ``POST`` form marked
  ``data-live-search="<region>"``, and the region is an element of the same template: the core's script
  sends the form as the person types and swaps that element for the one of the page that comes back.
- No app keeps its own search field or script (#378): the patient, ICD-10 and exam pickers are the core's
  ``LiveChoiceField`` and ``LiveMultipleChoiceField``.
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
    assert beside == [], "Use a lupa dentro do campo (components/search-field.html do núcleo)."


def test_every_list_filter_is_the_cores_and_names_a_region_of_its_page():
    seen = 0
    for path in templates():
        text = path.read_text("utf-8")
        for region in LIVE.findall(text):
            seen += 1
            assert re.search(rf'id="{region}"', text), (path.name, region)
            assert "skeleton/web/components/search-field.html" in text, path.name
    assert seen >= 6  # Records home, patients and the four lists of the finance app.


def test_the_live_forms_post():
    for path in templates():
        text = path.read_text("utf-8")
        for form in re.findall(r"<form\b[^>]*data-live-search[^>]*>", text):
            assert 'method="post"' in form, path.name


def test_no_app_keeps_its_own_search_field_or_script():
    own = [
        str(path.relative_to(ROOT))
        for app in APPS
        for path in (ROOT / app).rglob("*")
        if path.is_file()
        and path.suffix in {".html", ".js"}
        and ("_search_field" in path.name or path.name == "search.js" or "data-picker" in path.read_text("utf-8"))
    ]
    assert own == [], own
