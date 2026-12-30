"""Tests for the containment between contours, which sets the side of the kerf."""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from inkex.transforms import Vector2d

from geometry.nesting import find_containers
from models.path import PathSegment, PathType

Corners = list[tuple[float, float]]

_ANGLES = [math.radians(degrees) for degrees in range(0, 360, 11)]
"""Rounding differs in each direction, and moves points across shared edges."""


def _box(x: float, y: float, width: float, height: float) -> Corners:
    """Corners of a rectangle."""
    return [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]


def _bump(x: float, y: float, width: float, height: float) -> Corners:
    """Half ellipse of 60 short edges, from (x, y) to (x + width, y)."""
    return [
        (
            x + width * (1 - math.cos(math.pi * i / 60)) / 2,
            y + height * math.sin(math.pi * i / 60),
        )
        for i in range(61)
    ]


def _contour(corners: Corners, angle: float = 0.0, closed: bool = True) -> PathSegment:
    """Contour turned around the origin."""
    cos, sin = math.cos(angle), math.sin(angle)
    points = [Vector2d(cos * x - sin * y, sin * x + cos * y) for x, y in corners]
    if closed:
        points.append(points[0])
    kind = PathType.CLOSED if closed else PathType.OPEN
    return PathSegment(points, "c", "path", kind)


_PLATE = _box(0, 0, 40, 40)
_CIRCLE = [
    (math.cos(math.radians(d)) * 5, math.sin(math.radians(d)) * 5)
    for d in range(0, 360, 6)
]
_U_SHAPE = [(0, 0), (40, 0), (40, 40), (30, 40), (30, 10), (10, 10), (10, 40), (0, 40)]
"""Its notch goes from (10, 10) to (30, 40)."""


@pytest.mark.parametrize(
    ("outer", "inner", "expected"),
    [
        pytest.param(_U_SHAPE, _box(15, 15, 10, 10), False, id="in the notch"),
        pytest.param(_U_SHAPE, _box(10, 10, 20, 30), False, id="fills the notch"),
        pytest.param(_U_SHAPE, _box(10, 15, 20, 20), False, id="touches both arms"),
        pytest.param(_U_SHAPE, _box(1, 1, 8, 38), True, id="in an arm"),
        pytest.param(
            _PLATE, [(x + 5, y + 20) for x, y in _CIRCLE], True, id="tangent inside"
        ),
        pytest.param(
            _U_SHAPE, [(x + 15, y + 20) for x, y in _CIRCLE], False, id="tangent in the notch"
        ),
        pytest.param(_PLATE, _box(0, 0, 10, 10), True, id="shares a corner"),
        pytest.param(_PLATE, _box(0, 0, 40, 10), True, id="shares three edges"),
        pytest.param(_box(0, 0, 9, 40), _box(0, 41, 9, 9), False, id="next to it"),
        pytest.param(
            _U_SHAPE, _box(12, 12, 21, 20), False, id="mostly in the notch"
        ),
        pytest.param(_U_SHAPE, _box(1, 12, 12, 20), True, id="mostly in an arm"),
        # All the short edges are on the smaller side.
        pytest.param(
            _U_SHAPE,
            [(12, 12), *((28 + x, 15 + y) for y, x in _bump(0, 0, 4, 6)), (28, 35), (12, 35)],
            False,
            id="dense curve in an arm",
        ),
        pytest.param(
            _U_SHAPE,
            [(1, 1), (39, 1), (39, 8), *reversed(_bump(18, 8, 4, 6)), (1, 8)],
            True,
            id="dense curve in the notch",
        ),
    ],
)
def test_containment_does_not_depend_on_the_direction(
    outer: Corners, inner: Corners, expected: bool
) -> None:
    """The area decides, not the vertices nor the edges in contact."""
    for angle in _ANGLES:
        for turned in (inner, inner[::-1], inner[3:] + inner[:3]):
            found = find_containers([_contour(outer, angle), _contour(turned, angle)])
            assert found == [[], [0] if expected else []], math.degrees(angle)


def test_levels_and_notches() -> None:
    """Holes and parts alternate, in the arms as in the notch."""
    contours = [
        _contour(corners)
        for corners in (
            _box(-10, -10, 60, 60),
            _U_SHAPE,
            _box(1, 1, 8, 38),
            _box(2, 2, 6, 6),
            _box(12, 12, 16, 16),
            _box(14, 14, 4, 4),
        )
    ]
    assert find_containers(contours) == [[], [0], [0, 1], [0, 1, 2], [0], [0, 4]]


def test_contour_out_of_the_box_is_independent() -> None:
    """A part that sticks out is an outline, a contact is not."""
    out = _box(30, 10, 11, 10)
    contact = _box(30, 10, 10 + 1e-9, 10)
    plate = _contour(_PLATE)
    assert find_containers([plate, _contour(out)]) == [[], []]
    assert find_containers([plate, _contour(contact)]) == [[], [0]]


def test_open_path_follows_its_length() -> None:
    """Many short edges at one end do not count more."""
    path = [(5, 35), (5, 5), (15, 5), *_bump(15, 5, 3, 9)]
    found = find_containers([_contour(_U_SHAPE), _contour(path, closed=False)])
    assert found == [[], [0]]


def test_flat_contour() -> None:
    """A closed path without area is judged like a line."""
    flat = _contour([(5, 5), (5, 30)])
    away = _contour([(20, 15), (20, 30)])
    assert find_containers([_contour(_U_SHAPE), flat, away]) == [[], [0], []]


_EIGHT = [(0, 0), (40, 40), (40, 0), (0, 40)]
"""Its halves are drawn in opposite directions: their signed areas cancel."""
_PENTAGRAM = [
    (20 + 20 * math.sin(i * 0.8 * math.pi), 20 - 20 * math.cos(i * 0.8 * math.pi))
    for i in range(5)
]


@pytest.mark.parametrize(
    ("outer", "inner", "expected"),
    [
        pytest.param(_EIGHT, _box(2, 15, 8, 8), True, id="left half"),
        pytest.param(_EIGHT, _box(30, 15, 8, 8), True, id="right half"),
        pytest.param(_EIGHT, _box(16, 2, 8, 8), False, id="between the halves"),
        pytest.param(_PENTAGRAM, _box(17, 17, 6, 6), True, id="middle of the star"),
        pytest.param(_PENTAGRAM, _box(18, 3, 4, 4), True, id="tip of the star"),
        pytest.param(_PENTAGRAM, _box(17, 34, 6, 3), False, id="between two tips"),
        pytest.param(_PLATE + _PLATE, _box(5, 5, 9, 9), True, id="drawn twice"),
    ],
)
def test_contour_that_crosses_itself(
    outer: Corners, inner: Corners, expected: bool
) -> None:
    """It holds what Inkscape fills, so a hole in it shrinks."""
    for angle in _ANGLES:
        found = find_containers([_contour(outer, angle), _contour(inner, angle)])
        assert found == [[], [0] if expected else []]


def test_same_crossing_contour_twice() -> None:
    """None of the copies is inside the other one."""
    copies = [_contour(_EIGHT), _contour(_EIGHT[1:] + _EIGHT[:1]), _contour(_EIGHT[::-1])]
    assert find_containers(copies) == [[], [], []]
