"""The reading of an encounter's stored sections (#349), shared by its page and its PDF (#402).

Each filled field becomes a label, a value and a width, in the editor's order; a section with nothing
registered is marked empty, so the page and the PDF leave it out.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from django.utils.translation import gettext

from . import forms as record_forms
from .extension import SECTION_TYPES
from .sections import derived_rows, shown_decimal


def section_rows(section: Any) -> list[dict[str, Any]]:
    """Label, value and width of each filled field of a stored section, by the version it was saved with.

    The reading keeps the editor's order and widths (#162), but only what was registered (#349): a
    field left empty is not shown, and the rows are packed again so each one still fills the grid.
    """
    kind = SECTION_TYPES.get(section.section_type, section.type_version)
    data = json.loads(section.data_json)
    layout = list(record_forms.SECTION_LAYOUTS.get(kind.code, ())) if kind else []
    spans = dict(layout)
    # In the order of the editor's grid, so each row of the reading is the row of the card.
    order = {name: index for index, (name, _span) in enumerate(layout)}
    pressure = bool(kind) and record_forms.pressure_pair(kind)
    if pressure:
        # #350: the two numbers of the pressure read where the editor asks them, as one value.
        for name in record_forms.PRESSURE_PARTS:
            order[name] = order.get(record_forms.PRESSURE, len(order))
    rows = []
    for field in sorted(kind.fields if kind else (), key=lambda item: order.get(item.name, len(order))):
        span = spans.get(field.name, 12)
        if pressure and field.name in record_forms.PRESSURE_PARTS:
            if field.name == "systolic" and ("systolic" in data or "diastolic" in data):
                value = record_forms.pressure_text(data.get("systolic", "—"), data.get("diastolic", "—"))
                span = spans.get(record_forms.PRESSURE, 6)
                rows.append(
                    {
                        "label": gettext("Pressão arterial"),
                        "value": f"{value}\u00a0mmHg",
                        "kind": "pressure",
                        "span": span,
                    }
                )
            continue
        if field.name not in data:
            continue  # #349: the reading shows only what was registered.
        value = data[field.name]
        if field.kind == "icd10_list":
            value = "; ".join(
                f"{item['code']} {item['description']}".strip()
                + (" (" + gettext("principal") + ")" if item["primary"] else "")
                for item in value
            )
        elif field.kind == "boolean":
            value = gettext("Sim") if value else gettext("Não")
        elif field.kind == "choice":
            value = str(dict(field.choices).get(value, value))
        else:
            if field.kind == "decimal":
                value = shown_decimal(value)  # Stored with a dot, read with a comma, as it is typed (#200).
            if field.unit:
                value = f"{value} {field.unit}"  # The unit never wraps away from its number.
        # A date stays in ISO: the template shows it with |moment.
        rows.append({"label": field.label, "value": value, "kind": field.kind, "span": span})
    return packed(rows) + [{**row, "span": 12} for row in derived_rows(section.section_type, data)]


def section_lines(section: Any) -> tuple[str, list[tuple[str, str]]]:
    """The section's label and its rows in plain text, for the apps that read it (#457)."""
    kind = SECTION_TYPES.get(section.section_type, section.type_version)
    if kind is None:
        data = json.loads(section.data_json or "{}")
        rows = data.items() if isinstance(data, dict) else ()
        return section.section_type, [
            (name, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
            for name, value in rows
            if value not in (None, "", [], {})
        ]
    lines = []
    for row in section_rows(section):
        value = str(row["value"])
        if row.get("kind") == "date":
            value = date.fromisoformat(value).strftime("%d/%m/%Y")
        lines.append((str(row["label"]), value.replace("\u00a0", " ")))
    return str(kind.label), lines


def packed(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows on the 12-column grid again, once the empty fields left (#349).

    Each field keeps its width and its order; a field that no longer fits goes to the next line, and
    the room left at the end of a line goes to the line's last field, so no line ends in a gap.
    """
    line: list[dict[str, Any]] = []
    used = 0
    for row in rows:
        if line and used + row["span"] > 12:
            line[-1]["span"] += 12 - used
            line, used = [], 0
        line.append(row)
        used += row["span"]
    if line:
        line[-1]["span"] += 12 - used
    return rows


def sections(info: Any) -> list[dict[str, Any]]:
    result = []
    for section in info.sections:
        kind = SECTION_TYPES.get(section.section_type, section.type_version)
        rows = section_rows(section)
        result.append(
            {
                "section": section,
                "label": kind.label if kind else section.section_type,
                "rows": rows,
                # #349: a section with nothing registered stays in the encounter, out of the reading.
                "empty": not rows and not (section.text or "").strip(),
            }
        )
    return result
