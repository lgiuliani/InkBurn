"""Tests for the reading of colors, opacities, fill rules and gradients."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from typing import Optional, Tuple

import inkex
import pytest
from inkex.transforms import Transform, Vector2d

import svg_style
from models.job import Job, JobType
from models.path import PathSegment
from svg_style import (
    apply_fill_power_to_hatch,
    fill_rule,
    has_visible_fill,
    is_painted,
    polygons_svg_bbox,
    read_fill,
)

_BOX = (0.0, 0.0, 10.0, 10.0)
_STOPS = '<stop offset="0" stop-color="#000"/><stop offset="100%" stop-color="#fff"/>'


def _job() -> Job:
    """Fill job whose power is the darkness, from 0 to 1000."""
    job = Job.create_default(JobType.FILL)
    job.power_min, job.power_max = 0.0, 1000.0
    return job


def _fill_power(
    shape: inkex.BaseElement, job: Job, point: Optional[Vector2d] = None
) -> float:
    """Power of a shape filling the 10 x 10 box."""
    return read_fill(shape, _BOX).power(job, point)


def _shape(attributes: str, defs: str = "", group: str = "") -> inkex.BaseElement:
    """Build a shape in a group, in a document with definitions."""
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">'
        f'<defs>{defs}</defs><g {group}><path id="shape" {attributes}/></g></svg>'
    )
    return inkex.load_svg(text.encode()).getroot().getElementById("shape")


def _power_at(shape: inkex.BaseElement, x: float, y: float = 5.0) -> float:
    """Power of a shape filling the 10 x 10 box, at a point."""
    return _fill_power(shape, _job(), Vector2d(x, y))


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("#f80", (255, 136, 0)),
        ("#f808", (255, 136, 0)),
        ("#ff8800", (255, 136, 0)),
        ("#FF880080", (255, 136, 0)),
        ("#ff88", (255, 255, 136)),
        ("rgb(1, 2, 3)", (1, 2, 3)),
        ("rgb(300, -5, 3)", (255, 0, 3)),
        ("rgb(100%, 0%, 20%)", (255, 0, 51)),
        ("rgba(1, 2, 3, 0.5)", (1, 2, 3)),
        ("rgb(1 2 3 / 50%)", (1, 2, 3)),
        ("hsl(120, 100%, 50%)", (0, 255, 0)),
        ("hsl(120deg 100% 50% / 0.5)", (0, 255, 0)),
        ("hsl(0.5turn, 100%, 50%)", (0, 255, 255)),
        ("hsl(3.14159265rad, 100%, 50%)", (0, 255, 255)),
        ("hsl(-120, 100%, 25%)", (0, 0, 127.5)),
        ("hsla(10, 0%, 50%, 1)", (127.5, 127.5, 127.5)),
        ("hsl(60, 100%, 75%)", (255, 255, 127.5)),
        ("RebeccaPurple", (102, 51, 153)),
        ("navy", (0, 0, 128)),
    ],
)
def test_color_notations(color: str, expected: Tuple[float, float, float]) -> None:
    """Every CSS notation gives the same channels as a browser."""
    assert svg_style._parse_css_color(color) == pytest.approx(expected, abs=0.01)


@pytest.mark.parametrize(
    "color",
    [
        "none",
        "transparent",
        "notacolor",
        "#12",
        "#ggg",
        "rgb(1, 2)",
        "rgb(a, 2, 3)",
        "hsl(1, 2%)",
        "hsl(x, 2%, 3%)",
        "hsl(1, y%, 3%)",
        "context-fill",
    ],
)
def test_unreadable_colors(color: str) -> None:
    """An unknown color is reported as such, and burns at full power."""
    assert svg_style._parse_css_color(color) is None
    assert _fill_power(_shape(f'fill="{color}"'), _job()) == 1000.0


def test_unexpected_error_is_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    """A programming error must not turn into a wrong power."""

    def fail(_value: str) -> None:
        """Break the color class."""
        raise RuntimeError("broken")

    monkeypatch.setattr(inkex, "Color", fail)
    with pytest.raises(RuntimeError):
        _fill_power(_shape('fill="navy"'), _job())


@pytest.mark.parametrize(
    ("attributes", "group", "expected"),
    [
        ("", "", 1000),
        ('fill="white" style="fill:black"', "", 1000),
        ("", 'fill="white"', 0),
        ('fill="currentColor"', 'color="white"', 0),
        ('fill="currentColor"', "", 1000),
        ('fill="url(#missing) white"', "", 0),
        ('fill="url(#missing)"', "", 1000),
        ('fill-opacity="50%"', "", 500),
        ('opacity="0.5"', 'opacity="0.5"', 250),
        ('fill-opacity="wrong"', "", 1000),
    ],
)
def test_resolved_fill(attributes: str, group: str, expected: float) -> None:
    """Inheritance, fallback and opacity decide the power."""
    power = _fill_power(_shape(attributes, group=group), _job())
    assert power == pytest.approx(expected, abs=0.5)


@pytest.mark.parametrize(
    ("attributes", "group", "visible"),
    [
        ("", "", True),
        ('fill="#0008"', "", True),
        ('fill="none"', "", False),
        ('fill="transparent"', "", False),
        ('fill="#fff0"', "", False),
        ('fill="#ffffff00"', "", False),
        ('fill="rgba(0,0,0,0)"', "", False),
        ('fill="rgb(0 0 0 / 0%)"', "", False),
        ('fill="rgb(0,0,0)"', "", True),
        ('fill-opacity="0"', "", False),
        ("", 'opacity="0"', False),
        ("", 'style="fill:none"', False),
    ],
)
def test_visible_fill(attributes: str, group: str, visible: bool) -> None:
    """Only a fill that shows is hatched."""
    assert has_visible_fill(_shape(attributes, group=group)) is visible


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, "nonzero"), ("nonzero", "nonzero"), ("evenodd", "evenodd")],
)
def test_fill_rule(value: Optional[str], expected: str) -> None:
    """The rule defaults to nonzero."""
    shape = _shape(f'fill-rule="{value}"' if value else "")
    assert fill_rule(shape) == expected


@pytest.mark.parametrize(
    ("spread", "x", "expected"),
    [
        ("pad", 2.5, 500),
        ("pad", 7.5, 0),
        ("repeat", 7.5, 500),
        ("repeat", 6.25, 750),
        ("reflect", 6.25, 250),
        ("reflect", 10.0, 1000),
    ],
)
def test_linear_gradient_spread(spread: str, x: float, expected: float) -> None:
    """Outside its vector, a gradient is extended, repeated or mirrored."""
    gradient = (
        f'<linearGradient id="g" x2="50%" spreadMethod="{spread}">{_STOPS}'
        "</linearGradient>"
    )
    shape = _shape('fill="url(#g)"', gradient)
    assert _power_at(shape, x) == pytest.approx(expected)


def test_linear_gradient_in_user_units() -> None:
    """Inkscape writes the vector in user units, on a linked gradient."""
    defs = (
        f'<linearGradient id="colors">{_STOPS}</linearGradient>'
        '<linearGradient id="g" xlink:href="#colors" '
        'gradientUnits="userSpaceOnUse" x1="2" y1="0" x2="6" y2="0" '
        'gradientTransform="translate(2,0)"/>'
    )
    shape = _shape('fill="url(#g)"', defs)
    assert [_power_at(shape, x) for x in (4, 6, 8)] == pytest.approx([1000, 500, 0])


@pytest.mark.parametrize(
    "geometry", ["", 'gradientUnits="userSpaceOnUse" cx="5" cy="5" r="5"']
)
def test_radial_gradient(geometry: str) -> None:
    """The power follows the distance to the center, in both unit systems."""
    shape = _shape(
        'fill="url(#g)"', f'<radialGradient id="g" {geometry}>{_STOPS}</radialGradient>'
    )
    powers = [_power_at(shape, x) for x in (5, 7.5, 10)]
    assert powers == pytest.approx([1000, 500, 0])


def test_gradient_stop_details() -> None:
    """Stops have an opacity, a current color and sometimes a bad offset."""
    stops = (
        '<stop offset="wrong" stop-color="black" stop-opacity="0.5"/>'
        '<stop offset="1" color="white" stop-color="currentColor"/>'
    )
    shape = _shape('fill="url(#g)"', f'<linearGradient id="g">{stops}</linearGradient>')
    assert [_power_at(shape, x) for x in (0, 10)] == pytest.approx([500, 0])


def test_gradients_without_colors_or_in_a_loop() -> None:
    """Broken gradients neither crash nor hang."""
    defs = (
        '<linearGradient id="g" xlink:href="#h"/>'
        '<linearGradient id="h" xlink:href="#g"/>'
    )
    assert _power_at(_shape('fill="url(#g)"', defs), 5) == 1000.0


def test_gradient_power_changes_along_a_line() -> None:
    """A line gets one power per step in a gradient, one in all otherwise."""
    hatch = PathSegment([Vector2d(0, 5), Vector2d(10, 5)], "s", "path")
    box = polygons_svg_bbox(
        [[Vector2d(0, 0), Vector2d(10, 0), Vector2d(10, 10)]], Transform()
    )
    assert box == _BOX
    shape = _shape('fill="url(#g)"', f'<linearGradient id="g">{_STOPS}</linearGradient>')
    apply_fill_power_to_hatch(
        hatch, read_fill(shape, box), _job(), Transform(), 2.5
    )
    assert [point.x for point in hatch.points] == [0, 2.5, 5, 7.5, 10]
    assert hatch.powers == pytest.approx([1000, 750, 500, 250, 0])

    plain = _shape('fill="white"')
    apply_fill_power_to_hatch(
        hatch, read_fill(plain, box), _job(), Transform(), 2.5
    )
    assert (hatch.power, hatch.powers) == (0.0, None)


@pytest.mark.parametrize(
    ("rule", "expected"),
    [("fill:none", None), ("fill:white", 0.0), ("fill:#000;fill-opacity:.5", 500.0)],
)
def test_style_sheets_are_read(rule: str, expected: Optional[float]) -> None:
    """Other programs often write colors in classes."""
    shape = _shape('class="a"', f"<style>.a{{{rule}}}</style>")
    assert has_visible_fill(shape) is (expected is not None)
    if expected is not None:
        assert _fill_power(shape, _job()) == pytest.approx(expected, abs=0.5)


def test_diagonal_gradient_follows_the_shape_of_the_box() -> None:
    """With relative units, the shades are parallel to the other diagonal."""
    shape = _shape(
        'fill="url(#g)"', f'<linearGradient id="g" y2="100%">{_STOPS}</linearGradient>'
    )
    fill = read_fill(shape, (0.0, 0.0, 40.0, 10.0))
    assert [
        fill.power(_job(), Vector2d(x, y)) for x, y in ((0, 0), (40, 0), (0, 10))
    ] == pytest.approx([1000, 500, 500])


def test_gradient_transform_applies_inside_the_box() -> None:
    """A relative gradient is transformed before being laid on the shape."""
    shape = _shape(
        'fill="url(#g)"',
        f'<linearGradient id="g" gradientTransform="scale(.5)">{_STOPS}'
        "</linearGradient>",
    )
    fill = read_fill(shape, (20.0, 0.0, 40.0, 10.0))
    assert [
        fill.power(_job(), Vector2d(x, 5)) for x in (20, 25, 30)
    ] == pytest.approx([1000, 500, 0])


_CLEAR = '<stop offset="0" stop-opacity="0"/><stop offset="1" stop-opacity="0"/>'


@pytest.mark.parametrize(
    ("style", "painted"),
    [
        ("", True),
        ("fill:none", False),
        ("fill:#fff", True),
        ("fill:none;stroke:#f00", True),
        ("fill:none;stroke:none", False),
        ("fill:none;stroke:transparent", False),
        ("fill:none;stroke:#f000", False),
        ("fill:none;stroke:#f00;stroke-width:0", False),
        ("fill:none;stroke:#f00;stroke-width:0.0px", False),
        ("fill:none;stroke:#f00;stroke-width:0.001mm", True),
        ("fill:none;stroke:#f00;stroke-width:0;-inkscape-stroke:hairline", True),
        ("fill:none;stroke:#f00;stroke-width:thin", True),
        ("fill:none;stroke:#f00;stroke-opacity:0", False),
        ("fill-opacity:0;stroke:#f00", True),
        ("fill:#000;opacity:0;stroke:#f00", False),
        ("fill:url(#clear)", False),
        ("fill:none;stroke:url(#clear)", False),
        ("fill:none;stroke:url(#shown)", True),
        ("fill:url(#missing)", False),
        ("fill:url(#missing) none", False),
        ("fill:url(#missing) #f00", True),
        ("fill:url(#pattern)", True),
    ],
)
def test_painted(style: str, painted: bool) -> None:
    """Checked against what Inkscape 1.4.4 draws. In doubt, nothing is lost."""
    defs = (
        f'<linearGradient id="clear">{_CLEAR}</linearGradient>'
        f'<linearGradient id="shown">{_STOPS}</linearGradient><pattern id="pattern"/>'
    )
    assert is_painted(_shape(f'style="{style}"', defs)) is painted
    assert is_painted(_shape("", defs, f'style="{style}"')) is painted
