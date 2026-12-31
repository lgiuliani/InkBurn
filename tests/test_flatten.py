"""Tests for the curves replaced by straight moves, compared with inkex."""

import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from inkex import Path, bezier

from geometry.extractor import _flatten_curves, flatten_path

Points = list[tuple[float, float]]


def _with_inkex(path: Path, tolerance: float) -> list[Points]:
    """Vertices given by the function that this one replaces."""
    superpath = path.to_superpath()
    bezier.cspsubdiv(superpath, tolerance)
    return [[(knot[1][0], knot[1][1]) for knot in subpath] for subpath in superpath]


def _check(path: Path, tolerance: float) -> int:
    """Compare every coordinate, without any margin, and count the points."""
    expected = _with_inkex(path, tolerance)
    found = [_flatten_curves(subpath, tolerance) for subpath in path.to_superpath()]
    assert found == expected
    return sum(map(len, found))


@pytest.mark.parametrize("tolerance", [0.1, 0.01, 0.001])
@pytest.mark.parametrize(
    "data",
    [
        pytest.param("M 0 0 L 10 0 L 10 7 Z", id="straight moves"),
        pytest.param("M 0 0 C 0 5 10 5 10 0", id="arch"),
        pytest.param("M 0 0 C 30 10 -20 10 10 0", id="loop"),
        pytest.param("M 0 0 C 5 9 5 -9 10 0", id="wave"),
        pytest.param("M 3 3 C 9 9 -9 9 3 3", id="ends at the same place"),
        pytest.param("M 0 0 C 0 0 0 0 0 0", id="single point"),
        pytest.param("M 0 0 C -20 0 40 0 10 0", id="handles beyond the ends"),
        pytest.param("M 0 0 C 0 0 10 0 10 0", id="handles on the ends"),
        pytest.param("M 9 0 A 9 5 20 1 0 0 9 Z m 1 1 q 1 3 4 4 t 5 5", id="arcs, quadratic"),
        pytest.param("M 1e4 1e4 c 1e-5 2e-5 3e-5 1e-5 4e-5 0", id="tiny and far"),
    ],
)
def test_same_points_as_inkex(data: str, tolerance: float) -> None:
    """Shapes that take each way of measuring the distance to the chord."""
    _check(Path(data), tolerance)


@pytest.mark.parametrize("size", [0.01, 1.0, 30.0, 300.0])
def test_same_points_as_inkex_at_random(size: float) -> None:
    """Many curves, in several subpaths."""
    rng = random.Random(size)
    count = 0
    for _ in range(12):
        data = "M 0 0"
        for _ in range(6):
            values = " ".join(f"{rng.uniform(-size, size):.5f}" for _ in range(6))
            data += rng.choice((" C ", " c ", " Z M 1 1 c ")) + values
        count += _check(Path(data), 0.01)
    assert count >= 12 * 7


def test_moves_stay_close_to_the_curve() -> None:
    """The tolerance bounds the error on a circle, and sets the number of moves."""
    counts = []
    for tolerance in (0.1, 0.01):
        (circle,) = flatten_path(
            Path("M 20 0 A 20 20 0 1 1 -20 0 A 20 20 0 1 1 20 0 Z"), "c", "path", tolerance
        )
        points = circle.points
        middles = [(a + b) * 0.5 for a, b in zip(points, points[1:])]
        assert all(abs(math.hypot(p.x, p.y) - 20) <= tolerance for p in middles)
        assert points[0] is points[-1]
        counts.append(len(points))
    assert counts[0] < counts[1]


def test_inkex_function_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """It takes about a third of the export of a cut."""
    monkeypatch.setattr(bezier, "cspsubdiv", lambda *_: pytest.fail("slow function"))
    assert len(flatten_path(Path("M 0 0 C 0 5 10 5 10 0"), "a", "path")[0].points) > 4
