"""Tests for the lines shared by several contours."""

import os
import random
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.transforms import Vector2d

import export_layers
from export_layers import ExportGCode
from geometry.shared import drop_duplicates, merge_shared_lines
from geometry.tabs import add_tabs
from models.job import Job
from models.machine import MachineSettings
from models.path import PathSegment, PathType, distance


def _box(x: float, y: float, width: float, height: float) -> PathSegment:
    """Closed rectangle."""
    points = [(0, 0), (width, 0), (width, height), (0, height), (0, 0)]
    return PathSegment(
        [Vector2d(x + a, y + b) for a, b in points], "a", "path", PathType.CLOSED
    )


def _burnt(segments: list[PathSegment]) -> float:
    """Length crossed with the beam on."""
    return sum(
        distance(a, b)
        for s in segments
        for a, b, power in zip(
            s.points, s.points[1:], (s.powers or [1] * len(s.points))[1:]
        )
        if power
    )


def _merge(*segments: PathSegment) -> list[PathSegment]:
    """Pieces left by the merge."""
    return [piece for _idx, piece in merge_shared_lines(list(segments), 500)]


def test_common_edge_is_cut_once() -> None:
    """The second square loses one side and stays in one piece."""
    first, second = _box(0, 0, 10, 10), _box(10, 0, 10, 10)
    pieces = _merge(first, second)
    assert pieces[0] is first
    assert len(pieces) == 2
    assert _burnt(pieces) == pytest.approx(70)


def test_partly_common_edge() -> None:
    """Only the overlapping length is removed, whichever comes first."""
    small, large = _box(10, 5, 10, 10), _box(0, 0, 10, 30)
    assert _burnt(_merge(small, large)) == pytest.approx(110)
    assert _burnt(_merge(large, small)) == pytest.approx(110)


def test_close_or_crossing_lines_are_kept() -> None:
    """Parallel lines 0.1 mm apart and crossing lines are different cuts."""
    segments = [_box(0, 0, 10, 10), _box(10.1, 0, 10, 10), _box(5, 5, 10, 10)]
    assert all(a is b for a, b in zip(_merge(*segments), segments))


def test_retraced_line_is_cut_once() -> None:
    """An open path that comes back on itself is cut once."""
    line = PathSegment(
        [Vector2d(0, 0), Vector2d(10, 0), Vector2d(0, 0)], "a", "path"
    )
    assert _burnt(_merge(line)) == pytest.approx(10)


def test_tabs_of_both_parts_survive() -> None:
    """A tab on the common edge is not cut by the neighbour."""
    left = _box(0, 0, 10, 10)
    right = add_tabs(_box(10, 0, 10, 10), 1, 2.0, 500)
    right_side = add_tabs(
        PathSegment(
            [Vector2d(*p) for p in ((20, 10), (20, 0), (10, 0), (10, 10), (20, 10))],
            "b", "path", PathType.CLOSED,
        ),
        4, 2.0, 500,
    )
    assert _burnt(_merge(left, right)) == pytest.approx(68)
    # Four tabs, all outside corners: one of them on the common edge.
    assert _burnt(_merge(left, right_side)) == pytest.approx(70 - 8)


def test_length_matches_a_grid_of_squares() -> None:
    """A shuffled 6 x 6 sheet keeps 2 * 6 * 7 sides."""
    squares = [_box(8 * i, 8 * j, 8, 8) for i in range(6) for j in range(6)]
    random.Random(1).shuffle(squares)
    assert _burnt(_merge(*squares)) == pytest.approx(84 * 8)


def test_duplicates() -> None:
    """Copies are dropped, whatever their start; a filled gap is not a copy."""
    turned = PathSegment(
        [Vector2d(*p) for p in ((10, 10), (10, 0), (0, 0), (0, 10), (10, 10))],
        "b", "path", PathType.CLOSED,
    )
    around = [_box(-10, 0, 10, 10), _box(10, 0, 10, 10),
              _box(0, -10, 10, 10), _box(0, 10, 10, 10)]
    assert drop_duplicates([_box(0, 0, 10, 10), turned]) == [0]
    assert drop_duplicates([*around, turned]) == [0, 1, 2, 3, 4]


@pytest.mark.parametrize(("option", "length"), [("true", 160), ("false", 200)])
def test_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, option: str, length: float
) -> None:
    """The option removes a stacked copy and a common edge; holes stay first."""
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg"
      xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
      width="100mm" height="100mm" viewBox="0 0 100 100">
      <g inkscape:groupmode="layer" id="L"
       data-job-0='{{"type":"cut","params":{{"merge_lines":{option}}}}}'>
      <path id="a" d="M 0 0 H 20 V 20 H 0 Z"/>
      <path id="b" d="M 20 0 H 40 V 20 H 20 Z"/>
      <path id="hole" d="M 25 5 H 30 V 10 H 25 Z"/>
      <path id="copy" d="M 25 5 H 30 V 10 H 25 Z"/></g></svg>"""
    seen: list[PathSegment] = []
    exporter = ExportGCode()
    exporter._settings = MachineSettings()
    exporter.document = inkex.load_svg(svg.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    add_job = export_layers.GCodeGenerator.add_job

    def spy(generator: object, segments: list[PathSegment], *args: object) -> None:
        """Record what is cut."""
        seen.extend(segments)
        add_job(generator, segments, *args)

    monkeypatch.setattr(export_layers.GCodeGenerator, "add_job", spy)
    exporter.save(None)
    assert _burnt(seen) == pytest.approx(length)
    names = [s.element_id for s in seen]
    assert names.index("hole") < names.index("b")


def test_saved_jobs_keep_every_line() -> None:
    """The option is off for older jobs."""
    assert Job.from_dict({"type": "cut"}).params["merge_lines"] is False
