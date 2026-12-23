"""Replacement of short moves by G2 and G3 arcs."""

import math
from dataclasses import dataclass
from typing import Iterator, Optional, Sequence, Tuple

from constants import ARC_TOLERANCE

_MIN_MOVES = 3
_MAX_MOVES = 200
_MIN_CHORD = 0.1
_MAX_RADIUS = 1000.0

Point = Tuple[float, float]


@dataclass(frozen=True, slots=True)
class Arc:
    """Arc of at most half a turn.

    Attributes:
        end: Index of the last point.
        center: Center of the circle.
        clockwise: Direction, with Y up.
    """

    end: int
    center: Point
    clockwise: bool


def _center(a: Point, b: Point, c: Point) -> Optional[Point]:
    """Find the center of the circle through three points.

    Args:
        a: First point.
        b: Second point.
        c: Third point.

    Returns:
        Center, or None for aligned points.
    """
    bx, by, cx, cy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    double_area = 2.0 * (bx * cy - by * cx)
    if abs(double_area) < 1e-9:
        return None
    b_sq, c_sq = bx * bx + by * by, cx * cx + cy * cy
    return (
        a[0] + (cy * b_sq - by * c_sq) / double_area,
        a[1] + (bx * c_sq - cx * b_sq) / double_area,
    )


def _fit(points: Sequence[Point], start: int, end: int) -> Optional[Arc]:
    """Fit one arc on consecutive moves.

    The circle goes exactly through both ends: GRBL rejects an arc whose
    start and end radii differ (error 33).

    Args:
        points: Rounded positions, as written in the G-code.
        start: Index of the first point.
        end: Index of the last point.

    Returns:
        Arc within tolerance of every move, or None.
    """
    if math.dist(points[start], points[end]) < _MIN_CHORD:
        return None
    center = _center(points[start], points[(start + end) // 2], points[end])
    if center is None:
        return None
    radius = math.dist(center, points[start])
    if radius > _MAX_RADIUS:
        return None
    cx, cy = center
    sweep = 0.0
    for a, b in zip(points[start:end], points[start + 1 : end + 1]):
        middle = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        if any(abs(math.dist(center, p) - radius) > ARC_TOLERANCE for p in (b, middle)):
            return None
        ax, ay, bx, by = a[0] - cx, a[1] - cy, b[0] - cx, b[1] - cy
        turn = math.atan2(ax * by - ay * bx, ax * bx + ay * by)
        if turn * sweep < 0:
            return None
        sweep += turn
    return Arc(end, center, sweep < 0) if abs(sweep) <= math.pi else None


def find_arcs(points: Sequence[Point], powers: Sequence[float]) -> Iterator[Optional[Arc]]:
    """Split a polyline into arcs and straight moves.

    Args:
        points: Rounded positions, as written in the G-code.
        powers: S value of the move ending at each point.

    Yields:
        An arc, or None for one straight move.
    """
    start, last = 0, len(points) - 1
    while start < last:
        best: Optional[Arc] = None
        power = powers[start + 1]
        for end in range(start + 1, min(last, start + _MAX_MOVES) + 1):
            if power == 0 or powers[end] != power:
                break
            if end - start < _MIN_MOVES:
                continue
            arc = _fit(points, start, end)
            if arc is None:
                break
            best = arc
        yield best
        start = best.end if best else start + 1
