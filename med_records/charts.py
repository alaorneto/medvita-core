"""Charts drawn on the server (#189): the geometry of a line chart over dates with a shaded band.

The first chart of the suite, kept generic: a value axis, a date axis, the reference band and the
points. ``line_chart`` turns the points into coordinates of a fixed ``viewBox``;
``med_records/_line_chart.html`` draws them as SVG with the classes of the app's CSS (no ``style=``,
no colour in the markup, no script), so the chart follows the light and dark themes through the
core's tokens and works without JavaScript. The caller gives every text already formatted (dates,
values) and says which point is out of its band; the page puts a table with the same values next
to the chart.

Nothing here touches the database or the request. Values are ``Decimal``; floats are only the
coordinates of the drawing, rounded to a tenth of a unit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

WIDTH = 640
HEIGHT = 280
MARGIN_LEFT = 64
MARGIN_RIGHT = 32
MARGIN_TOP = 16
MARGIN_BOTTOM = 40
# Room between the plot's edges and the first and last points, so a dot never sits on an axis.
INSET = 16
# The least distance between two date labels of the axis; closer ones are left out (the first and
# the last always stay).
LABEL_GAP = 84
TICKS = 4
DOT_RADIUS = 5
STEP_FACTORS = (Decimal(1), Decimal(2), Decimal("2.5"), Decimal(5), Decimal(10))


@dataclass(frozen=True, slots=True)
class ChartPoint:
    """One value at a date; ``low`` and ``high`` are the band at that point (``None``: open)."""

    at: date
    value: Decimal
    date_label: str
    value_label: str
    low: Decimal | None = None
    high: Decimal | None = None
    out: bool = False


@dataclass(frozen=True, slots=True)
class Tick:
    """A label of an axis at ``position`` (``y`` on the value axis, ``x`` on the date axis)."""

    position: float
    label: str


@dataclass(frozen=True, slots=True)
class Band:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class Dot:
    """A point as drawn; ``label`` is its accessible text (date and value)."""

    x: float
    y: float
    label: str
    out: bool

    @property
    def corner_x(self) -> float:
        """The left edge of the square that marks a point out of its band."""
        return _coordinate(self.x - DOT_RADIUS)

    @property
    def corner_y(self) -> float:
        return _coordinate(self.y - DOT_RADIUS)


@dataclass(frozen=True, slots=True)
class LineChart:
    """What the template draws: the plot area (``left``, ``top``, ``right``, ``bottom``) inside the ``viewBox``."""

    width: int
    height: int
    left: float
    top: float
    right: float
    bottom: float
    y_ticks: tuple[Tick, ...]
    x_ticks: tuple[Tick, ...]
    bands: tuple[Band, ...]
    line: str
    dots: tuple[Dot, ...]

    @property
    def value_label_x(self) -> float:
        """Where the labels of the value axis end, left of the plot."""
        return _coordinate(self.left - 8)

    @property
    def date_label_y(self) -> float:
        """The baseline of the labels of the date axis, under the plot."""
        return _coordinate(self.bottom + 20)

    @property
    def tick_end(self) -> float:
        return _coordinate(self.bottom + 4)


def _coordinate(value: float) -> float:
    return round(value, 1)


def _decimal_label(value: Decimal) -> str:
    """A tick of the value axis as the page writes numbers: comma, no trailing zeros."""
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return ("0" if text in {"-0", ""} else text).replace(".", ",")


def _step(span: Decimal) -> Decimal:
    """A round step (1, 2, 2.5 or 5 times a power of ten) that cuts ``span`` in about ``TICKS`` parts."""
    raw = span / TICKS
    base = Decimal(1).scaleb(raw.adjusted())
    return next(base * factor for factor in STEP_FACTORS if base * factor >= raw)


def _domain(points: Sequence[ChartPoint]) -> tuple[Decimal, Decimal, Decimal]:
    """``(lower, upper, step)`` of the value axis: every value and every closed limit of the band fit."""
    found = [point.value for point in points]
    found += [limit for point in points for limit in (point.low, point.high) if limit is not None]
    low, high = min(found), max(found)
    if low == high:
        pad = abs(low) / 10 or Decimal(1)
        low, high = low - pad, high + pad
    step = _step(high - low)
    lower = (low / step).to_integral_value(rounding=ROUND_FLOOR) * step
    upper = (high / step).to_integral_value(rounding=ROUND_CEILING) * step
    if lower == upper:
        upper = lower + step
    return lower, upper, step


def _x_ticks(dots: Sequence[tuple[float, str]]) -> tuple[Tick, ...]:
    """One label per date, left to right, leaving out those too close to the one before; the last always stays."""
    kept: list[Tick] = []
    for index, (x, label) in enumerate(dots):
        if kept and kept[-1].label == label:
            continue
        last = index == len(dots) - 1
        if kept and x - kept[-1].position < LABEL_GAP:
            if not last:
                continue
            if len(kept) > 1:
                kept.pop()
        kept.append(Tick(x, label))
    return tuple(kept)


def _bands(placed: Sequence[tuple[float, ChartPoint]], y_of, left: float, right: float, top: float, bottom: float):
    """The band of each point, from halfway to the point before to halfway to the next, joined while it is the same."""
    bands: list[tuple[float, float, Decimal | None, Decimal | None]] = []
    for index, (x, point) in enumerate(placed):
        if point.low is None and point.high is None:
            continue
        start = left if index == 0 else (placed[index - 1][0] + x) / 2
        end = right if index == len(placed) - 1 else (x + placed[index + 1][0]) / 2
        if bands and bands[-1][2:] == (point.low, point.high) and abs(bands[-1][1] - start) < 0.05:
            bands[-1] = (bands[-1][0], end, point.low, point.high)
        else:
            bands.append((start, end, point.low, point.high))
    shaded = []
    for start, end, low, high in bands:
        y_top = top if high is None else y_of(high)
        y_bottom = bottom if low is None else y_of(low)
        shaded.append(
            Band(_coordinate(start), _coordinate(y_top), _coordinate(end - start), _coordinate(y_bottom - y_top))
        )
    return tuple(shaded)


def line_chart(points: Sequence[ChartPoint], *, width: int = WIDTH, height: int = HEIGHT) -> LineChart:
    """The geometry of ``points`` (at least one), drawn in date order; dates far apart stay far apart.

    The value axis starts and ends on round numbers that hold every value and every closed limit of
    the band; one date (or one point) sits in the middle of the plot.
    """
    if not points:
        raise ValueError("A chart needs at least one point.")
    ordered = sorted(points, key=lambda point: point.at)
    left, right = float(MARGIN_LEFT), float(width - MARGIN_RIGHT)
    top, bottom = float(MARGIN_TOP), float(height - MARGIN_BOTTOM)
    lower, upper, step = _domain(ordered)

    def y_of(value: Decimal) -> float:
        return bottom - float((value - lower) / (upper - lower)) * (bottom - top)

    first, last = ordered[0].at, ordered[-1].at
    days = (last - first).days
    span = right - left - 2 * INSET

    def x_of(at: date) -> float:
        if not days:
            return (left + right) / 2
        return left + INSET + span * (at - first).days / days

    placed = [(x_of(point.at), point) for point in ordered]
    y_ticks = []
    tick = lower
    while tick <= upper:
        y_ticks.append(Tick(_coordinate(y_of(tick)), _decimal_label(tick)))
        tick += step
    dots = tuple(
        Dot(_coordinate(x), _coordinate(y_of(point.value)), f"{point.date_label}: {point.value_label}", point.out)
        for x, point in placed
    )
    line = ""
    if len(dots) > 1:
        line = "M " + " L ".join(f"{dot.x} {dot.y}" for dot in dots)
    return LineChart(
        width=width,
        height=height,
        left=left,
        top=top,
        right=right,
        bottom=bottom,
        y_ticks=tuple(y_ticks),
        x_ticks=_x_ticks([(_coordinate(x), point.date_label) for x, point in placed]),
        bands=_bands(placed, y_of, left, right, top, bottom),
        line=line,
        dots=dots,
    )
