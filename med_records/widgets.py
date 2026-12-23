"""Widgets of the records pages."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from django.forms.renderers import get_default_renderer
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe
from django.utils.translation import get_language

from skeleton.web.markdown_widget import MarkdownTextarea

# What changes from one field to the other, printed by the core's template as it is.
_HOLES = {"name": "mr-hole-name", "value": "mr-hole-value", "id": "mr-hole-id", "aria-describedby": "mr-hole-by"}
_SPLIT = re.compile("(" + "|".join(_HOLES.values()) + ")")


class ClinicalTextarea(MarkdownTextarea):
    """The core's Markdown field, its template rendered once per process for each set of attributes (#464).

    The draft of an encounter has a dozen of these fields, and the toolbar of each draws ten icons:
    a third of the time of the page's template. The core's template still draws everything; only the
    name, the id, the description and the text of the field, escaped as the template escapes them,
    go in afterwards. The text is never kept.
    """

    def render(self, name: str, value: Any, attrs: dict[str, Any] | None = None, renderer: Any = None) -> str:
        if self.images is not None or "image" in self.features:
            return super().render(name, value, attrs, renderer)
        widget = self.get_context(name, value, attrs)["widget"]
        found = {"name": widget["name"], "value": widget["value"]}
        kept = []
        for key, item in widget["attrs"].items():
            if key in ("id", "aria-describedby"):
                found[key], item = item, _HOLES[key]
            kept.append((key, item))
        parts = _parts(
            type(self), self.template_name, self.features, tuple(kept), bool(widget["value"]), get_language(), renderer
        )
        holes = {hole: str(conditional_escape(found[key])) for key, hole in _HOLES.items() if key in found}
        return mark_safe("".join(holes.get(part, part) for part in parts))  # noqa: S308 - the core's template and escaped values.


@lru_cache(maxsize=256)
def _parts(
    kind: type[ClinicalTextarea],
    template: str,
    features: tuple[str, ...],
    attrs: tuple[tuple[str, Any], ...],
    filled: bool,
    language: str | None,
    renderer: Any,
) -> tuple[str, ...]:
    """The rendered template cut at the holes; ``language`` is in the key because the labels are translated."""
    widget = kind(features=features)
    context = widget.get_context(_HOLES["name"], _HOLES["value"] if filled else None, dict(attrs))
    return tuple(_SPLIT.split((renderer or get_default_renderer()).render(template, context)))
