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
from geometry.nesting import find_containers
from geometry.optimizer import PathOptimizer, rotate_closed_loop, travel_distance
from models.path import PathSegment, PathType, distance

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


def test_groups_of_points_that_come_back() -> None:
    """Groups are counted again when they were empty for a while."""
    rng = random.Random(5)
    points = _points("spread", 200, rng)
    tree = NearestPoints(points)
    for _ in range(3):
        assert tree.nearest(0, 0) == -1
        for point in range(200):
            tree.activate(point)
        for point in rng.sample(range(200), 200):
            assert tree.nearest(*points[point]) == point
            tree.deactivate(point)


def test_single_point_and_equal_points() -> None:
    """The tree cannot separate points at the same place."""
    for count in (1, 40):
        tree = NearestPoints([(3.0, 4.0)] * count)
        for point in reversed(range(count)):
            tree.activate(point)
        assert [tree.nearest(0, 0) for _ in range(2)] == [0, 0]


def _loop(rng: random.Random, name: str) -> PathSegment:
    """Closed contour with a power for each move, on a grid with many ties."""
    x, y = rng.randrange(60), rng.randrange(60)
    ring = [
        Vector2d(x + rng.randrange(8), y + rng.randrange(8))
        for _ in range(rng.randint(3, 30))
    ]
    powers = [float(rng.randrange(1000)) for _ in range(len(ring) + 1)]
    return PathSegment(
        [*ring, ring[0]], name, "path", PathType.CLOSED, powers=powers
    )


def _burnt(segment: PathSegment) -> list[tuple[Point, Point, float]]:
    """List the moves of a contour with their power, in any order."""
    corners = [point.to_tuple() for point in segment.points]
    assert segment.powers is not None
    return sorted(zip(corners, corners[1:], segment.powers[1:]))


def test_loops_start_at_the_first_nearest_vertex() -> None:
    """Same vertex as measuring every distance, and same moves at the same power."""
    rng = random.Random(8)
    for _ in range(300):
        loop = _loop(rng, "loop")
        position = Vector2d(rng.randrange(70), rng.randrange(70))
        ring = loop.points[:-1]
        best = min(range(len(ring)), key=lambda i: distance(position, ring[i]))
        turned = rotate_closed_loop(loop, position)
        assert turned.points[0] is ring[best]
        assert turned.points[-1] is turned.points[0]
        assert _burnt(turned) == _burnt(loop)
        assert (turned is loop) == (best == 0)


@pytest.mark.parametrize("seed", range(3))
def test_travel_is_the_one_of_the_plain_search(seed: int) -> None:
    """Loops and lines: the same way as comparing all of them, never longer."""
    rng = random.Random(seed)
    segments = [_loop(rng, str(i)) for i in range(60)]
    for i in range(60, 90):
        ends = [Vector2d(rng.randrange(70), rng.randrange(70)) for _ in range(2)]
        segments.append(PathSegment(ends, str(i), "path", powers=[0.0, 500.0]))
    containers = find_containers(segments)
    result, metrics = PathOptimizer().optimize(segments, containers=containers)

    left, position, expected = set(range(90)), Vector2d(0, 0), []
    while left:
        blocked = {outer for i in left for outer in containers[i]}
        choices = [
            (distance(position, end), side * 90 + i)
            for i in left - blocked
            for side, end in enumerate((segments[i].start_point, segments[i].end_point))
            if side == 0 or segments[i].path_type is PathType.OPEN
        ]
        chosen = min(choices)[1]
        segment = segments[chosen % 90]
        if chosen >= 90:
            segment = segment.reverse()
        elif segment.path_type is PathType.CLOSED:
            segment = rotate_closed_loop(segment, position)
        expected.append(segment)
        left.remove(chosen % 90)
        position = segment.end_point
    assert result == expected
    assert metrics.optimized_travel_distance == travel_distance(expected, Vector2d(0, 0))
