"""Polyline simplification used to shrink G-code output.

Removes vertices that do not change the burnt result: points lying on the
straight line between their neighbours (within a tolerance) when the laser
power does not change across them.
"""

import math
from typing import List, Optional, Sequence, Tuple

from inkex.transforms import Vector2d

MAX_MERGED_POINTS = 64
"""Upper bound on vertices folded into one move (keeps the cost linear)."""


def _deviation(point: Vector2d, start: Vector2d, end: Vector2d) -> float:
    """Distance from *point* to segment ``start → end``.

    Points projecting outside the segment are measured to the nearest
    endpoint, so that back-tracking vertices are never dropped.

    Args:
        point: Point to test.
        start: Segment start.
        end: Segment end.

    Returns:
        Euclidean distance in the points' units.
    """
    dx, dy = end.x - start.x, end.y - start.y
    length_sq = dx * dx + dy * dy
    if length_sq == 0.0:
        return math.hypot(point.x - start.x, point.y - start.y)
    t = ((point.x - start.x) * dx + (point.y - start.y) * dy) / length_sq
    t = max(0.0, min(1.0, t))
    return math.hypot(point.x - (start.x + t * dx), point.y - (start.y + t * dy))


def _chord_fits(
    points: Sequence[Vector2d], anchor: int, end: int, tolerance: float
) -> bool:
    """Check that every vertex strictly between two indices lies on the chord.

    Args:
        points: Polyline vertices.
        anchor: Index of the chord start.
        end: Index of the chord end.
        tolerance: Maximum allowed deviation.

    Returns:
        True if all intermediate vertices are within *tolerance*.
    """
    return all(
        _deviation(points[k], points[anchor], points[end]) <= tolerance
        for k in range(anchor + 1, end)
    )


def simplify_polyline(
    points: Sequence[Vector2d],
    powers: Optional[Sequence[float]],
    tolerance: float,
) -> Tuple[List[Vector2d], Optional[List[float]]]:
    """Merge collinear, equal-power moves of a polyline.

    ``powers[i]`` is the power of the move that ends at ``points[i]``
    (``powers[0]`` is unused by the move itself and always kept).

    Args:
        points: Polyline vertices.
        powers: Optional per-vertex power, aligned with *points*.
        tolerance: Maximum deviation of a dropped vertex from the merged
            move, in the points' units.

    Returns:
        ``(points, powers)`` with redundant vertices removed; *powers* is
        ``None`` when the input had none.
    """
    if len(points) < 3:
        return list(points), list(powers) if powers is not None else None

    kept = [0]
    for idx in range(1, len(points) - 1):
        anchor = kept[-1]
        same_power = powers is None or powers[idx] == powers[idx + 1]
        can_merge = (
            same_power
            and idx + 1 - anchor <= MAX_MERGED_POINTS
            and _chord_fits(points, anchor, idx + 1, tolerance)
        )
        if not can_merge:
            kept.append(idx)
    kept.append(len(points) - 1)

    new_points = [points[i] for i in kept]
    new_powers = [powers[i] for i in kept] if powers is not None else None
    return new_points, new_powers
