"""Kerf compensation checked with the real path operations of Inkscape.

The other tests replace Inkscape. These ones run it once for all the shapes,
then compare each result with distances measured on the drawn contour. They are
skipped when Inkscape is not installed.
"""

import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import numpy as np
import pytest
from inkex.command import is_inkscape_available
from numpy.typing import NDArray

from geometry.extractor import flatten_path
from geometry.offset import OffsetRequest, has_uncut_part, offset_paths

pytestmark = pytest.mark.skipif(
    not is_inkscape_available(), reason="needs Inkscape"
)

Points = NDArray[np.float64]

_KERF = 0.1
"""Offset of most cases in mm: half of a 0.2 mm kerf."""

_TOLERANCE = 0.005
"""Accepted error in mm, half of the last decimal of the G-code."""

_STROKE_ERROR = 0.01
"""Accepted error of Inkscape on a wide stroke, as a part of the offset."""

_MITER = 4.0
"""Sharp corners may stand this many offsets away from the drawing."""


@dataclass(frozen=True)
class Case:
    """One offset to check.

    Attributes:
        path: Closed contour in mm.
        distance: Offset in mm, positive to enlarge.
        contours: Number of contours expected, 0 when nothing can be left.
        tips: Corners too sharp for a miter, cut closer than the offset.
    """

    path: str
    distance: float
    contours: int = 1
    tips: tuple[tuple[float, float], ...] = ()

    @property
    def tolerance(self) -> float:
        """Accepted error in mm."""
        return max(_TOLERANCE, _STROKE_ERROR * abs(self.distance))


def _circle(radius: float) -> str:
    """Circle written with arcs, as Inkscape does."""
    left, right = 100 - radius, 100 + radius
    arc = f"A {radius} {radius} 0 1 1"
    return f"M {right} 100 {arc} {left} 100 {arc} {right} 100 Z"


def _polygon(*corners: tuple[float, float]) -> str:
    """Closed path through the corners."""
    return "M " + " L ".join(f"{x:.4f},{y:.4f}" for x, y in corners) + " Z"


def _star(tips: int, step: int, inner: float = 10.0) -> str:
    """Star of radius 10, with inner corners or with crossing lines."""
    count = tips if step > 1 else 2 * tips
    return _polygon(*(
        (
            20 + (inner if step == 1 and i % 2 else 10) * math.sin(i * step * 2 * math.pi / count),
            20 - (inner if step == 1 and i % 2 else 10) * math.cos(i * step * 2 * math.pi / count),
        )
        for i in range(count)
    ))


_ROUNDED = (
    "M 1 0 H 3 A 1 1 0 0 1 4 1 V 3 A 1 1 0 0 1 3 4 H 1 A 1 1 0 0 1 0 3 V 1 "
    "A 1 1 0 0 1 1 0 Z"
)
_FILLET = "M 10 10 H 19.95 A 0.05 0.05 0 0 1 20 10.05 V 20 H 10 Z"
_GROOVE = "M 0 0 H 20 V 10 H 10.05 A 0.05 0.05 0 0 1 9.95 10 H 0 Z"
_WAVE = "M 0 0 C 10 -8 20 8 30 0 C 34 10 30 20 20 15 C 10 10 5 25 0 15 Z"
_NEEDLE = _polygon((0, 0), (20, 0.87), (20, -0.87))
_WEDGE = _polygon((0, 0), (20, 7.28), (20, -7.28))
_LOOP = "M 0 0 H 20 V 20 H 8 V -5 H 0 Z"
_FIGURE_8 = "M 0 0 L 20 10 V 0 L 0 10 Z"
_DUMBBELL = "M 0 0 H 10 V 4.95 H 20 V 0 H 30 V 10 H 20 V 5.05 H 10 V 10 H 0 Z"
_KEYHOLE = "M 0 0 H 20 V 9.95 H 15 V 5 H 5 V 15 H 15 V 10.05 H 20 V 20 H 0 Z"

_TIP = 28
"""Angle in degrees just under the one where Inkscape cuts the corners off."""


def _wedge(degrees: float) -> str:
    """Triangle whose left corner has the given angle."""
    half = 20 * math.tan(math.radians(degrees / 2))
    return _polygon((0, 0), (20, half), (20, -half))


def _notch(degrees: float) -> str:
    """Square whose right side has a V-shaped notch of the given angle."""
    half = 8 * math.tan(math.radians(degrees / 2))
    return _polygon(
        (0, -10), (20, -10), (20, -half), (12, 0), (20, half), (20, 10), (0, 10)
    )


def _obround(width: float) -> str:
    """Slot of 10 mm with round ends."""
    end = f"A {width / 2} {width / 2} 0 0 1"
    return f"M 0 0 H 10 {end} 10 {width} H 0 {end} 0 0 Z"


_CORNERS = "M 0 0 H 10 V 10 H 20 V 20 H 10 V 10 H 0 Z"
_SPIKE = "M 0 0 H 20 V 10 H 25 H 20 V 20 H 0 Z"
_TWICE = "M 0 0 H 10 V 10 H 0 V 0 H 10 V 10 H 0 Z"
_CURL = "M 0 0 C 20 20 -10 20 10 0 Z"
_HEART = "M 10 5 C 10 0 0 0 0 7 C 0 14 10 16 10 20 C 10 16 20 14 20 7 C 20 0 10 0 10 5 Z"
_CRESCENT = "M 0 0 A 10 10 0 0 1 0 20 A 12 12 0 0 0 0 0 Z"
_ROUND_END = "M 0 0 H 20 A 5 5 0 0 1 20 10 H 0 Z"
_COMB = (
    "M 0 0 H 21 V 10 "
    + " ".join(f"H {x + 0.5} V 2 H {x} V 10" for x in range(20, 0, -1))
    + " H 0 Z"
)

_CASES = {
    "square grows": Case("M 10 10 H 20 V 20 H 10 Z", _KERF),
    "square shrinks": Case("M 10 10 H 20 V 20 H 10 Z", -_KERF),
    "reversed square grows": Case("M 10 10 V 20 H 20 V 10 Z", _KERF),
    "reversed square shrinks": Case("M 10 10 V 20 H 20 V 10 Z", -_KERF),
    # Closed without a closing command: the first corner was notched.
    "back to the start grows": Case("M 10 10 H 20 V 20 H 10 V 10", _KERF),
    "back to the start shrinks": Case("M 10 10 H 20 V 20 H 10 V 10", -_KERF),
    "curve back to the start": Case("M 10 10 H 20 C 24 16 16 24 10 10", _KERF),
    "arc back to the start": Case("M 10 10 H 20 A 5 5 0 0 1 10 10", _KERF),
    "repeated points": Case("M 10 10 H 20 H 20 V 20 L 20 20 H 10 Z", _KERF),
    "curves grow": Case(_WAVE, _KERF),
    "curves shrink": Case(_WAVE, -_KERF),
    # Small radii.
    "tiny hole": Case(_circle(0.12), -_KERF),
    "tiny disc": Case(_circle(0.05), _KERF),
    "corner rounder than the kerf grows": Case(_FILLET, _KERF),
    "corner rounder than the kerf shrinks": Case(_FILLET, -_KERF),
    "groove rounder than the kerf": Case(_GROOVE, _KERF),
    # Large arcs came out in dozens of pieces.
    "large disc, thin kerf": Case(_circle(40), 0.05),
    "large hole, thin kerf": Case(_circle(80), -0.05),
    "large disc": Case(_circle(80), _KERF),
    # Sharp corners.
    "wedge of 40 degrees grows": Case(_WEDGE, _KERF),
    "wedge of 40 degrees shrinks": Case(_WEDGE, -_KERF),
    "needle of 5 degrees grows": Case(_NEEDLE, _KERF, tips=((0, 0),)),
    "needle of 5 degrees shrinks": Case(_NEEDLE, -_KERF),
    "star grows": Case(_star(9, 1, 5), _KERF),
    "star shrinks": Case(_star(9, 1, 5), -_KERF),
    # Lines that cross: the crossing itself is only cut when shrinking.
    "pentagram grows": Case(_star(5, 2), _KERF),
    "pentagram shrinks": Case(_star(5, 2), -_KERF, 6),
    "figure of eight grows": Case(_FIGURE_8, _KERF),
    "figure of eight shrinks": Case(_FIGURE_8, -_KERF, 2),
    "loop grows": Case(_LOOP, _KERF),
    # Narrow places.
    "slot wider than the kerf": Case("M 0 0 H 30 V 0.3 H 0 Z", -_KERF),
    "slot narrower than the kerf": Case("M 0 0 H 30 V 0.1 H 0 Z", -_KERF, 0),
    "neck splits the hole": Case(_DUMBBELL, -_KERF, 2),
    "closed mouth leaves a pocket": Case(_KEYHOLE, _KERF, 2),
    # Shapes that vanish. Round ones left a wrong contour behind.
    "hole smaller than the kerf": Case(_circle(0.08), -_KERF, 0),
    "disc smaller than the offset": Case(_circle(2.4), -3, 0),
    "disc just smaller than the offset": Case(_circle(2.9), -3, 0),
    "disc just larger than the offset": Case(_circle(3.1), -3),
    "square smaller than the offset": Case("M 0 0 H 4 V 4 H 0 Z", -3, 0),
    "rounded square smaller than the offset": Case(_ROUNDED, -3, 0),
    "small disc, large growth": Case(_circle(1), 3),
    # Holes about as wide as the kerf. Specks were left in some of them.
    **{
        f"{name} of {width} mm": Case(shape(width), -_KERF, int(width > 0.21))
        for width in (0.15, 0.199, 0.2, 0.201, 0.205, 0.22, 0.25)
        for name, shape in (
            ("round hole", lambda width: _circle(width / 2)),
            ("square hole", lambda width: f"M 0 0 H {width} V {width} H 0 Z"),
        )
    },
    **{
        f"slot of {width} mm": Case(_obround(width), -_KERF, int(width > 0.2))
        for width in (0.15, 0.199, 0.21, 0.25)
    },
    "disc as large as the offset": Case(_circle(3), -3, 0),
    "disc one micrometre larger than the offset": Case(_circle(3.001), -3, 0),
    # Both sides of the angle from which corners are cut off.
    **{
        f"{name} of {angle} degrees {verb}": Case(
            shape(angle), distance, tips=(tip,) if angle <= _TIP and distance == sharp else ()
        )
        for angle in (1, 10, _TIP, 30, 60)
        for name, shape, tip, sharp in (
            ("wedge", _wedge, (0, 0), _KERF), ("notch", _notch, (12, 0), -_KERF)
        )
        for verb, distance in (("grows", _KERF), ("shrinks", -_KERF))
    },
    # Lines that touch or cover each other, and smooth joins.
    "squares joined by a corner grow": Case(_CORNERS, _KERF),
    "squares joined by a corner shrink": Case(_CORNERS, -_KERF, 2),
    "line drawn back and forth grows": Case(_SPIKE, _KERF, tips=((25, 10),)),
    "line drawn back and forth shrinks": Case(_SPIKE, -_KERF),
    "square drawn twice grows": Case(_TWICE, _KERF),
    "square drawn twice shrinks": Case(_TWICE, -_KERF),
    "curve that crosses itself grows": Case(_CURL, _KERF),
    "curve that crosses itself shrinks": Case(_CURL, -_KERF, 2),
    "heart grows": Case(_HEART, _KERF, tips=((10, 20),)),
    "heart shrinks": Case(_HEART, -_KERF, tips=((10, 5),)),
    "crescent grows": Case(_CRESCENT, _KERF, tips=((0, 0), (0, 20))),
    "crescent shrinks": Case(_CRESCENT, -_KERF),
    "arc tangent to lines grows": Case(_ROUND_END, _KERF),
    "arc tangent to lines shrinks": Case(_ROUND_END, -_KERF),
    "comb grows": Case(_COMB, _KERF),
    "comb shrinks": Case(_COMB, -_KERF),
}


def _polylines(path: inkex.Path) -> list[Points]:
    """Contours as fine polylines."""
    return [
        np.array([(point.x, point.y) for point in segment.points])
        for segment in flatten_path(path, "", "path", 0.001)
    ]


def _along(contours: list[Points]) -> Points:
    """Points spread along the contours, corners included."""
    samples = []
    for contour in contours:
        for start, end in zip(contour[:-1], contour[1:]):
            count = min(200, 2 + int(math.dist(start, end) / 0.05))
            samples.append(start + (end - start) * np.linspace(0, 1, count)[:, None])
    points = np.concatenate(samples)
    return points[:: max(1, len(points) // 1500)]


def _distances(points: Points, contours: list[Points]) -> Points:
    """Distance from each point to the nearest contour."""
    nearest = np.full(len(points), np.inf)
    for contour in contours:
        start, step = contour[:-1], np.diff(contour, axis=0)
        length = np.maximum((step**2).sum(axis=1), 1e-18)
        gap = points[:, None] - start
        place = np.clip((gap * step).sum(axis=2) / length, 0, 1)
        away = np.hypot(*np.moveaxis(gap - place[..., None] * step, 2, 0))
        nearest = np.minimum(nearest, away.min(axis=1))
    return nearest


def _inside(points: Points, contours: list[Points]) -> NDArray[np.bool_]:
    """Tell which points are inside, with the nonzero rule."""
    turns = np.zeros(len(points), dtype=int)
    x, y = points.T
    for contour in contours:
        for (x0, y0), (x1, y1) in zip(contour[:-1], contour[1:]):
            side = (x1 - x0) * (y - y0) - (x - x0) * (y1 - y0)
            turns += (y0 <= y) & (y < y1) & (side > 0)
            turns -= (y1 <= y) & (y < y0) & (side < 0)
    return turns != 0


@pytest.fixture(scope="module")
def results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, inkex.Path | None]:
    """Every case, offset in a single run of Inkscape like in an export."""
    requests = [OffsetRequest(inkex.Path(c.path), c.distance) for c in _CASES.values()]
    paths = offset_paths(requests, str(tmp_path_factory.mktemp("offset")))
    return dict(zip(_CASES, paths, strict=True))


@pytest.mark.parametrize("end", ["V 10", "V 10.005", "V 9.995", "L 10.006 10.006", "Z"])
def test_every_corner_is_square(end: str, tmp_path: Path) -> None:
    """A small gap at the start does not change the shape."""
    path = inkex.Path(f"M 10 10 H 20 V 20 H 10 {end}")
    (result,) = offset_paths([OffsetRequest(path, _KERF)], str(tmp_path))
    assert result is not None
    (contour,) = _polylines(result)
    for corner in ((9.9, 9.9), (20.1, 9.9), (20.1, 20.1), (9.9, 20.1)):
        assert np.hypot(*(contour - corner).T).min() < 2 * _TOLERANCE


@pytest.mark.parametrize("name", _CASES)
def test_number_of_contours(name: str, results: dict[str, inkex.Path | None]) -> None:
    """No piece is lost or added, and a vanished shape is reported as such."""
    path = results[name]
    assert (0 if path is None else len(_polylines(path))) == _CASES[name].contours


@pytest.mark.parametrize("name", [n for n, case in _CASES.items() if case.contours])
def test_cut_line_keeps_its_distance(
    name: str, results: dict[str, inkex.Path | None]
) -> None:
    """Every point of the cut is at the offset, or in a corner, on the right side."""
    case, path = _CASES[name], results[name]
    assert path is not None
    source, wanted = _polylines(inkex.Path(case.path)), abs(case.distance)
    points = _along(_polylines(path))
    for tip in case.tips:
        points = points[np.hypot(*(points - tip).T) > 2 * wanted]
    distances = _distances(points, source)
    assert distances.min() >= wanted - case.tolerance
    assert distances.max() <= _MITER * wanted + case.tolerance
    assert (_inside(points, source) == (case.distance < 0)).all()


@pytest.mark.parametrize("name", _CASES)
def test_nothing_is_missing(name: str, results: dict[str, inkex.Path | None]) -> None:
    """The new shape covers all that it must, and nothing beyond the corners."""
    case, path = _CASES[name], results[name]
    source, wanted = _polylines(inkex.Path(case.path)), abs(case.distance)
    corners = np.concatenate(source)
    margin = 2 * wanted
    random = np.random.default_rng(0)
    around = _along(source)
    points = np.concatenate([
        random.uniform(corners.min(0) - margin, corners.max(0) + margin, (1500, 2)),
        around + random.normal(0, wanted, around.shape),
    ])
    for tip in case.tips:
        points = points[np.hypot(*(points - tip).T) > 2 * wanted]
    inside, distances = _inside(points, source), _distances(points, source)
    near, far = wanted - case.tolerance, _MITER * wanted + case.tolerance
    if case.distance > 0:
        kept, dropped = inside | (distances < near), ~inside & (distances > far)
    else:
        kept, dropped = inside & (distances > far), ~inside | (distances < near)
    covered = (
        np.zeros(len(points), dtype=bool)
        if path is None
        else _inside(points, _polylines(path))
    )
    assert covered[kept].all()
    assert not covered[dropped].any()


_PARTLY_CUT = {
    "neck splits the hole",
    "closed mouth leaves a pocket",
    "pentagram grows",
    "line drawn back and forth shrinks",
    "needle of 5 degrees shrinks",
    "heart grows",
    "heart shrinks",
    *(f"wedge of {angle} degrees shrinks" for angle in (1, 10)),
    *(f"notch of {angle} degrees grows" for angle in (1, 10)),
}
"""Cases where more than half a millimetre of the drawing has no cut line."""


@pytest.mark.parametrize("name", [n for n, case in _CASES.items() if case.contours])
def test_uncut_part_is_noticed(
    name: str, results: dict[str, inkex.Path | None]
) -> None:
    """A slot that vanishes is reported, an ordinary corner is not."""
    path = results[name]
    assert path is not None
    (drawn,) = flatten_path(inkex.Path(_CASES[name].path), "", "path", 0.01)
    cut = flatten_path(path, "", "path", 0.01)
    assert has_uncut_part(drawn, cut, _CASES[name].distance) is (name in _PARTLY_CUT)
