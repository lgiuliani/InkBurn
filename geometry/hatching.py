"""Vector hatching (fill) algorithm for InkBurn extension.

Generates parallel hatch lines inside a closed polygon, used by
fill-type laser jobs to engrave the interior of shapes.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import List, Optional, Sequence, Tuple

from inkex.transforms import Vector2d

from models.path import PathSegment, PathType, distance

_EDGE_PRECISION = 0.001
"""Error in mm on the edge of a transparent part."""


def generate_hatch_lines(
    polygon: List[Vector2d],
    angle: float = 45.0,
    spacing: float = 0.5,
    alternate: bool = True,
) -> List[PathSegment]:
    """Generate parallel hatch lines inside a polygon.

    Uses a scanline approach: rotates the polygon by ``-angle``, casts
    horizontal scanlines at ``spacing`` intervals, intersects them with
    polygon edges, then rotates the intersection points back.

    Args:
        polygon: Ordered list of 2-D vertices forming a closed polygon.
        angle: Hatch angle in degrees (0 = horizontal).
        spacing: Distance between hatch lines in mm.
        alternate: If True, alternate directions for smoother travel.

    Returns:
        List of PathSegment instances representing hatch lines.
    """
    return generate_hatch_lines_for_polygons(
        [polygon],
        angle=angle,
        spacing=spacing,
        alternate=alternate,
    )


def generate_hatch_lines_for_polygons(
    polygons: List[List[Vector2d]],
    angle: float = 45.0,
    spacing: float = 0.5,
    alternate: bool = True,
    fill_rule: str = "evenodd",
) -> List[PathSegment]:
    """Generate hatch lines inside one compound filled shape.

    Multiple closed contours are scanned together so holes, such as the
    counter inside a letter O, remove hatch spans instead of becoming
    independently filled islands. The lines are centered in the shape, half a
    spacing or so from its edges.

    Args:
        polygons: Ordered contour vertex lists for one filled shape. SVG
            fills open contours too, as if they were closed.
        angle: Hatch angle in degrees (0 = horizontal).
        spacing: Distance between hatch lines in mm.
        alternate: If True, alternate directions for smoother travel.
        fill_rule: SVG fill rule, either ``evenodd`` or ``nonzero``.

    Returns:
        List of PathSegment instances representing hatch lines.
    """
    valid_polygons = [polygon for polygon in polygons if len(polygon) >= 3]
    if not valid_polygons or spacing <= 0:
        return []

    rad = math.radians(-angle)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    rotated_polygons = [
        [_rotate(pt, cos_a, sin_a) for pt in polygon]
        for polygon in valid_polygons
    ]
    rotated_points = [pt for polygon in rotated_polygons for pt in polygon]

    ys = [pt[1] for pt in rotated_points]
    y_min = min(ys)
    y_max = max(ys)

    edges = [
        edge
        for polygon in rotated_polygons
        for edge in _build_edges(polygon)
    ]

    segments: List[PathSegment] = []
    # Centered, so that a shape thinner than the spacing still gets a line.
    count = max(1, round((y_max - y_min) / spacing))
    first = (y_min + y_max - (count - 1) * spacing) / 2.0

    for line_idx in range(count):
        y = first + line_idx * spacing
        pairs = _scanline_spans(edges, y, fill_rule)

        if alternate and line_idx % 2 == 1:
            pairs = list(reversed(pairs))

        for x_start, x_end in pairs:
            p1 = _unrotate(x_start, y, cos_a, sin_a)
            p2 = _unrotate(x_end, y, cos_a, sin_a)
            points = [Vector2d(*p1), Vector2d(*p2)]
            if alternate and line_idx % 2 == 1:
                points.reverse()
            segments.append(
                PathSegment(
                    points=points,
                    element_id="hatch",
                    element_type="hatch",
                    path_type=PathType.OPEN,
                )
            )

    return segments


@dataclass(frozen=True, slots=True)
class FilledShape:
    """Contours of a filled shape, with the rule that tells its inside.

    Attributes:
        polygons: Contours in machine millimetres.
        fill_rule: SVG fill rule, either ``evenodd`` or ``nonzero``.
        is_clear: Tells whether the fill is transparent at a point, or None
            when it never is.
    """

    polygons: List[List[Vector2d]]
    fill_rule: str
    is_clear: Optional[Callable[[Vector2d], bool]] = None


HatchRow = List[Tuple[int, PathSegment]]
"""Visible parts of one line, with the index of the shape of each one."""


def generate_shared_rows(
    shapes: Sequence[FilledShape], angle: float, spacing: float
) -> List[HatchRow]:
    """Generate hatch lines that each cross all the shapes.

    Where shapes overlap, only the last one is kept, as on the screen. The
    lines are centered in the whole, so that a shape thinner than the spacing
    can be missed.

    Args:
        shapes: Filled shapes in paint order.
        angle: Hatch angle in degrees (0 = horizontal).
        spacing: Distance between hatch lines in mm.

    Returns:
        Lines that meet a shape, from one side to the other. All of them, and
        their parts, run in the same direction.
    """
    if not shapes or spacing <= 0:
        return []
    rad = math.radians(-angle)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    rotated = [
        [[_rotate(pt, cos_a, sin_a) for pt in polygon] for polygon in shape.polygons]
        for shape in shapes
    ]
    heights = [[y for polygon in shape for _, y in polygon] for shape in rotated]
    ranges = [(min(ys), max(ys)) for ys in heights]
    edges = [
        [edge for polygon in shape for edge in _build_edges(polygon)]
        for shape in rotated
    ]
    y_min = min(low for low, _ in ranges)
    y_max = max(high for _, high in ranges)
    count = max(1, round((y_max - y_min) / spacing))
    first = (y_min + y_max - (count - 1) * spacing) / 2.0

    rows: List[HatchRow] = []
    for line_idx in range(count):
        y = first + line_idx * spacing

        def is_clear(index: int, x: float, y: float = y) -> bool:
            """Tell whether a shape is transparent at a place on the line."""
            return shapes[index].is_clear(Vector2d(*_unrotate(x, y, cos_a, sin_a)))

        spans = [
            (*part, index)
            for index, (low, high) in enumerate(ranges)
            if low <= y <= high
            for span in _scanline_spans(edges[index], y, shapes[index].fill_rule)
            for part in (
                _opaque_spans(span, partial(is_clear, index), spacing)
                if shapes[index].is_clear
                else [span]
            )
        ]
        row = [
            (
                index,
                PathSegment(
                    points=[
                        Vector2d(*_unrotate(x_start, y, cos_a, sin_a)),
                        Vector2d(*_unrotate(x_end, y, cos_a, sin_a)),
                    ],
                    element_id="hatch",
                    element_type="hatch",
                ),
            )
            for x_start, x_end, index in _topmost_spans(spans)
        ]
        if row:
            rows.append(row)
    return rows


def join_row(parts: List[PathSegment]) -> PathSegment:
    """Join the parts of a line, with no power between them.

    Args:
        parts: Aligned segments in order, with their powers.

    Returns:
        One line with a power per point.
    """
    points: List[Vector2d] = []
    powers: List[float] = []
    for part in parts:
        values = part.powers or [part.power or 0.0] * len(part.points)
        if not points:
            points.append(part.points[0])
            powers.append(values[0])
        elif distance(points[-1], part.points[0]) > 1e-9:
            points.append(part.points[0])
            powers.append(0.0)
        points.extend(part.points[1:])
        powers.extend(values[1:])
    return PathSegment(
        points=points,
        element_id=parts[0].element_id,
        element_type=parts[0].element_type,
        powers=powers,
    )


# ------------------------------------------------------------------
# Internal geometry helpers
# ------------------------------------------------------------------


def _rotate(
    pt: Vector2d, cos_a: float, sin_a: float
) -> Tuple[float, float]:
    """Rotate a point around the origin.

    Args:
        pt: Point to rotate.
        cos_a: Precomputed cosine of the rotation angle.
        sin_a: Precomputed sine of the rotation angle.

    Returns:
        Rotated (x, y) tuple.
    """
    return (pt.x * cos_a - pt.y * sin_a, pt.x * sin_a + pt.y * cos_a)


def _unrotate(
    x: float, y: float, cos_a: float, sin_a: float
) -> Tuple[float, float]:
    """Reverse-rotate a point back to the original coordinate system.

    Args:
        x: X coordinate in rotated space.
        y: Y coordinate in rotated space.
        cos_a: Precomputed cosine of the rotation angle.
        sin_a: Precomputed sine of the rotation angle.

    Returns:
        Original (x, y) tuple.
    """
    return (x * cos_a + y * sin_a, -x * sin_a + y * cos_a)


def _build_edges(
    polygon: List[Tuple[float, float]],
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Build edge list from a polygon's vertices.

    Args:
        polygon: Ordered vertex list (rotated coordinates).

    Returns:
        List of (start, end) edge tuples.
    """
    return list(zip(polygon, polygon[1:] + polygon[:1]))


def _scanline_intersections(
    edges: List[Tuple[Tuple[float, float], Tuple[float, float]]],
    y: float,
) -> List[float]:
    """Find X intersections of a horizontal scanline with polygon edges.

    Args:
        edges: Polygon edge list.
        y: Y coordinate of the scanline.

    Returns:
        List of X coordinates where scanline crosses edges.
    """
    intersections: List[float] = []
    for (x1, y1), (x2, y2) in edges:
        if y1 == y2:
            continue
        if (y1 <= y < y2) or (y2 <= y < y1):
            t = (y - y1) / (y2 - y1)
            x = x1 + t * (x2 - x1)
            intersections.append(x)
    return intersections


def _scanline_spans(
    edges: List[Tuple[Tuple[float, float], Tuple[float, float]]],
    y: float,
    fill_rule: str,
) -> List[Tuple[float, float]]:
    """Return filled X spans for a scanline under the requested fill rule."""
    normalized = fill_rule.strip().lower().replace("-", "")
    if normalized == "nonzero":
        return _scanline_spans_nonzero(edges, y)
    return _scanline_spans_evenodd(edges, y)


def _scanline_spans_evenodd(
    edges: List[Tuple[Tuple[float, float], Tuple[float, float]]],
    y: float,
) -> List[Tuple[float, float]]:
    """Pair intersections using SVG's even-odd fill rule."""
    intersections = _scanline_intersections(edges, y)
    intersections.sort()
    return [
        (x_start, x_end)
        for x_start, x_end in zip(intersections[::2], intersections[1::2])
        if x_end > x_start
    ]


def _scanline_spans_nonzero(
    edges: List[Tuple[Tuple[float, float], Tuple[float, float]]],
    y: float,
) -> List[Tuple[float, float]]:
    """Build filled spans by accumulating winding crossings."""
    events: List[Tuple[float, int]] = []
    for (x1, y1), (x2, y2) in edges:
        if y1 == y2:
            continue
        if (y1 <= y < y2) or (y2 <= y < y1):
            t = (y - y1) / (y2 - y1)
            x = x1 + t * (x2 - x1)
            events.append((x, 1 if y2 > y1 else -1))

    events.sort(key=lambda event: event[0])

    spans: List[Tuple[float, float]] = []
    winding = 0
    span_start: Optional[float] = None
    idx = 0

    while idx < len(events):
        x = events[idx][0]
        delta = 0
        while idx < len(events) and events[idx][0] == x:
            delta += events[idx][1]
            idx += 1

        was_inside = winding != 0
        winding += delta
        is_inside = winding != 0

        if not was_inside and is_inside:
            span_start = x
        elif was_inside and not is_inside and span_start is not None:
            if x > span_start:
                spans.append((span_start, x))
            span_start = None

    return spans


def _opaque_spans(
    span: Tuple[float, float], is_clear: Callable[[float], bool], step: float
) -> List[Tuple[float, float]]:
    """Remove the transparent parts of a span.

    Args:
        span: Start and end.
        is_clear: Tells whether a place is transparent.
        step: Distance between two checks. A shorter part can be missed.

    Returns:
        Parts to engrave, in order.
    """
    start, end = span
    count = max(1, math.ceil((end - start) / step))
    places = [start + (end - start) * idx / count for idx in range(count + 1)]
    clear = [is_clear(place) for place in places]
    bounds = [] if clear[0] else [start]
    for idx in range(count):
        if clear[idx] == clear[idx + 1]:
            continue
        left, right = places[idx], places[idx + 1]
        while right - left > _EDGE_PRECISION:
            middle = (left + right) / 2.0
            if is_clear(middle) == clear[idx]:
                left = middle
            else:
                right = middle
        # The side to engrave, so that the edge itself is not transparent.
        bounds.append(right if clear[idx] else left)
    if not clear[-1]:
        bounds.append(end)
    return [(a, b) for a, b in zip(bounds[::2], bounds[1::2]) if b > a]


def _topmost_spans(
    spans: List[Tuple[float, float, int]],
) -> List[Tuple[float, float, int]]:
    """Keep the shape on top wherever spans overlap.

    Args:
        spans: Start, end and shape index; a higher index is above.

    Returns:
        Spans that do not overlap, in rising order.
    """
    edges = sorted({x for start, end, _ in spans for x in (start, end)})
    result: List[Tuple[float, float, int]] = []
    for start, end in zip(edges, edges[1:]):
        above = [index for low, high, index in spans if low <= start and end <= high]
        if not above:
            continue
        top = max(above)
        if result and result[-1][1:] == (start, top):
            result[-1] = (result[-1][0], end, top)
        else:
            result.append((start, end, top))
    return result
