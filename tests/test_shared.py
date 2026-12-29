"""Tests for the lines shared by several contours."""

import math
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.transforms import Vector2d

import export_layers
from export_layers import ExportGCode
from geometry.shared import SHARED_TOLERANCE, drop_duplicates, merge_shared_lines
from geometry.tabs import add_tabs
from models.job import Job
from models.machine import MachineSettings
from models.path import PathSegment, PathType, distance


def _box(x: float, y: float, width: float, height: float) -> PathSegment:
    """Closed rectangle."""
    points = [(0, 0), (width, 0), (width, height), (0, height), (0, 0)]
    return PathSegment(
        [Vector2d(x + a, y + b) for a, b in points], "a", "path", PathType.CLOSED
    )


def _burnt(segments: list[PathSegment]) -> float:
    """Length crossed with the beam on."""
    return sum(
        distance(a, b)
        for s in segments
        for a, b, power in zip(
            s.points, s.points[1:], (s.powers or [1] * len(s.points))[1:]
        )
        if power
    )


def _merge(*segments: PathSegment) -> list[PathSegment]:
    """Pieces left by the merge."""
    return [piece for _idx, piece in merge_shared_lines(list(segments), 500)]


def test_common_edge_is_cut_once() -> None:
    """The second square loses one side and stays in one piece."""
    first, second = _box(0, 0, 10, 10), _box(10, 0, 10, 10)
    pieces = _merge(first, second)
    assert pieces[0] is first
    assert len(pieces) == 2
    assert _burnt(pieces) == pytest.approx(70)


def test_partly_common_edge() -> None:
    """Only the overlapping length is removed, whichever comes first."""
    small, large = _box(10, 5, 10, 10), _box(0, 0, 10, 30)
    assert _burnt(_merge(small, large)) == pytest.approx(110)
    assert _burnt(_merge(large, small)) == pytest.approx(110)


def test_close_or_crossing_lines_are_kept() -> None:
    """Parallel lines 0.1 mm apart and crossing lines are different cuts."""
    segments = [_box(0, 0, 10, 10), _box(10.1, 0, 10, 10), _box(5, 5, 10, 10)]
    assert all(a is b for a, b in zip(_merge(*segments), segments))


def test_retraced_line_is_cut_once() -> None:
    """An open path that comes back on itself is cut once."""
    line = PathSegment(
        [Vector2d(0, 0), Vector2d(10, 0), Vector2d(0, 0)], "a", "path"
    )
    assert _burnt(_merge(line)) == pytest.approx(10)


def test_tabs_of_both_parts_survive() -> None:
    """A tab on the common edge is not cut by the neighbour."""
    left = _box(0, 0, 10, 10)
    right = add_tabs(_box(10, 0, 10, 10), 1, 2.0, 500)
    right_side = add_tabs(
        PathSegment(
            [Vector2d(*p) for p in ((20, 10), (20, 0), (10, 0), (10, 10), (20, 10))],
            "b", "path", PathType.CLOSED,
        ),
        4, 2.0, 500,
    )
    assert _burnt(_merge(left, right)) == pytest.approx(68)
    # Four tabs, all outside corners: one of them on the common edge.
    assert _burnt(_merge(left, right_side)) == pytest.approx(70 - 8)


def test_length_matches_a_grid_of_squares() -> None:
    """A shuffled 6 x 6 sheet keeps 2 * 6 * 7 sides."""
    squares = [_box(8 * i, 8 * j, 8, 8) for i in range(6) for j in range(6)]
    random.Random(1).shuffle(squares)
    assert _burnt(_merge(*squares)) == pytest.approx(84 * 8)


def test_duplicates() -> None:
    """Copies are dropped, whatever their start; a filled gap is not a copy."""
    turned = PathSegment(
        [Vector2d(*p) for p in ((10, 10), (10, 0), (0, 0), (0, 10), (10, 10))],
        "b", "path", PathType.CLOSED,
    )
    around = [_box(-10, 0, 10, 10), _box(10, 0, 10, 10),
              _box(0, -10, 10, 10), _box(0, 10, 10, 10)]
    assert drop_duplicates([_box(0, 0, 10, 10), turned]) == [0]
    assert drop_duplicates([*around, turned]) == [0, 1, 2, 3, 4]


@pytest.mark.parametrize(("option", "length"), [("true", 160), ("false", 200)])
def test_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, option: str, length: float
) -> None:
    """The option removes a stacked copy and a common edge; holes stay first."""
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg"
      xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
      width="100mm" height="100mm" viewBox="0 0 100 100">
      <g inkscape:groupmode="layer" id="L"
       data-job-0='{{"type":"cut","params":{{"merge_lines":{option}}}}}'>
      <path id="a" d="M 0 0 H 20 V 20 H 0 Z"/>
      <path id="b" d="M 20 0 H 40 V 20 H 20 Z"/>
      <path id="hole" d="M 25 5 H 30 V 10 H 25 Z"/>
      <path id="copy" d="M 25 5 H 30 V 10 H 25 Z"/></g></svg>"""
    seen: list[PathSegment] = []
    exporter = ExportGCode()
    exporter._settings = MachineSettings()
    exporter.document = inkex.load_svg(svg.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    add_job = export_layers.GCodeGenerator.add_job

    def spy(generator: object, segments: list[PathSegment], *args: object) -> None:
        """Record what is cut."""
        seen.extend(segments)
        add_job(generator, segments, *args)

    monkeypatch.setattr(export_layers.GCodeGenerator, "add_job", spy)
    exporter.save(None)
    assert _burnt(seen) == pytest.approx(length)
    names = [s.element_id for s in seen]
    assert names.index("hole") < names.index("b")


def test_saved_jobs_keep_every_line() -> None:
    """The option is off for older jobs."""
    assert Job.from_dict({"type": "cut"}).params["merge_lines"] is False


# ----------------------------------------------------------------------
# Around the tolerance
# ----------------------------------------------------------------------

Corners = list[tuple[float, float]]

_LINE: Corners = [(0, 0), (10, 0)]
_SQUARE: Corners = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]
_PLACES = [(0.0, 0.0, 0.0)] + [
    (angle, 13.7 * angle, -7.3 * angle) for angle in (0.3, 1.1, 2.0, 2.9, 4.2, 5.7)
]
"""Turn in radians and shift in mm: rounding and grid cells differ."""


def _path(
    corners: Corners, place: tuple[float, float, float] = _PLACES[0], step: float = 0.0
) -> PathSegment:
    """Contour turned, then moved, and split in moves of about *step* mm."""
    points = [corners[0]]
    for (x1, y1), (x2, y2) in zip(corners, corners[1:]):
        count = max(1, round(math.dist((x1, y1), (x2, y2)) / step)) if step else 1
        points += [
            (x1 + (x2 - x1) * k / count, y1 + (y2 - y1) * k / count)
            for k in range(1, count + 1)
        ]
    angle, dx, dy = place
    cos, sin = math.cos(angle), math.sin(angle)
    turned = [Vector2d(cos * x - sin * y + dx, sin * x + cos * y + dy) for x, y in points]
    is_closed = corners[0] == corners[-1]
    if is_closed:
        turned[-1] = turned[0]
    return PathSegment(turned, "a", "path", PathType.CLOSED if is_closed else PathType.OPEN)


def _farthest(pieces: list[PathSegment], drawn: list[PathSegment]) -> float:
    """Longest distance from the drawing to a cut line."""
    cuts = [
        (a, b)
        for s in pieces
        for a, b, power in zip(
            s.points, s.points[1:], (s.powers or [1] * len(s.points))[1:]
        )
        if power
    ]

    def gap(point: Vector2d) -> float:
        """Distance from a point to the nearest cut."""
        best = math.inf
        for a, b in cuts:
            step = b - a
            size = step.x**2 + step.y**2
            along = ((point.x - a.x) * step.x + (point.y - a.y) * step.y) / (size or 1)
            best = min(best, distance(point, a + step * min(1.0, max(0.0, along))))
        return best

    return max(
        gap(a + (b - a) * (k / 40))
        for s in drawn
        for a, b in zip(s.points, s.points[1:])
        for k in range(41)
    )


@pytest.mark.parametrize("place", _PLACES)
@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("is_reversed", [False, True])
@pytest.mark.parametrize(
    ("gap", "length"), [(0, 10), (0.0199, 10), (0.02, 10), (0.0201, 20), (0.03, 20)]
)
def test_tolerance_is_the_same_everywhere(
    place: tuple[float, float, float],
    side: int,
    is_reversed: bool,
    gap: float,
    length: float,
) -> None:
    """Place, direction and order do not change the decision."""
    other = [(x, side * gap) for x, _y in _LINE]
    lines = [_path(_LINE, place), _path(other[::-1] if is_reversed else other, place)]
    for pair in (lines, lines[::-1]):
        assert _burnt(_merge(*pair)) == pytest.approx(length)


@pytest.mark.parametrize("place", _PLACES)
@pytest.mark.parametrize("is_reversed", [False, True])
@pytest.mark.parametrize(("gap", "length"), [(0, 14), (0.02, 14), (0.0201, 20)])
def test_lines_that_overlap_in_part(
    place: tuple[float, float, float], is_reversed: bool, gap: float, length: float
) -> None:
    """Only the 6 mm in common are removed, in one piece."""
    other: Corners = [(4, gap), (14, gap)]
    lines = [_path(_LINE, place), _path(other[::-1] if is_reversed else other, place)]
    for pair in (lines, lines[::-1]):
        pieces = _merge(*pair)
        assert _burnt(pieces) == pytest.approx(length)
        assert len(pieces) == 2


@pytest.mark.parametrize("place", _PLACES[:3])
@pytest.mark.parametrize("steps", [(0, 0.015), (0.015, 0), (0.015, 0.015), (0.005, 0.03)])
def test_very_short_moves_are_shared_too(
    place: tuple[float, float, float], steps: tuple[float, float]
) -> None:
    """A finely drawn line is not burnt twice."""
    lines = [_path([(0, 0), (2, 0)], place, step) for step in steps]
    assert _burnt(_merge(*lines)) == pytest.approx(2, abs=0.03)
    square: Corners = [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]
    squares = [_path(square, place, step) for step in steps]
    assert drop_duplicates(squares) == [0]


def test_tabs_drawn_with_short_moves_survive() -> None:
    """The neighbour does not cut through them."""
    fine = add_tabs(_path(_SQUARE, step=0.015), 4, 2.0, 500)
    assert _burnt(_merge(_path(_SQUARE), fine)) == pytest.approx(32, abs=0.1)


def test_errors_do_not_add_up() -> None:
    """Each line is compared with real cuts, not with removed ones."""
    lines = [_path([(0, 0.018 * i), (10 + i, 0.018 * i)]) for i in range(6)]
    assert _farthest(_merge(*lines), lines) <= SHARED_TOLERANCE + 1e-6


@pytest.mark.parametrize("size", [0.003, 0.006, 0.012, 0.018, 0.03, 0.06])
def test_dots_are_cut_once(size: float) -> None:
    """They neither vanish nor burn twice."""
    dot = [(0, 0), (size, 0), (size, size), (0, size), (0, 0)]
    alone = _path(dot)
    assert _merge(alone) == [alone]
    assert drop_duplicates([alone, _path(dot)]) == [0]
    assert len(_merge(alone, _path(dot))) == 1


def test_touching_details_do_not_split_a_contour() -> None:
    """A tiny step back within the tolerance does not lift the beam."""
    shape = _path([(0, 0), (5, 0), (4.985, 0.001), (10, 0), (10, 10), (0, 10), (0, 0)])
    (piece,) = _merge(shape)
    assert piece.path_type is PathType.CLOSED


@pytest.mark.parametrize("seed", range(8))
def test_nothing_drawn_is_lost(seed: int) -> None:
    """Random sheets of parts, with gaps around the tolerance."""
    pick = random.Random(seed)
    place, step = pick.choice(_PLACES), pick.choice([0, 0.3])
    parts = []
    for _ in range(4):
        x = pick.choice([0, 2, 4]) + pick.choice([0, 0.008, 0.019, 0.02, 0.03])
        y = pick.choice([0, 2]) + pick.choice([0, 0.01, 0.02, 0.025])
        w, h = pick.uniform(0.5, 4), pick.uniform(0.5, 4)
        box = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
        parts.append(_path(box[:: pick.choice([1, -1])], place, step))
    # A removed end may also stop short of the tolerance along the line.
    assert _farthest(_merge(*parts), parts) <= math.sqrt(2) * SHARED_TOLERANCE + 1e-6
