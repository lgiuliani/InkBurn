"""Tabs: short uncut bridges that hold a part in its sheet."""

from typing import List

from inkex.transforms import Vector2d

from models.path import PathSegment, PathType, distance


def add_tabs(
    segment: PathSegment, count: int, width: float, power: float
) -> PathSegment:
    """Leave evenly spaced gaps in a closed contour.

    The head follows the whole contour and the beam is off along the gaps.
    Small contours get fewer tabs, or none, so that at least half of their
    length is cut.

    Args:
        segment: Contour in machine millimetres.
        count: Number of tabs wanted.
        width: Length of each gap in mm.
        power: S value of the cut.

    Returns:
        Contour with one power per move, or *segment* itself without tabs.
    """
    if segment.path_type is not PathType.CLOSED or count <= 0 or width <= 0:
        return segment
    count = min(count, int(segment.length / (2.0 * width)))
    if count == 0:
        return segment
    pitch = segment.length / count
    edges = [
        (idx + 0.5) * pitch + side * width / 2.0
        for idx in range(count)
        for side in (-1, 1)
    ]

    points: List[Vector2d] = [segment.points[0]]
    powers: List[float] = [power]
    travelled, passed = 0.0, 0
    for start, end in zip(segment.points, segment.points[1:]):
        length = distance(start, end)
        while passed < len(edges) and edges[passed] < travelled + length:
            ratio = (edges[passed] - travelled) / length
            points.append(start + (end - start) * ratio)
            powers.append(0.0 if passed % 2 else power)
            passed += 1
        points.append(end)
        powers.append(0.0 if passed % 2 else power)
        travelled += length
    return PathSegment(
        points, segment.element_id, segment.element_type, segment.path_type,
        powers=powers,
    )
