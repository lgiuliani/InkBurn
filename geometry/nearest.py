"""Search of the nearest point among points that come and go."""

from collections.abc import Sequence
from math import hypot, inf
from typing import List, Tuple

import numpy as np
from numpy.typing import NDArray

_LEAF_SIZE = 8

Box = Tuple[float, float, float, float]
"""Left, bottom, right and top."""


def _build(coordinates: NDArray[np.float64]) -> Tuple[List[Box], List[List[int]]]:
    """Halve a set of points until the groups are small, one level at a time.

    Args:
        coordinates: ``(n, 2)`` points.

    Returns:
        Bounding box of each group, the halves of group ``i`` being ``2 i + 1``
        and ``2 i + 2``, then the points of each group of the last level.
    """
    order = np.arange(len(coordinates))
    starts = np.array([0])
    boxes: List[Box] = []
    while True:
        lows = np.minimum.reduceat(coordinates[order], starts)
        highs = np.maximum.reduceat(coordinates[order], starts)
        boxes += map(tuple, np.concatenate([lows, highs], axis=1).tolist())
        sizes = np.diff(starts, append=len(order))
        if sizes.max() <= _LEAF_SIZE:
            return boxes, [part.tolist() for part in np.split(order, starts[1:])]
        group = np.repeat(np.arange(len(starts)), sizes)
        longest = np.argmax(highs - lows, axis=1)
        order = order[np.lexsort((coordinates[order, longest[group]], group))]
        starts = np.stack([starts, starts + sizes // 2], axis=1).ravel()


class NearestPoints:
    """K-d tree whose points are switched on and off.

    Comparing every pair of points takes minutes with the tens of thousands
    of lines of a fine fill; the tree only looks at the close ones.
    """

    def __init__(self, points: Sequence[Tuple[float, float]]) -> None:
        """Build the tree, with every point inactive.

        Args:
            points: Coordinates, at least one pair.
        """
        self._points = [(float(x), float(y)) for x, y in points]
        self._boxes, leaves = _build(np.array(self._points))
        self._first_leaf = len(self._boxes) - len(leaves)
        self._leaf_of = [0] * len(self._points)
        for leaf, members in enumerate(leaves, self._first_leaf):
            for member in members:
                self._leaf_of[member] = leaf
        self._active: List[List[int]] = [[] for _ in leaves]
        # Active points of a leaf, or halves of a larger group that have some.
        self._counts = [0] * len(self._boxes)

    def activate(self, point: int) -> None:
        """Make a point available.

        Args:
            point: Index of an inactive point.
        """
        group, counts = self._leaf_of[point], self._counts
        self._active[group - self._first_leaf].append(point)
        counts[group] += 1
        while group and counts[group] == 1:
            group = (group - 1) // 2
            counts[group] += 1

    def deactivate(self, point: int) -> None:
        """Take a point away.

        Args:
            point: Index of an active point.
        """
        group, counts = self._leaf_of[point], self._counts
        self._active[group - self._first_leaf].remove(point)
        counts[group] -= 1
        while group and not counts[group]:
            group = (group - 1) // 2
            counts[group] -= 1

    def _gap(self, group: int, x: float, y: float) -> float:
        """Get the distance to the box of a group, infinite without active point."""
        if not self._counts[group]:
            return inf
        left, bottom, right, top = self._boxes[group]
        dx = left - x if x < left else x - right if x > right else 0.0
        dy = bottom - y if y < bottom else y - top if y > top else 0.0
        return hypot(dx, dy) if dx and dy else dx or dy

    def nearest(self, x: float, y: float) -> int:
        """Find the active point closest to a position.

        Args:
            x: Position along X.
            y: Position along Y.

        Returns:
            Index of the point, the lowest one when several are as close, or
            -1 when no point is active.
        """
        best, found = inf, -1
        if not self._counts[0]:
            return found
        points, first_leaf = self._points, self._first_leaf
        stack = [(0.0, 0)]
        while stack:
            gap, group = stack.pop()
            if gap > best:
                continue
            # The closest half comes first and rules out most of the other.
            while group < first_leaf:
                near, far = 2 * group + 1, 2 * group + 2
                gap, other = self._gap(near, x, y), self._gap(far, x, y)
                if other < gap:
                    near, far, gap, other = far, near, other, gap
                if other <= best and other < inf:
                    stack.append((other, far))
                if gap > best:
                    break
                group = near
            else:
                for point in self._active[group - first_leaf]:
                    px, py = points[point]
                    length = hypot(px - x, py - y)
                    if length < best or (length == best and point < found):
                        best, found = length, point
        return found
