"""Path extraction from SVG elements.

Flattens SVG shapes into polyline segments in machine space (millimetres,
Y axis up). Handles transforms and Bézier subdivision.
"""

import logging
from collections.abc import Sequence
from math import hypot
from typing import Dict, List, Tuple

from inkex import Path, ShapeElement
from inkex.transforms import Transform, Vector2d

from constants import CLOSED_PATH_TOLERANCE, CURVE_PRECISION
from models.path import PathSegment, PathType, distance

logger = logging.getLogger(__name__)

Point = Tuple[float, float]


class PathExtractor:
    """Extracts machine-space polylines from SVG shape elements.

    Results are cached per element object for the lifetime of the
    extractor. The cache holds a strong reference to each element so that
    the lxml proxy (and therefore the dictionary key) stays unique; keying
    on ``id(element)`` would let recycled proxies collide and return the
    geometry of an unrelated shape.

    Attributes:
        machine_transform: Document user units → machine millimetres.
        curve_precision: Bézier flattening tolerance in mm.
    """

    def __init__(
        self,
        machine_transform: Transform,
        curve_precision: float = CURVE_PRECISION,
    ) -> None:
        """Initialize path extractor.

        Args:
            machine_transform: Document user units → machine millimetres.
            curve_precision: Bézier flattening tolerance in mm.
        """
        self.machine_transform = machine_transform
        self.curve_precision = curve_precision
        self._cache: Dict[ShapeElement, List[PathSegment]] = {}

    def extract_from_element(self, element: ShapeElement) -> List[PathSegment]:
        """Extract machine-space path segments from an SVG shape.

        Args:
            element: SVG shape element to process.

        Returns:
            List of PathSegment instances, one per subpath.
        """
        cached = self._cache.get(element)
        if cached is None:
            cached = self._extract(element)
            self._cache[element] = cached
        return cached

    def clear_cache(self) -> None:
        """Clear the extraction cache."""
        self._cache.clear()

    def _extract(self, element: ShapeElement) -> List[PathSegment]:
        """Flatten one element into polylines.

        Args:
            element: SVG shape element.

        Returns:
            List of PathSegment instances extracted from the element.
        """
        return flatten_path(
            self.machine_path(element),
            element.get("id") or "",
            element.tag_name or "unknown",
            self.curve_precision,
        )

    def machine_path(self, element: ShapeElement) -> Path:
        """Get the outline of an element with its curves.

        Args:
            element: SVG shape element.

        Returns:
            Path in machine millimetres.
        """
        return element.path.transform(
            self.machine_transform @ element.composed_transform()
        )


def flatten_path(
    path: Path,
    element_id: str,
    element_type: str,
    curve_precision: float = CURVE_PRECISION,
) -> List[PathSegment]:
    """Flatten a path into one polyline per subpath.

    Closed polylines end exactly on their first point.

    Args:
        path: Path in machine millimetres.
        element_id: Identifier copied to the segments.
        element_type: SVG tag name copied to the segments.
        curve_precision: Bézier flattening tolerance in mm.

    Returns:
        List of PathSegment instances.
    """
    segments: List[PathSegment] = []
    for subpath in path.to_superpath():
        if len(subpath) < 2:
            continue
        points = [Vector2d(x, y) for x, y in _flatten_curves(subpath, curve_precision)]
        is_closed = _comes_back(points)
        if is_closed:
            points[-1] = points[0]
        segments.append(
            PathSegment(
                points=points,
                element_id=element_id,
                element_type=element_type,
                path_type=PathType.CLOSED if is_closed else PathType.OPEN,
            )
        )
    return segments


def _flatten_curves(
    knots: Sequence[Sequence[Sequence[float]]], tolerance: float
) -> List[Point]:
    """Replace the Bézier curves of a subpath by straight moves.

    Gives exactly the points of ``inkex.bezier.cspsubdiv``, which is 8 to 20
    times slower because it creates objects for each calculation: a curve is
    halved until its handles are close enough to its chord.

    Args:
        knots: Handle before, position and handle after each knot, as in a
            subpath of ``inkex.paths.CubicSuperPath``.
        tolerance: Largest distance between a handle and the chord.

    Returns:
        Vertices, including the knots.
    """
    points = [(knots[0][1][0], knots[0][1][1])]
    for before, after in zip(knots, knots[1:]):
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = before[1], before[2], after[0], after[1]
        todo = [(x0, y0, x1, y1, x2, y2, x3, y3)]
        while todo:
            x0, y0, x1, y1, x2, y2, x3, y3 = todo.pop()
            if (
                _chord_distance(x1 - x0, y1 - y0, x1 - x3, y1 - y3, x3 - x0, y3 - y0)
                <= tolerance
                and _chord_distance(x2 - x0, y2 - y0, x2 - x3, y2 - y3, x3 - x0, y3 - y0)
                <= tolerance
            ):
                points.append((x3, y3))
                continue
            ax, ay = x0 + 0.5 * (x1 - x0), y0 + 0.5 * (y1 - y0)
            bx, by = x1 + 0.5 * (x2 - x1), y1 + 0.5 * (y2 - y1)
            cx, cy = x2 + 0.5 * (x3 - x2), y2 + 0.5 * (y3 - y2)
            dx, dy = ax + 0.5 * (bx - ax), ay + 0.5 * (by - ay)
            ex, ey = bx + 0.5 * (cx - bx), by + 0.5 * (cy - by)
            x, y = dx + 0.5 * (ex - dx), dy + 0.5 * (ey - dy)
            # The first half is popped first.
            todo.append((x, y, ex, ey, cx, cy, x3, y3))
            todo.append((x0, y0, ax, ay, dx, dy, x, y))
    return points


def _chord_distance(
    from_start_x: float,
    from_start_y: float,
    from_end_x: float,
    from_end_y: float,
    chord_x: float,
    chord_y: float,
) -> float:
    """Measure the distance between a handle and the chord of its curve.

    Args:
        from_start_x: Handle along X, from the start of the chord.
        from_start_y: Handle along Y, from the start of the chord.
        from_end_x: Handle along X, from the end of the chord.
        from_end_y: Handle along Y, from the end of the chord.
        chord_x: Chord along X.
        chord_y: Chord along Y.

    Returns:
        Distance to the nearest point of the chord, ends included.
    """
    along = from_start_x * chord_x + from_start_y * chord_y
    if along <= 0:
        return hypot(from_start_x, from_start_y)
    if chord_x * chord_x + chord_y * chord_y <= along:
        return hypot(from_end_x, from_end_y)
    return abs(chord_x * from_start_y - chord_y * from_start_x) / hypot(chord_x, chord_y)


def _comes_back(points: List[Vector2d]) -> bool:
    """Tell whether a polyline ends where it starts.

    A small gap is accepted, except in a dot smaller than this gap: its ends
    are near each other whatever its shape.

    Args:
        points: Vertices in machine millimetres.

    Returns:
        True for a closed contour.
    """
    gap = distance(points[0], points[-1])
    if len(points) < 3 or gap >= CLOSED_PATH_TOLERANCE:
        return False
    return gap == 0 or any(
        distance(points[0], point) >= CLOSED_PATH_TOLERANCE for point in points
    )
