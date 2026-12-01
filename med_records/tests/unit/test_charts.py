"""The line chart drawn on the server (#189): geometry and SVG for 1, 2 and 20 points (no database)."""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.template.loader import render_to_string

from ...charts import HEIGHT, INSET, LABEL_GAP, MARGIN_BOTTOM, MARGIN_LEFT, MARGIN_RIGHT, WIDTH, ChartPoint, line_chart
from ...labs import trend

START = date(2026, 1, 5)
LEFT, RIGHT, BOTTOM = MARGIN_LEFT, WIDTH - MARGIN_RIGHT, HEIGHT - MARGIN_BOTTOM


def point(day, value, low="15", high="150", out=False):
    at = START + timedelta(days=day)
    return ChartPoint(
        at=at,
        value=Decimal(value),
        date_label=f"{at:%d/%m/%Y}",
        value_label=f"{value} ng/mL",
        low=Decimal(low) if low else None,
        high=Decimal(high) if high else None,
        out=out,
    )


def svg(chart, title="Evolução de Ferritina", description="Três resultados."):
    return render_to_string(
        "med_records/_line_chart.html",
        {"line": chart, "chart_key": "lab-chart", "chart_title": title, "chart_description": description},
    )


def numbers(markup, attribute):
    return [float(value) for value in re.findall(rf'{attribute}="(-?[0-9.]+)"', markup)]


def test_one_point_sits_in_the_middle_under_a_band_across_the_plot():
    chart = line_chart([point(0, "10.5", out=True)])
    (dot,) = chart.dots
    assert dot.x == (LEFT + RIGHT) / 2 and dot.out and dot.label == "05/01/2026: 10.5 ng/mL"
    assert chart.line == "" and [tick.label for tick in chart.x_ticks] == ["05/01/2026"]
    (band,) = chart.bands
    assert (band.x, band.width) == (LEFT, RIGHT - LEFT)
    assert chart.top <= band.y < dot.y <= chart.bottom, "10.5 is under the band of 15 to 150"
    labels = [tick.label for tick in chart.y_ticks]
    assert labels[0] == "0" and labels[-1] == "150" and all("." not in label for label in labels)
    markup = svg(chart)
    assert markup.count("<rect") == 2 and "<circle" not in markup, "the band and the square of a point out of it"
    assert "<path" not in markup


def test_two_points_far_apart_stay_at_the_ends_with_a_line_between():
    chart = line_chart([point(30, "40"), point(0, "10.5", out=True)])
    first, last = chart.dots
    assert (first.x, last.x) == (LEFT + INSET, RIGHT - INSET), "drawn in date order"
    assert first.out and not last.out and first.y > last.y
    assert chart.line == f"M {first.x} {first.y} L {last.x} {last.y}"
    assert [tick.label for tick in chart.x_ticks] == ["05/01/2026", "04/02/2026"]
    assert len(chart.bands) == 1, "the same range is one band"
    markup = svg(chart)
    assert markup.count("<circle") == 1 and markup.count("<rect") == 2 and markup.count("<path") == 1


def test_twenty_points_keep_their_order_and_thin_the_date_labels():
    points = [point(day * 7, str(100 + day * 3), out=100 + day * 3 > 150) for day in range(20)]
    chart = line_chart(points)
    xs = [dot.x for dot in chart.dots]
    assert len(chart.dots) == 20 and xs == sorted(xs) and xs[0] == LEFT + INSET and xs[-1] == RIGHT - INSET
    ticks = chart.x_ticks
    assert ticks[0].label == "05/01/2026" and ticks[-1].label == points[-1].date_label
    assert 2 < len(ticks) < 20
    assert all(b.position - a.position >= LABEL_GAP for a, b in zip(ticks, ticks[1:], strict=False))
    assert [dot.out for dot in chart.dots] == [point.out for point in points]
    assert chart.line.count(" L ") == 19
    assert [tick.label for tick in chart.y_ticks] == ["0", "50", "100", "150", "200"], "15 to 157 in round steps"
    assert chart.top < chart.dots[-1].y < chart.dots[0].y < chart.bottom


def test_the_band_follows_the_range_of_each_point_and_open_limits_reach_the_edge():
    chart = line_chart([point(0, "20"), point(10, "30"), point(20, "40", low="35", high=None)])
    first, second = chart.bands
    assert first.x == LEFT and first.x + first.width == pytest.approx((chart.dots[1].x + chart.dots[2].x) / 2, abs=0.1)
    assert second.x + second.width == RIGHT and second.y == chart.top, "an open high limit goes to the top"


def test_the_svg_has_an_accessible_name_and_no_style_nor_colour_nor_script():
    chart = line_chart([point(0, "10.5", out=True), point(30, "40"), point(60, "200", out=True)])
    markup = svg(chart, title="Evolução de <Ferritina>")
    assert 'role="img"' in markup and 'aria-labelledby="lab-chart-title lab-chart-desc"' in markup
    assert '<title id="lab-chart-title">Evolução de &lt;Ferritina&gt;</title>' in markup
    assert '<desc id="lab-chart-desc">Três resultados.</desc>' in markup
    assert markup.count("<title>") == 3, "each point says its date and value"
    for forbidden in ("style=", "fill=", "stroke=", "<script", "javascript:"):
        assert forbidden not in markup
    assert all(0 <= value <= WIDTH for value in numbers(markup, "x") + numbers(markup, "cx"))
    assert all(0 <= value <= HEIGHT for value in numbers(markup, "y") + numbers(markup, "cy"))
    assert not re.search(r'="[0-9]+,[0-9]+"', markup), "coordinates never take the decimal comma"


def test_the_same_value_everywhere_still_has_a_value_axis():
    chart = line_chart([point(0, "0", low=None, high=None), point(1, "0", low=None, high=None)])
    assert chart.bands == () and len(chart.y_ticks) >= 2 and chart.dots[0].y == chart.dots[1].y
    with pytest.raises(ValueError):
        line_chart([])


def test_the_trend_compares_the_last_two_numeric_values():
    assert trend([Decimal("10"), None, Decimal("12")]) == "up"
    assert trend([Decimal("12"), Decimal("10")]) == "down"
    assert trend([Decimal("10"), Decimal("10.0")]) == "stable"
    assert trend([Decimal("10"), None]) == trend([]) == ""
