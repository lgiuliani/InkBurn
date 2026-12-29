"""Tests for geometry modules: hatching and path models."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from inkex import Path
from inkex.transforms import Vector2d

from geometry.extractor import flatten_path
from geometry.hatching import (
    generate_hatch_lines,
    generate_hatch_lines_for_polygons,
)
from geometry.optimizer import rotate_closed_loop
from geometry.tabs import add_tabs
from models.path import PathSegment, PathType, distance, OptimizationMetrics


class TestDistance:
    """Euclidean distance function tests."""

    def test_zero_distance(self) -> None:
        """Same point returns zero."""
        p = Vector2d(5, 5)
        assert distance(p, p) == pytest.approx(0.0)

    def test_horizontal(self) -> None:
        """Horizontal distance calculation."""
        assert distance(Vector2d(0, 0), Vector2d(3, 0)) == pytest.approx(3.0)

    def test_diagonal(self) -> None:
        """3-4-5 triangle."""
        assert distance(Vector2d(0, 0), Vector2d(3, 4)) == pytest.approx(5.0)


class TestPathSegment:
    """PathSegment property and method tests."""

    def _make_segment(self, points: list[tuple[float, float]]) -> PathSegment:
        """Helper to create a segment from tuples."""
        return PathSegment(
            points=[Vector2d(*p) for p in points],
            element_id="test",
            element_type="path",
        )

    def test_start_end_points(self) -> None:
        """Start and end point accessors."""
        seg = self._make_segment([(0, 0), (5, 5), (10, 0)])
        assert seg.start_point.x == 0
        assert seg.end_point.x == 10

    def test_length(self) -> None:
        """Length of a straight horizontal line."""
        seg = self._make_segment([(0, 0), (10, 0)])
        assert seg.length == pytest.approx(10.0)

    def test_reverse(self) -> None:
        """Reversing a segment reverses point order."""
        seg = self._make_segment([(0, 0), (5, 5), (10, 0)])
        seg.power = 420
        seg.powers = [100, 200, 300]
        rev = seg.reverse()
        assert rev.start_point.x == 10
        assert rev.end_point.x == 0
        assert rev.element_id == seg.element_id
        assert rev.power == seg.power
        assert rev.powers == [100, 300, 200]  # powers[0] belongs to no move

    def test_is_closed(self) -> None:
        """Segment with start ≈ end is closed."""
        seg = self._make_segment([(0, 0), (10, 0), (10, 10), (0, 0.005)])
        assert seg.is_closed()

    def test_is_open(self) -> None:
        """Segment with start ≠ end is open."""
        seg = self._make_segment([(0, 0), (10, 0), (10, 10)])
        assert not seg.is_closed()


class TestClosedPaths:
    """Paths that end where they start, or nearly."""

    @staticmethod
    def _flatten(data: str) -> PathSegment:
        """Polyline of a path with one contour."""
        (segment,) = flatten_path(Path(data), "a", "path")
        return segment

    @pytest.mark.parametrize(
        "end", ["Z", "V 0", "V 0.009", "V -0.009", "L 0.006 0.006", "V 0.005 Z"]
    )
    def test_ends_exactly_on_the_first_point(self, end: str) -> None:
        """Tabs and loops started elsewhere do not leave a gap."""
        segment = self._flatten(f"M 0 0 H 10 V 10 H 0 {end}")
        assert segment.path_type is PathType.CLOSED
        turned = rotate_closed_loop(segment, Vector2d(10, 10))
        for contour in (segment, turned, add_tabs(segment, 2, 0.5, 100)):
            assert distance(contour.start_point, contour.end_point) == 0
        assert turned.start_point == Vector2d(10, 10)

    def test_larger_gap_stays_open(self) -> None:
        """The last point of an open path does not move."""
        segment = self._flatten("M 0 0 H 10 V 10 H 0 V 0.011")
        assert segment.path_type is PathType.OPEN
        assert segment.end_point == Vector2d(0, 0.011)

    @pytest.mark.parametrize(
        "data", ["M 0 0 L 0.004 0 L 0.004 0.004", "M 0 0 H 0.003 H 0.006", "M 0 0 H 0.005"]
    )
    def test_open_dot_is_not_a_contour(self, data: str) -> None:
        """Its ends are near each other only because it is small."""
        segment = self._flatten(data)
        assert segment.path_type is PathType.OPEN
        assert segment.end_point != segment.start_point

    def test_closed_dot_is_a_contour(self) -> None:
        """A shape closed on purpose stays closed, whatever its size."""
        segment = self._flatten("M 0 0 h 0.004 v 0.004 h -0.004 Z")
        assert segment.path_type is PathType.CLOSED


class TestOptimizationMetrics:
    """Optimization metrics calculations."""

    def test_travel_savings(self) -> None:
        """Savings percentage calculation."""
        m = OptimizationMetrics(
            original_travel_distance=100.0,
            optimized_travel_distance=60.0,
        )
        assert m.travel_savings == pytest.approx(40.0)

    def test_zero_original(self) -> None:
        """Zero original distance returns 0% savings."""
        m = OptimizationMetrics()
        assert m.travel_savings == pytest.approx(0.0)


class TestHatching:
    """Vector hatching algorithm tests."""

    def _square(self) -> list[Vector2d]:
        """10x10 square polygon."""
        return [
            Vector2d(0, 0),
            Vector2d(10, 0),
            Vector2d(10, 10),
            Vector2d(0, 10),
        ]

    def test_horizontal_hatching(self) -> None:
        """Horizontal hatch lines are generated inside a square."""
        lines = generate_hatch_lines(
            self._square(), angle=0, spacing=1.0, alternate=False
        )
        assert len(lines) > 0
        for seg in lines:
            assert len(seg.points) == 2
            assert seg.path_type == PathType.OPEN

    def test_spacing_controls_count(self) -> None:
        """Smaller spacing produces more hatch lines."""
        fine = generate_hatch_lines(
            self._square(), angle=0, spacing=0.5, alternate=False
        )
        coarse = generate_hatch_lines(
            self._square(), angle=0, spacing=2.0, alternate=False
        )
        assert len(fine) > len(coarse)

    def test_angled_hatching(self) -> None:
        """45-degree hatch lines are generated."""
        lines = generate_hatch_lines(
            self._square(), angle=45, spacing=1.0, alternate=True
        )
        assert len(lines) > 0

    def test_empty_polygon(self) -> None:
        """Empty polygon produces no hatch lines."""
        assert generate_hatch_lines([], spacing=1.0) == []

    def test_zero_spacing(self) -> None:
        """Zero spacing produces no hatch lines."""
        assert generate_hatch_lines(self._square(), spacing=0) == []

    def test_compound_hatching_leaves_nonzero_hole(self) -> None:
        """Opposite-wound inner contours remove hatch spans."""
        outer = [
            Vector2d(0, 0),
            Vector2d(10, 0),
            Vector2d(10, 10),
            Vector2d(0, 10),
        ]
        inner = [
            Vector2d(3, 3),
            Vector2d(3, 7),
            Vector2d(7, 7),
            Vector2d(7, 3),
        ]

        lines = generate_hatch_lines_for_polygons(
            [outer, inner],
            angle=0,
            spacing=1.0,
            alternate=False,
            fill_rule="nonzero",
        )

        hole_rows = [seg for seg in lines if 3 < seg.points[0].y < 7]
        assert hole_rows
        for seg in hole_rows:
            x_min = min(point.x for point in seg.points)
            x_max = max(point.x for point in seg.points)
            assert x_max <= 3 or x_min >= 7

    def test_compound_hatching_leaves_evenodd_hole(self) -> None:
        """Even-odd fill leaves holes regardless of contour winding."""
        outer = self._square()
        inner = [
            Vector2d(3, 3),
            Vector2d(7, 3),
            Vector2d(7, 7),
            Vector2d(3, 7),
        ]

        lines = generate_hatch_lines_for_polygons(
            [outer, inner],
            angle=0,
            spacing=1.0,
            alternate=False,
            fill_rule="evenodd",
        )

        for seg in [seg for seg in lines if 3 < seg.points[0].y < 7]:
            x_min = min(point.x for point in seg.points)
            x_max = max(point.x for point in seg.points)
            assert x_max <= 3 or x_min >= 7
