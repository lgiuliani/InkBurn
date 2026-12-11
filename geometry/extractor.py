"""Path extraction from SVG elements.

Flattens SVG shapes into polyline segments in machine space (millimetres,
Y axis up). Handles transforms and Bézier subdivision.
"""

import logging
from typing import Dict, List

from inkex import ShapeElement, bezier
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
        transform = self.machine_transform @ element.composed_transform()
        superpath = element.path.transform(transform).to_superpath()
        bezier.cspsubdiv(superpath, self.curve_precision)

        element_id = element.get("id") or ""
        element_type = element.tag_name or "unknown"
        segments: List[PathSegment] = []

        for subpath in superpath:
            if len(subpath) < 2:
                continue
            points = [Vector2d(pt[1][0], pt[1][1]) for pt in subpath]
            is_closed = (
                len(points) > 2
                and distance(points[0], points[-1]) < CLOSED_PATH_TOLERANCE
            )
            segments.append(
                PathSegment(
                    points=points,
                    element_id=element_id,
                    element_type=element_type,
                    path_type=PathType.CLOSED if is_closed else PathType.OPEN,
                )
            )
        return segments
