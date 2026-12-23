"""Tests that powers follow their move when a segment is reordered."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from inkex.transforms import Vector2d

from geometry.optimizer import rotate_closed_loop
from models.path import PathSegment, PathType


def _moves(segment: PathSegment) -> set[tuple[frozenset[tuple[float, float]], float]]:
    """Each move as its two ends, whatever the direction, and its power."""
    points = [(p.x, p.y) for p in segment.points]
    return {
        (frozenset(ends), power)
        for ends, power in zip(zip(points, points[1:]), segment.powers[1:])
    }


def test_reverse_keeps_the_power_of_each_move() -> None:
    """``powers[i]`` belongs to the move that ends at ``points[i]``."""
    points = [Vector2d(x, 0) for x in (0, 1, 3, 6)]
    line = PathSegment(points, "a", "path", powers=[0, 10, 20, 30])
    assert _moves(line.reverse()) == _moves(line)
    assert line.reverse().powers[1:] == [30, 20, 10]


def test_rotated_loop_keeps_the_power_of_each_move() -> None:
    """The closing move keeps its own power."""
    points = [Vector2d(*p) for p in ((0, 0), (5, 0), (5, 5), (0, 5), (0, 0))]
    loop = PathSegment(points, "a", "path", PathType.CLOSED, powers=[0, 1, 2, 3, 4])
    rotated = rotate_closed_loop(loop, Vector2d(5, 5))
    assert (rotated.points[0].x, rotated.points[0].y) == (5, 5)
    assert _moves(rotated) == _moves(loop)
