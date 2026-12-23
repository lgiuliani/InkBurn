"""Containment between contours, used to cut holes before outlines."""

from typing import List

import numpy as np
from numpy.typing import NDArray

from models.path import PathSegment, PathType

_SAMPLES = 9
"""Points of a contour tested against a possible container."""


def _area(points: NDArray[np.float64]) -> float:
    """Absolute area of a closed polygon.

    Args:
        points: ``(n, 2)`` vertices.

    Returns:
        Area in square units.
    """
    x, y = (points - points[0]).T
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2.0


def _mostly_inside(samples: NDArray[np.float64], ring: NDArray[np.float64]) -> bool:
    """Check whether most sample points are inside a polygon (even-odd rule).

    A majority is used because contours may touch or slightly overlap.

    Args:
        samples: ``(n, 2)`` points to test.
        ring: ``(m, 2)`` polygon vertices.

    Returns:
        True when more than half of the points are inside.
    """
    x, y = samples[:, :1], samples[:, 1:]
    x1, y1 = ring.T
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    crosses = (y1 <= y) != (y2 <= y)
    rise = np.where(y2 == y1, 1.0, y2 - y1)
    inside = (crosses & (x < x1 + (y - y1) / rise * (x2 - x1))).sum(axis=1) % 2
    return int(inside.sum()) * 2 > len(samples)


def _sample(points: NDArray[np.float64]) -> NDArray[np.float64]:
    """Pick midpoints spread along a contour.

    Args:
        points: ``(n, 2)`` vertices.

    Returns:
        At most ``_SAMPLES`` points.
    """
    middles = (points[:-1] + points[1:]) / 2.0
    picks = np.linspace(0, len(middles) - 1, min(_SAMPLES, len(middles))).astype(int)
    return middles[picks]


def find_containers(segments: List[PathSegment]) -> List[List[int]]:
    """Find the closed contours that surround each segment.

    A container is always strictly larger than its content, so duplicated
    contours never wait for each other.

    Args:
        segments: Contours in machine millimetres.

    Returns:
        For each segment, the indices of the closed contours around it.
    """
    containers: List[List[int]] = [[] for _ in segments]
    if not segments:
        return containers
    arrays = [np.array([(p.x, p.y) for p in s.points]) for s in segments]
    lows = np.array([a.min(axis=0) for a in arrays])
    highs = np.array([a.max(axis=0) for a in arrays])
    areas = np.array(
        [
            _area(a) if s.path_type is PathType.CLOSED else 0.0
            for a, s in zip(arrays, segments)
        ]
    )
    for outer in np.flatnonzero(areas > 0):
        candidates = (
            (areas < areas[outer] * (1.0 - 1e-6))
            & (lows >= lows[outer]).all(axis=1)
            & (highs <= highs[outer]).all(axis=1)
        )
        for inner in np.flatnonzero(candidates):
            if _mostly_inside(_sample(arrays[inner]), arrays[outer]):
                containers[inner].append(int(outer))
    return containers


def order_inner_first(
    segments: List[PathSegment], containers: List[List[int]]
) -> List[PathSegment]:
    """Move each contour after its content, otherwise keeping the order.

    Args:
        segments: Contours in document order.
        containers: Result of :func:`find_containers`.

    Returns:
        Reordered contours.
    """
    contents: List[List[int]] = [[] for _ in segments]
    for inner, outers in enumerate(containers):
        for outer in outers:
            contents[outer].append(inner)
    # The deepest content comes first; every deeper level has more containers.
    ordered: List[int] = []
    done: set[int] = set()
    for idx in range(len(segments)):
        group = sorted(contents[idx], key=lambda i: -len(containers[i]))
        for item in (*group, idx):
            if item not in done:
                done.add(item)
                ordered.append(item)
    return [segments[i] for i in ordered]
