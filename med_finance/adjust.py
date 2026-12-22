"""The arithmetic of "Reajustar vários preços" (#463): integer cents and hundredths of a percent, no float."""

from __future__ import annotations


def adjusted(amount: int, percent_hundredths: int, step: int) -> int:
    """``amount`` (cents) raised by a percentage given in hundredths ("8,5%" is 850), to the nearest ``step`` cents.

    Halves go up. A price above zero never becomes free by the rounding: it stays at one step.
    """
    if step < 1:
        raise ValueError("step is at least one cent")
    scaled = amount * (10_000 + percent_hundredths)
    unit = 10_000 * step
    result = (2 * scaled + unit) // (2 * unit) * step
    return max(result, step) if scaled > 0 else 0
