"""Page templates and their reference screens in the Medvita design library (#455)."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "design" / "telas"
EXTENDS = re.compile(r"""{%\s*extends\s+['"]([^'"]+)['"]\s*%}""")


def screens(product):
    for path in sorted((DESIGN / product).glob("*.jsonl")):
        header, *rows = path.read_text(encoding="utf-8").splitlines()
        assert json.loads(header)["page"].startswith("Telas · "), path
        for row in rows:
            yield json.loads(row)


def test_every_core_page_has_a_reference_screen():
    # A shared layout (for example setup_step.html) is drawn through the pages that extend it.
    pages, layouts = set(), set()
    for folder in ROOT.glob("med_*/templates"):
        for template in folder.rglob("*.html"):
            if base := EXTENDS.search(template.read_text(encoding="utf-8")):
                pages.add(template.relative_to(folder).as_posix())
                layouts.add(base[1])
    assert pages - layouts
    assert not (pages - layouts - {screen["t"] for screen in screens("core")})


def test_screen_names_are_unique_and_include_the_template_reference():
    for product in ("core", "business", "nutri"):
        names = set()
        for screen in screens(product):
            name = screen["name"]
            assert screen["t"] in name, name
            assert name not in names, (product, name)
            names.add(name)
        assert names, product
