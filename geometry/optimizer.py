"""Path optimization algorithms for reducing travel distance.

Uses a greedy nearest-neighbour heuristic (vectorised with numpy) to
reorder path segments, optionally reverses open paths and re-seats closed
loops on the vertex nearest to the laser head.
"""

import logging
from typing import List, Optional, Tuple

import numpy as np
from inkex.transforms import Vector2d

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
    ring = segment.points[:-1]
    best = min(range(len(ring)), key=lambda i: distance(position, ring[i]))
    if best == 0:
        return segment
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

        metrics.original_engrave_distance = sum(s.length for s in segments)
        metrics.original_travel_distance = travel_distance(
            segments, self.start_position
        )

        starts = np.array([(s.start_point.x, s.start_point.y) for s in segments])
        ends = np.array([(s.end_point.x, s.end_point.y) for s in segments])
        reversible = np.array(
            [
                enable_direction_optimization and s.path_type is PathType.OPEN
                for s in segments
            ]
        )
        remaining = np.ones(len(segments), dtype=bool)
        containers = containers or [[] for _ in segments]
        pending = np.zeros(len(segments), dtype=int)
        for outers in containers:
            pending[outers] += 1
        position = self.start_position
        optimized: List[PathSegment] = []

        for _ in range(len(segments)):
            here = np.array((position.x, position.y))
            available = remaining & (pending == 0)
            d_start = np.where(available, np.hypot(*(starts - here).T), np.inf)
            d_end = np.where(
                available & reversible, np.hypot(*(ends - here).T), np.inf
            )
            idx_start = int(np.argmin(d_start))
            idx_end = int(np.argmin(d_end))
            reverse = d_end[idx_end] < d_start[idx_start]
            idx = idx_end if reverse else idx_start
            remaining[idx] = False
            pending[containers[idx]] -= 1

            segment = segments[idx]
            if reverse:
                segment = segment.reverse()
                metrics.paths_reversed += 1
            elif (
                enable_direction_optimization
                and segment.path_type is PathType.CLOSED
            ):
                segment = rotate_closed_loop(segment, position)

            optimized.append(segment)
            position = segment.end_point

        metrics.optimized_engrave_distance = sum(s.length for s in optimized)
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
