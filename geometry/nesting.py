"""Containment between contours, used to cut holes before outlines."""

from typing import List, Tuple

import numpy as np
from numpy.typing import NDArray

from models.path import PathSegment, PathType

_SCAN_LINES = 16
"""Lines across a contour that does not cross the other one."""

_CELLS = 1_000_000
"""Pairs compared at a time, to bound the memory."""

_SAMPLES = 16
"""Points of an open path tested against a possible container."""

_AREA_LINES = 64
"""Lines across a contour that crosses itself used to measure its area."""

_BLOCK = 16
"""Consecutive edges whose bounding boxes are compared together."""

_CONTACT = 0.01
"""Distance in mm by which contours that touch may overlap."""


Crossings = Tuple[NDArray[np.float64], NDArray[np.bool_]]


def _area(points: NDArray[np.float64]) -> float:
    """Area that a contour fills.

    The usual formula subtracts the parts drawn in opposite directions: both
    halves of a figure of eight would cancel. The area is then measured along
    horizontal lines.

    Args:
        points: ``(n, 2)`` vertices.

    Returns:
        Area in square units.
    """
    x1, y1 = (points - points[0]).T
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    height = np.ptp(y1)
    ys = y1.min() + height * (np.arange(_AREA_LINES) + 0.5) / _AREA_LINES
    line, edge = np.nonzero((y1 <= ys[:, None]) != (y2 <= ys[:, None]))
    slope = (x2[edge] - x1[edge]) / (y2[edge] - y1[edge])
    xs = x1[edge] + (ys[line] - y1[edge]) * slope
    order = np.lexsort((xs, line))
    # Each line starts and ends outside, so the turns add up to 0 between two.
    turns = np.cumsum(np.where(y2 > y1, 1, -1)[edge][order])[:-1]
    widths = np.diff(xs[order])
    seen = turns[widths > _CONTACT]
    if seen.size and (seen.min() < 0 < seen.max() or abs(seen).max() > 1):
        return float(widths[turns != 0].sum() * height / _AREA_LINES)
    return abs(float(np.dot(x1, y2) - np.dot(y1, x2))) / 2.0


def _crossings(ring: NDArray[np.float64], y: float) -> Crossings:
    """Find where a polygon crosses a horizontal line.

    Args:
        ring: ``(n, 2)`` polygon vertices.
        y: Height of the line.

    Returns:
        Sorted abscissas, and whether the line is inside the polygon before
        the first one, then after each one.
    """
    below = ring[:, 1] <= y
    start = np.flatnonzero(below != np.concatenate([below[1:], below[:1]]))
    x1, y1 = ring[start].T
    x2, y2 = ring[(start + 1) % len(ring)].T
    xs = x1 + (y - y1) / (y2 - y1) * (x2 - x1)
    order = np.argsort(xs)
    turns = np.cumsum(np.where(y2 > y1, 1, -1)[order])
    return xs[order], np.concatenate([[False], turns != 0])


def _is_inside(x: NDArray[np.float64], crossings: Crossings) -> NDArray[np.bool_]:
    """Tell which points of a line are inside a polygon.

    The nonzero rule is the one of the path operations of Inkscape: the middle
    of a star drawn with crossing lines is inside.

    Args:
        x: Abscissas on the line.
        crossings: Result of :func:`_crossings` for this line.

    Returns:
        One boolean per point.
    """
    places, filled = crossings
    return filled[np.searchsorted(places, x)]


def _edges(ring: NDArray[np.float64], low: float, high: float) -> NDArray[np.float64]:
    """List the edges of a polygon that meet a horizontal band.

    Args:
        ring: ``(n, 2)`` vertices.
        low: Bottom of the band.
        high: Top of the band.

    Returns:
        ``(m, 4)`` array: both ends of each edge.
    """
    edges = np.concatenate([ring, np.roll(ring, -1, axis=0)], axis=1)
    y1, y2 = edges[:, 1], edges[:, 3]
    return edges[(np.maximum(y1, y2) >= low) & (np.minimum(y1, y2) <= high)]


def _blocks(edges: NDArray[np.float64]) -> Tuple[NDArray[np.float64], ...]:
    """Group consecutive edges, to compare their bounding boxes first.

    Args:
        edges: ``(m, 4)`` edges.

    Returns:
        ``(b, _BLOCK, 4)`` edges, the last one being repeated to fill its
        block, then the lowest and the highest corner of each block.
    """
    count = -(-len(edges) // _BLOCK) * _BLOCK
    blocks = edges[np.minimum(np.arange(count), len(edges) - 1)]
    blocks = blocks.reshape(-1, _BLOCK, 4)
    ends = blocks.reshape(len(blocks), -1, 2)
    return blocks, ends.min(axis=1), ends.max(axis=1)


def _meeting_heights(
    outer: NDArray[np.float64], inner: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Find where the edges of two polygons cross.

    Args:
        outer: Edges of the first polygon.
        inner: Edges of the second one.

    Returns:
        Ordinates of the crossings, empty when a polygon is on one side of the
        other. Parallel edges do not count.
    """
    if not len(outer) or not len(inner):
        return np.empty(0)
    outer, outer_low, outer_high = _blocks(outer)
    inner, inner_low, inner_high = _blocks(inner)
    first, second = np.nonzero(
        (
            (outer_low[:, None] <= inner_high) & (outer_high[:, None] >= inner_low)
        ).all(axis=2)
    )
    found = [np.empty(0)]
    size = _CELLS // _BLOCK**2
    for start in range(0, len(first), size):
        one = outer[first[start : start + size], :, None]
        two = inner[second[start : start + size], None]
        step, other = two[..., 2:] - two[..., :2], one[..., 2:] - one[..., :2]
        gap = one[..., :2] - two[..., :2]
        cross = step[..., 0] * other[..., 1] - step[..., 1] * other[..., 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            along = (gap[..., 0] * other[..., 1] - gap[..., 1] * other[..., 0]) / cross
            across = (gap[..., 0] * step[..., 1] - gap[..., 1] * step[..., 0]) / cross
        hit = (along >= 0) & (along <= 1) & (across >= 0) & (across <= 1)
        pair, _, edge = np.nonzero(hit)
        found.append(two[pair, 0, edge, 1] + along[hit] * step[pair, 0, edge, 1])
    return np.concatenate(found)


def _common_areas(
    outer: NDArray[np.float64],
    inner: NDArray[np.float64],
    ys: NDArray[np.float64],
    heights: NDArray[np.float64],
) -> Tuple[float, float]:
    """Measure a polygon, and its part inside another one, along lines.

    Args:
        outer: Edges of the other polygon.
        inner: Edges of the measured polygon.
        ys: Height of each horizontal line.
        heights: Height that each line stands for.

    Returns:
        Area of the inner polygon, and the part of it inside the outer one.
    """
    x1, y1, x2, y2 = np.concatenate([outer, inner]).T
    is_inner = np.arange(len(x1)) >= len(outer)
    direction = np.where(y2 > y1, 1, -1)
    total = common = 0.0
    size = max(1, _CELLS // len(x1))
    for first in range(0, len(ys), size):
        rows = ys[first : first + size]
        line, edge = np.nonzero((y1 <= rows[:, None]) != (y2 <= rows[:, None]))
        slope = (x2[edge] - x1[edge]) / (y2[edge] - y1[edge])
        xs = x1[edge] + (rows[line] - y1[edge]) * slope
        order = np.lexsort((xs, line))
        edge, line = edge[order], line[order]
        # Each line starts and ends outside, so the turns add up to 0 between two.
        turns = np.where(is_inner[edge], direction[edge], 0).cumsum()[:-1]
        others = np.where(is_inner[edge], 0, direction[edge]).cumsum()[:-1]
        areas = np.diff(xs[order]) * heights[first : first + size][line[:-1]]
        total += areas[turns != 0].sum()
        common += areas[(turns != 0) & (others != 0)].sum()
    return total, common


def _compare_boxes(
    outer: NDArray[np.float64], lows: NDArray[np.float64], highs: NDArray[np.float64]
) -> Tuple[NDArray[np.bool_], NDArray[np.bool_]]:
    """Compare a polygon with many bounding boxes at once.

    Most contours of a drawing are far from the edges of the others: their box is
    then completely inside or outside, and nothing has to be measured.

    Args:
        outer: ``(n, 2)`` polygon vertices.
        lows: ``(k, 2)`` lowest corner of each box.
        highs: ``(k, 2)`` highest corner of each box.

    Returns:
        Two flags per box: an edge may meet it, and its lowest corner is inside.
    """
    ends = np.roll(outer, -1, axis=0)
    edge_lows, edge_highs = np.minimum(outer, ends), np.maximum(outer, ends)
    (x1, y1), (x2, y2) = outer.T, ends.T
    direction = np.where(y2 > y1, 1, -1)
    rise = np.where(y2 == y1, 1.0, y2 - y1)
    met = np.empty(len(lows), dtype=np.bool_)
    inside = np.empty(len(lows), dtype=np.bool_)
    size = max(1, _CELLS // len(outer))
    for first in range(0, len(lows), size):
        part = slice(first, first + size)
        low, high = lows[part, None], highs[part, None]
        met[part] = (
            (edge_lows[:, 0] <= high[..., 0])
            & (edge_highs[:, 0] >= low[..., 0])
            & (edge_lows[:, 1] <= high[..., 1])
            & (edge_highs[:, 1] >= low[..., 1])
        ).any(axis=1)
        x, y = low[..., 0], low[..., 1]
        crossed = (y1 <= y) != (y2 <= y)
        left = x1 + (y - y1) * (x2 - x1) / rise < x
        inside[part] = np.where(crossed & left, direction, 0).sum(axis=1) != 0
    return met, inside


def _surrounds(outer: NDArray[np.float64], inner: NDArray[np.float64]) -> bool:
    """Check whether most of the area of a contour is inside another one.

    Contours that only touch have no common area, wherever their vertices are.
    When they cross, the side that holds more than half of *inner* decides.
    The area is then cut at every vertex and crossing: between two cuts the
    widths change evenly, so the middle line gives the exact area. A few lines
    are enough for contours that do not cross.

    Args:
        outer: ``(n, 2)`` polygon vertices.
        inner: ``(m, 2)`` vertices of the smaller polygon.

    Returns:
        True when more than half of *inner* is inside *outer*.
    """
    low, high = inner[:, 1].min(), inner[:, 1].max()
    outer_edges, inner_edges = _edges(outer, low, high), _edges(inner, low, high)
    crossings = _meeting_heights(outer_edges, inner_edges)
    if crossings.size:
        heights = np.concatenate(
            [crossings, outer_edges[:, 1], outer_edges[:, 3], inner[:, 1]]
        )
        cuts = np.unique(np.clip(heights, low, high))
    else:
        cuts = np.linspace(low, high, _SCAN_LINES + 1)
    total, common = _common_areas(
        outer_edges, inner_edges, (cuts[:-1] + cuts[1:]) / 2.0, np.diff(cuts)
    )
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
    from_left = np.argsort(lows[:, 0])
    lefts = lows[from_left, 0]
    for outer in np.flatnonzero(areas > 0):
        low, high = lows[outer] - _CONTACT, highs[outer] + _CONTACT
        near = from_left[slice(*np.searchsorted(lefts, (low[0], high[0])))]
        candidates = near[
            (areas[near] < areas[outer] * (1.0 - 1e-6))
            & (lows[near] >= low).all(axis=1)
            & (highs[near] <= high).all(axis=1)
        ]
        if not candidates.size:
            continue
        met, inside = _compare_boxes(arrays[outer], lows[candidates], highs[candidates])
        for inner, is_met, is_inside in zip(candidates, met, inside):
            if areas[inner] == 0:
                held = _holds_line(arrays[outer], arrays[inner])
            elif is_met:
                held = _surrounds(arrays[outer], arrays[inner])
            else:
                held = bool(is_inside)
            if held:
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
