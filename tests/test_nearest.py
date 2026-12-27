"""Tests for the fast search of the next path."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import math
import random
from typing import List, Tuple

import pytest
from inkex.transforms import Vector2d

from geometry import nearest
from geometry.nearest import NearestPoints
from geometry.optimizer import PathOptimizer
from models.path import PathSegment, PathType

Point = Tuple[float, float]


def _points(kind: str, count: int, rng: random.Random) -> List[Point]:
    """Draw points: spread, on a grid with many ties, or packed in a corner."""
    if kind == "grid":
        return [(float(rng.randrange(9)), float(rng.randrange(9))) for _ in range(count)]
    size = 0.01 if kind == "packed" else 100.0
    points = [(rng.uniform(0, size), rng.uniform(0, size)) for _ in range(count - 1)]
    return [*points, (400.0, 400.0)]


@pytest.mark.parametrize("kind", ["spread", "grid", "packed"])
def test_same_answer_as_comparing_every_point(kind: str) -> None:
    """Points are taken one by one, and some come back."""
    rng = random.Random(kind)
    points = _points(kind, 300, rng)
    tree = NearestPoints(points)
    active = set(range(300))
    for point in active:
        tree.activate(point)
    x, y = 0.0, 0.0
    while active:
        expected = min(
            active, key=lambda i: (math.hypot(points[i][0] - x, points[i][1] - y), i)
        )
        assert tree.nearest(x, y) == expected
        tree.deactivate(expected)
        active.remove(expected)
        if rng.random() < 0.3:
            back = rng.randrange(300)
            if back not in active:
                tree.activate(back)
                active.add(back)
        x, y = points[expected]
    assert tree.nearest(x, y) == -1


def _greedy(
    segments: List[PathSegment], containers: List[List[int]], can_reverse: bool
) -> List[Tuple[int, bool]]:
    """List the order and the reversals found by comparing every path."""
    left, order = set(range(len(segments))), []
    x, y = 0.0, 0.0
    while left:
        blocked = {outer for i in left for outer in containers[i]}
        choices = []
        for i in left - blocked:
            ends = [(False, segments[i].start_point)]
            if can_reverse:
                ends.append((True, segments[i].end_point))
            choices += [(math.hypot(p.x - x, p.y - y), rev, i) for rev, p in ends]
        _length, reverse, i = min(choices)
        order.append((i, reverse))
        left.remove(i)
        end = segments[i].start_point if reverse else segments[i].end_point
        x, y = end.x, end.y
    return order


@pytest.mark.parametrize("kind", ["spread", "grid", "packed"])
@pytest.mark.parametrize("can_reverse", [True, False])
def test_order_of_the_paths(kind: str, can_reverse: bool) -> None:
    """Inner paths come first, and the closest allowed one is next."""
    rng = random.Random(kind)
    starts, ends = _points(kind, 80, rng), _points(kind, 80, rng)
    segments = [
        PathSegment(
            points=[Vector2d(*a), Vector2d(*b)],
            element_id=str(i),
            element_type="path",
            path_type=PathType.OPEN,
        )
        for i, (a, b) in enumerate(zip(starts, ends))
    ]
    containers = [
        sorted({rng.randrange(i) for _ in range(rng.randrange(3))}) if i else []
        for i in range(80)
    ]
    result, _metrics = PathOptimizer().optimize(segments, can_reverse, containers)
    found = [
        (int(s.element_id), s.points[0] is not segments[int(s.element_id)].points[0])
        for s in result
    ]
    assert found == _greedy(segments, containers, can_reverse)


@pytest.mark.parametrize("kind", ["spread", "packed"])
def test_few_distances_are_measured(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fine fill must not compare each line with all the others."""
    calls = 0

    def count(x: float, y: float) -> float:
        """Count the distances."""
        nonlocal calls
        calls += 1
        return math.hypot(x, y)

    monkeypatch.setattr(nearest, "hypot", count)
    points = _points(kind, 4000, random.Random(1))
    tree = NearestPoints(points)
    for point in range(4000):
        tree.activate(point)
    x, y = 0.0, 0.0
    for _ in points:
        found = tree.nearest(x, y)
        tree.deactivate(found)
        x, y = points[found]
    assert calls < 4000 * 200
