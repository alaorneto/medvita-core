"""A number typed with its unit or prefix inside the control, an example and a mask (#350).

``UnitInput`` is the widget of every number the suite asks for with a format: the vital signs and
the measures of the chart, the lab values, the days of a return, the minutes of the agenda and the
reais of the finance. The other apps take it from ``service_api`` (it is shared UI, as
``clinic_page``), never from this module.

``MoneyField`` (#463) is the field of every amount in reais: it cleans what was typed to integer centavos.

What it draws: the ``<input>`` and, inside the same box, the unit after the number ("°C", "mmHg",
"min") or the prefix before it ("R$"). Neither is typed nor sent: the unit is text beside the field,
read by the screen reader as part of the field's description. The example of the format is the
placeholder; the help under the field says the format and the range.

What ``fields.js`` adds, and the page never needs (the server checks everything): a mask that only
lets in what fits (digits, one comma, the decimals of the field, the digits of its maximum) and
the check of the range when the field is left, with the same message the server gives.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

__all__ = ["MoneyField", "UnitInput", "range_hint", "range_message"]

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
        return gettext("Entre %(min)s e %(max)s%(unit)s.") % values
    if minimum is not None:
        return gettext("A partir de %(min)s%(unit)s.") % values
    if maximum is not None:
        return gettext("Até %(max)s%(unit)s.") % values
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


# The largest amount an amount field takes, in centavos (the bound of the finance service).
MAX_AMOUNT = 10**11
# "1.500" or "12.345.678": dots that group thousands, with no comma and no decimals (#154).
THOUSANDS = re.compile(r"\d{1,3}(?:\.\d{3})+")


class MoneyField(forms.CharField):
    """Reais typed the Brazilian way, cleaned to integer centavos.

    "1.500", "1.500,00", "1500" and "R$ 1.500,00" are all R$ 1.500,00: without a comma, dots
    that group thousands are thousands, and any other dot is the decimal point ("1.50" is
    R$ 1,50). ``min_amount`` and ``max_amount`` (centavos) bound it as the service does, so the
    page says what to type instead of the service's message.
    """

    def __init__(self, *args: Any, min_amount: int = 0, max_amount: int = MAX_AMOUNT, **kwargs: Any) -> None:
        kwargs.setdefault("max_length", 20)
        kwargs.setdefault("help_text", _("Em reais, como 1.250,00."))
        # #350: "R$" inside the box, the example, and a mask that groups the thousands as they are typed.
        kwargs.setdefault("widget", UnitInput(prefix="R$", mask="money", decimals=2, example="0,00", range_text=""))
        super().__init__(*args, **kwargs)
        self.min_amount = min_amount
        self.max_amount = max_amount

    @staticmethod
    def shown(amount: int) -> str:
        """Centavos as the field shows them and as a person types them: 125000 is "1.250,00"."""
        reais, cents = divmod(abs(amount), 100)
        return ("-" if amount < 0 else "") + f"{reais:,}".replace(",", ".") + f",{cents:02d}"

    def prepare_value(self, value: Any) -> Any:
        # An initial amount comes in centavos; what was typed comes back as it was typed.
        return self.shown(value) if type(value) is int else value

    def clean(self, value: Any) -> int | None:
        from skeleton.common.money import parse

        text = super().clean(value)
        if text in (None, ""):
            return None
        # "R$ 250,00" pasted from a page carries a non-breaking space since brl writes one (#122).
        text = str(text).strip().replace("R$", "").replace(" ", "").replace("\u00a0", "")
        if "," in text:
            text = text.replace(".", "").replace(",", ".")
        elif THOUSANDS.fullmatch(text.lstrip("-")):
            text = text.replace(".", "")
        try:
            amount = parse(text, "BRL")
        except ValidationError:
            raise ValidationError(_("Informe um valor em reais, como 1.250,00.")) from None
        if amount < 0:
            raise ValidationError(_("O valor não pode ser negativo."))
        if amount < self.min_amount:
            raise ValidationError(_("Informe um valor maior que zero."))
        if amount > self.max_amount:
            raise ValidationError(_("Informe até R$ 1.000.000.000,00."))
        return amount
