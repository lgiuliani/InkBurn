"""Containment between contours, used to cut holes before outlines."""

from typing import List

import numpy as np
from numpy.typing import NDArray

from models.path import PathSegment, PathType

_SCAN_LINES = 16
"""Lines across a contour used to measure its common area with another one."""

_SAMPLES = 16
"""Points of an open path tested against a possible container."""

_CONTACT = 0.01
"""Distance in mm by which contours that touch may overlap."""


def _area(points: NDArray[np.float64]) -> float:
    """Absolute area of a closed polygon.

    Args:
        points: ``(n, 2)`` vertices.

    Returns:
        Area in square units.
    """
    x, y = (points - points[0]).T
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2.0


def _crossings(ring: NDArray[np.float64], y: float) -> NDArray[np.float64]:
    """Find where a polygon crosses a horizontal line.

    Args:
        ring: ``(n, 2)`` polygon vertices.
        y: Height of the line.

    Returns:
        Sorted abscissas. The line is inside the polygon between the first and
        the second one, the third and the fourth one, and so on.
    """
    x1, y1 = ring.T
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    hit = (y1 <= y) != (y2 <= y)
    ratio = (y - y1[hit]) / (y2[hit] - y1[hit])
    return np.sort(x1[hit] + ratio * (x2[hit] - x1[hit]))


def _is_inside(x: NDArray[np.float64], crossings: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Tell which points of a line are inside a polygon (even-odd rule).

    Args:
        x: Abscissas on the line.
        crossings: Result of :func:`_crossings` for this line.

    Returns:
        One boolean per point.
    """
    return np.searchsorted(crossings, x) % 2 == 1


def _surrounds(outer: NDArray[np.float64], inner: NDArray[np.float64]) -> bool:
    """Check whether most of the area of a contour is inside another one.

    Contours that only touch have no common area, wherever their vertices are.
    When they cross, the side that holds more than half of *inner* decides.

    Args:
        outer: ``(n, 2)`` polygon vertices.
        inner: ``(m, 2)`` vertices of the smaller polygon.

    Returns:
        True when more than half of *inner* is inside *outer*.
    """
    low, high = inner[:, 1].min(), inner[:, 1].max()
    total = common = 0.0
    for step in range(_SCAN_LINES):
        y = low + (high - low) * (step + 0.5) / _SCAN_LINES
        inner_x, outer_x = _crossings(inner, y), _crossings(outer, y)
        bounds = np.sort(np.concatenate([inner_x, outer_x]))
        lengths = np.diff(bounds)
        middles = (bounds[:-1] + bounds[1:]) / 2.0
        filled = _is_inside(middles, inner_x)
        total += lengths[filled].sum()
        common += lengths[filled & _is_inside(middles, outer_x)].sum()
    return bool(common * 2.0 > total)


def _holds_line(outer: NDArray[np.float64], line: NDArray[np.float64]) -> bool:
    """Check whether most of the length of an open path is inside a contour.

    Args:
        outer: ``(n, 2)`` polygon vertices.
        line: ``(m, 2)`` points of the open path.

    Returns:
        True when more than half of the points spread along it are inside.
    """
    lengths = np.hypot(*np.diff(line, axis=0).T)
    along = np.concatenate([[0.0], np.cumsum(lengths)])
    places = along[-1] * (np.arange(_SAMPLES) + 0.5) / _SAMPLES
    xs, ys = (np.interp(places, along, axis) for axis in line.T)
    inside = [
        _is_inside(np.array([x]), _crossings(outer, y))[0] for x, y in zip(xs, ys)
    ]
    return sum(inside) * 2 > _SAMPLES


def find_containers(segments: List[PathSegment]) -> List[List[int]]:
    """Find the closed contours that surround each segment.

    A container is always strictly larger than its content, so duplicated
    contours never wait for each other. A contour that leaves the bounding box
    of another one is independent, even if both cross.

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
            & (lows >= lows[outer] - _CONTACT).all(axis=1)
            & (highs <= highs[outer] + _CONTACT).all(axis=1)
        )
        for inner in np.flatnonzero(candidates):
            holds = _surrounds if areas[inner] > 0 else _holds_line
            if holds(arrays[outer], arrays[inner]):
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
