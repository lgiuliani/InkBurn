"""Path extraction from SVG elements.

Flattens SVG shapes into polyline segments in machine space (millimetres,
Y axis up). Handles transforms and Bézier subdivision.
"""

import logging
from typing import Dict, List

from inkex import Path, ShapeElement, bezier
from inkex.transforms import Transform, Vector2d

from constants import CLOSED_PATH_TOLERANCE, CURVE_PRECISION
from models.path import PathSegment, PathType, distance

logger = logging.getLogger(__name__)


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
    superpath = path.to_superpath()
    bezier.cspsubdiv(superpath, curve_precision)
    segments: List[PathSegment] = []
    for subpath in superpath:
        if len(subpath) < 2:
            continue
        points = [Vector2d(pt[1][0], pt[1][1]) for pt in subpath]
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
