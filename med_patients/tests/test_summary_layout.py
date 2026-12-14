"""The panels of the "Resumo" tab side by side end at the same height (#275, #373).

The grid of ``.patient-summary`` stretches each panel to the height of its row. A rule for the grid, at any
width, that aligns the panels otherwise (``start``, ``center``…) gives each one the height of its own content
again: that is how the wide two-column layout brought the uneven cards back (#373).
"""

import re
from pathlib import Path

CSS = Path(__file__).resolve().parents[1] / "static" / "med_patients" / "med_patients.css"
COMMENT = re.compile(r"/\*.*?\*/", re.S)
RULE = re.compile(r"(?P<selectors>[^{}]+)\{(?P<body>[^{}]*)\}")
ALIGN_ITEMS = re.compile(r"(?:^|;)\s*align-items\s*:\s*(?P<value>[^;]+)")


def summary_grid_alignments(css: str) -> list[str]:
    """The ``align-items`` of every rule that targets the grid itself, media queries included."""
    found = []
    for rule in RULE.finditer(COMMENT.sub("", css)):
        selectors = [selector.strip() for selector in rule["selectors"].split(",")]
        if ".patient-summary" in selectors:
            found += [match["value"].strip() for match in ALIGN_ITEMS.finditer(rule["body"])]
    return found


def test_the_summary_panels_of_a_row_stretch_at_every_width():
    alignments = summary_grid_alignments(CSS.read_text(encoding="utf-8"))
    assert alignments, "the summary grid must declare how its panels align"
    assert set(alignments) == {"stretch"}


def test_a_rule_that_aligns_the_panels_to_the_top_is_caught():
    css = (
        ".patient-summary { display: grid; align-items: stretch; }\n"
        "@media (min-width: 64rem) { .patient-summary { grid-template-columns: 2fr 1fr; align-items: start; } }"
    )
    assert summary_grid_alignments(css) == ["stretch", "start"]
