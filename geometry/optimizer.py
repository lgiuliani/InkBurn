"""Path optimization algorithms for reducing travel distance.

Uses a greedy nearest-neighbour heuristic to reorder path segments,
optionally reverses open paths and re-seats closed loops on the vertex nearest
to the laser head.
"""

import logging
import math
from typing import List, Optional, Tuple

from inkex.transforms import Vector2d

from geometry.nearest import NearestPoints
from models.path import OptimizationMetrics, PathSegment, PathType, distance

logger = logging.getLogger(__name__)


def rotate_closed_loop(segment: PathSegment, position: Vector2d) -> PathSegment:
    """Restart a closed loop at the vertex nearest to *position*.

    Args:
        segment: Closed path segment (first point equals last point).
        position: Current laser head position.

    Returns:
        A segment tracing the same loop from the nearest vertex, or
        *segment* itself when it already starts there.
    """
    best = _nearest_vertex(segment.points, position)
    if best == 0:
        return segment
    ring = segment.points[:-1]
    points = ring[best:] + ring[:best]
    powers = None
    if segment.powers is not None:
        # The closing move ends at the first vertex of the ring.
        ring_powers = [segment.powers[-1], *segment.powers[1:-1]]
        powers = [*ring_powers[best:], *ring_powers[:best], ring_powers[best]]
    return PathSegment(
        points=[*points, points[0]],
        element_id=segment.element_id,
        element_type=segment.element_type,
        path_type=segment.path_type,
        power=segment.power,
        powers=powers,
    )


def _nearest_vertex(points: List[Vector2d], position: Vector2d) -> int:
    """Find the vertex of a closed loop nearest to a position.

    Args:
        points: Vertices, the last one being the same as the first.
        position: Current laser head position.

    Returns:
        Index of the vertex, the first one when several are as close.
    """
    x, y = position.x, position.y
    nearest, shortest = 0, math.inf
    for idx in range(len(points) - 1):
        point = points[idx]
        # Most vertices are ruled out by one axis alone.
        dx = abs(point.x - x)
        if dx < shortest:
            length = math.hypot(dx, point.y - y)
            if length < shortest:
                nearest, shortest = idx, length
    return nearest


class PathOptimizer:
    """Optimizes path order and direction to minimize travel distance.

    Attributes:
        start_position: Laser position before the first segment.
    """

    def __init__(self, start_position: Vector2d | None = None) -> None:
        """Initialize path optimizer.

        Args:
            start_position: Starting position (machine origin if omitted).
        """
        self.start_position = start_position or Vector2d(0.0, 0.0)

    def optimize(
        self,
        segments: List[PathSegment],
        enable_direction_optimization: bool = True,
        containers: Optional[List[List[int]]] = None,
    ) -> Tuple[List[PathSegment], OptimizationMetrics]:
        """Optimize path order using a greedy nearest-neighbour search.

        Args:
            segments: Path segments to optimize.
            enable_direction_optimization: Reverse open paths and re-seat
                closed loops when it shortens travel.
            containers: For each segment, the indices of the segments that
                must come after it (see ``geometry.nesting``).

        Returns:
            Tuple of (optimized segments, metrics).
        """
        metrics = OptimizationMetrics()
        if not segments:
            return [], metrics

        metrics.original_travel_distance = travel_distance(
            segments, self.start_position
        )

        count = len(segments)
        containers = containers or [[] for _ in segments]
        pending = [0] * count
        for outers in containers:
            for outer in outers:
                pending[outer] += 1

        # Point i is the start of segment i, and point count + i its end.
        points = NearestPoints(
            [(s.start_point.x, s.start_point.y) for s in segments]
            + [(s.end_point.x, s.end_point.y) for s in segments]
        )
        entries = [
            (idx, count + idx)
            if enable_direction_optimization and s.path_type is PathType.OPEN
            else (idx,)
            for idx, s in enumerate(segments)
        ]
        for idx in range(count):
            if not pending[idx]:
                for point in entries[idx]:
                    points.activate(point)

        position = self.start_position
        optimized: List[PathSegment] = []
        for _ in range(count):
            nearest = points.nearest(position.x, position.y)
            idx = nearest % count
            for point in entries[idx]:
                points.deactivate(point)
            for outer in containers[idx]:
                pending[outer] -= 1
                if not pending[outer]:
                    for point in entries[outer]:
                        points.activate(point)

            segment = segments[idx]
            if nearest >= count:
                segment = segment.reverse()
                metrics.paths_reversed += 1
            elif (
                enable_direction_optimization
                and segment.path_type is PathType.CLOSED
            ):
                segment = rotate_closed_loop(segment, position)

            optimized.append(segment)
            position = segment.end_point

        metrics.optimized_travel_distance = travel_distance(
            optimized, self.start_position
        )
        return optimized, metrics


def travel_distance(segments: List[PathSegment], start_pos: Vector2d) -> float:
    """Calculate total travel (laser off) distance for a segment sequence.

    Args:
        segments: Ordered list of segments.
        start_pos: Starting position.

    Returns:
        Total travel distance.
    """
    if not segments:
        return 0.0
    total = distance(start_pos, segments[0].start_point)
    for current, following in zip(segments, segments[1:]):
        total += distance(current.end_point, following.start_point)
    return total
