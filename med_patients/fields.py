"""A number typed with its unit or prefix inside the control, an example and a mask (#350).

``UnitInput`` is the widget of every number the suite asks for with a format: the vital signs and
the measures of the chart, the lab values, the days of a return, the minutes of the agenda and the
reais of the finance. The other apps take it from ``service_api`` (it is shared UI, as
``clinic_page``), never from this module.

What it draws: the ``<input>`` and, inside the same box, the unit after the number ("°C", "mmHg",
"min") or the prefix before it ("R$"). Neither is typed nor sent: the unit is text beside the field,
read by the screen reader as part of the field's description. The example of the format is the
placeholder; the help under the field says the format and the range.

What ``fields.js`` adds, and the page never needs (the server checks everything): a mask that only
lets in what fits (digits, one comma, the decimals of the field, the digits of its maximum) and
the check of the range when the field is left, with the same message the server gives.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django import forms
from django.utils.translation import gettext

__all__ = ["UnitInput", "range_hint", "range_message"]

MASKS = ("integer", "decimal", "money", "pressure")


def _shown(number: Any) -> str:
    """A bound as the page writes it: a comma for decimals ("0,3")."""
    return format(Decimal(str(number)).normalize(), "f").replace(".", ",")


def range_message(minimum: Any = None, maximum: Any = None, unit: str = "") -> str:
    """The refusal of a value out of range, as the section rules of the chart write it."""
    values = {
        "min": _shown(minimum) if minimum is not None else "",
        "max": _shown(maximum) if maximum is not None else "",
        "unit": f" {unit}" if unit else "",
    }
    if minimum is not None and maximum is not None:
        return gettext("Use um valor entre %(min)s e %(max)s%(unit)s.") % values
    if minimum is not None:
        return gettext("Use um valor a partir de %(min)s%(unit)s.") % values
    if maximum is not None:
        return gettext("Use um valor até %(max)s%(unit)s.") % values
    return ""


def range_hint(mask: str = "integer", decimals: int = 0, minimum: Any = None, maximum: Any = None) -> str:
    """The help under a number: how it is typed and between what ("Até 1 decimal, de 30 a 45.")."""
    if mask == "decimal" and decimals:
        kind = (
            gettext("Com vírgula, até 1 casa decimal")
            if decimals == 1
            else gettext("Com vírgula, até %(count)s casas decimais") % {"count": decimals}
        )
    else:
        kind = gettext("Só números")
    if minimum is not None and maximum is not None:
        return gettext("%(kind)s, de %(min)s a %(max)s.") % {
            "kind": kind,
            "min": _shown(minimum),
            "max": _shown(maximum),
        }
    return f"{kind}."


class UnitInput(forms.TextInput):
    """A text input with the unit (``unit``) or a prefix (``prefix``) inside its box, and a mask.

    ``mask``: ``integer`` (digits), ``decimal`` (digits, one comma, ``decimals`` places),
    ``money`` (reais: thousands grouped as typed, two places) or ``pressure`` (``120/80``).
    ``minimum`` and ``maximum`` give the digits the mask lets in and the range checked on leaving
    the field (``range_text`` is the message, the server's own; empty skips the check). ``example``
    is the placeholder.
    """

    template_name = "med_patients/widgets/unit_input.html"

    def __init__(
        self,
        attrs: dict[str, Any] | None = None,
        *,
        unit: str = "",
        prefix: str = "",
        mask: str = "integer",
        decimals: int = 0,
        minimum: Any = None,
        maximum: Any = None,
        example: str = "",
        range_text: str | None = None,
    ) -> None:
        if mask not in MASKS:
            raise ValueError(f"UnitInput: unknown mask {mask!r}.")
        self.unit = unit
        self.prefix = prefix
        self.mask = mask
        self.decimals = decimals if mask in ("decimal", "money") else 0
        self.minimum = minimum
        self.maximum = maximum
        self.range_text = range_message(minimum, maximum, unit) if range_text is None else range_text
        defaults: dict[str, Any] = {
            "inputmode": "numeric" if mask in ("integer", "pressure") else "decimal",
            "autocomplete": "off",
            "spellcheck": "false",
        }
        if example:
            defaults["placeholder"] = example
        super().__init__({**defaults, **(attrs or {})})

    def __deepcopy__(self, memo: dict[int, Any]) -> UnitInput:
        copy = super().__deepcopy__(memo)
        for name in ("unit", "prefix", "mask", "decimals", "minimum", "maximum", "range_text"):
            setattr(copy, name, getattr(self, name))
        return copy

    def get_context(self, name: str, value: Any, attrs: dict[str, Any] | None) -> dict[str, Any]:
        context = super().get_context(name, value, attrs)
        widget = context["widget"]
        widget_attrs = widget["attrs"]
        widget_attrs["data-unit-mask"] = self.mask
        if self.decimals:
            widget_attrs["data-decimals"] = str(self.decimals)
        if self.minimum is not None:
            widget_attrs["data-min"] = format(Decimal(str(self.minimum)).normalize(), "f")
        if self.maximum is not None:
            widget_attrs["data-max"] = format(Decimal(str(self.maximum)).normalize(), "f")
        if self.range_text:
            widget_attrs["data-range-message"] = self.range_text
        widget["unit"] = str(self.unit)
        widget["prefix"] = str(self.prefix)
        identifier = widget_attrs.get("id")
        if identifier and (self.unit or self.prefix):
            # The unit is part of what the field says: the screen reader reads it with the field.
            widget["affix_id"] = f"{identifier}_unit"
            described = widget_attrs.get("aria-describedby", "")
            widget_attrs["aria-describedby"] = f"{widget['affix_id']} {described}".strip()
        return context
