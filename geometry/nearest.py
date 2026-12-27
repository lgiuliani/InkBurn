"""Search of the nearest point among points that come and go."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from math import hypot, inf
from typing import List, Tuple

import numpy as np

_LEAF_SIZE = 8


@dataclass(slots=True)
class _Node:
    """Group of neighbouring points.

    Attributes:
        box: Left, bottom, right and top of its points.
        parent: Position of the group that holds this one, -1 for the first.
        children: Positions of its two halves, empty for a leaf.
        count: Number of active points.
        active: Active points of a leaf.
    """

    box: Tuple[float, float, float, float]
    parent: int
    children: Tuple[int, ...] = ()
    count: int = 0
    active: List[int] = field(default_factory=list)

    def distance(self, x: float, y: float) -> float:
        """Get the distance from a point to the box, 0 inside."""
        left, bottom, right, top = self.box
        return hypot(max(left - x, 0.0, x - right), max(bottom - y, 0.0, y - top))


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
        self._nodes: List[_Node] = []
        self._leaf_of = [0] * len(self._points)
        coordinates = np.array(self._points)
        todo = [(np.arange(len(self._points)), -1)]
        while todo:
            members, parent = todo.pop()
            position = len(self._nodes)
            low = coordinates[members].min(axis=0)
            high = coordinates[members].max(axis=0)
            self._nodes.append(_Node((*low.tolist(), *high.tolist()), parent))
            if parent >= 0:
                self._nodes[parent].children += (position,)
            if len(members) <= _LEAF_SIZE:
                for member in members.tolist():
                    self._leaf_of[member] = position
                continue
            axis = int(np.argmax(high - low))
            middle = len(members) // 2
            order = np.argpartition(coordinates[members, axis], middle)
            todo.append((members[order[:middle]], position))
            todo.append((members[order[middle:]], position))

    def activate(self, point: int) -> None:
        """Make a point available.

        Args:
            point: Index of an inactive point.
        """
        self._nodes[self._leaf_of[point]].active.append(point)
        self._count(point, 1)

    def deactivate(self, point: int) -> None:
        """Take a point away.

        Args:
            point: Index of an active point.
        """
        self._nodes[self._leaf_of[point]].active.remove(point)
        self._count(point, -1)

    def _count(self, point: int, change: int) -> None:
        """Update the number of active points of every group of a point."""
        position = self._leaf_of[point]
        while position >= 0:
            self._nodes[position].count += change
            position = self._nodes[position].parent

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
        stack = [(0.0, 0)]
        while stack:
            gap, position = stack.pop()
            if gap > best:
                continue
            node = self._nodes[position]
            for point in node.active:
                px, py = self._points[point]
                length = hypot(px - x, py - y)
                if length < best or (length == best and point < found):
                    best, found = length, point
            halves = [
                (self._nodes[child].distance(x, y), child)
                for child in node.children
                if self._nodes[child].count
            ]
            # The closest half is popped first and rules out most of the other.
            stack.extend(sorted(halves, reverse=True))
        return found
