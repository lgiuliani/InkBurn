"""Tests for cut order, job phases, machine zero and the job report."""

import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.transforms import Vector2d

import export_layers
from export_layers import ExportGCode
from gcode.estimator import TimeEstimator, format_duration
from geometry.nesting import find_containers, order_inner_first
from geometry.optimizer import PathOptimizer
from models.job import Job, JobType
from models.machine import DebugLevel, MachineSettings, Origin
from models.path import PathSegment, PathType
from persistence.preferences import load_machine_settings, save_machine_settings

HEAD = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="80mm" viewBox="0 0 100 80">"""
TWO_LAYERS = (
    HEAD
    + """<g inkscape:groupmode="layer" id="low" data-job-0='{"type":"fill",
  "params":{"angle":0,"spacing":2}}'><rect id="f" x="60" y="10" width="20"
  height="10"/></g>
  <g inkscape:groupmode="layer" id="top" data-job-0='{"type":"cut"}'><rect
  id="c" x="20" y="30" width="10" height="20"/></g></svg>"""
)


def _square(name: str, x: float, y: float, size: float) -> PathSegment:
    """Closed square contour."""
    corners = [(0, 0), (size, 0), (size, size), (0, size), (0, 0)]
    return PathSegment(
        [Vector2d(x + a, y + b) for a, b in corners], name, "path", PathType.CLOSED
    )


def _line(name: str, *points: tuple[float, float]) -> PathSegment:
    """Open contour."""
    return PathSegment([Vector2d(*p) for p in points], name, "path")


def _ids(segments: list[PathSegment]) -> list[str]:
    """Names of the segments, in order."""
    return [s.element_id for s in segments]


def _export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, svg: str, **settings: object
) -> tuple[str, list[str]]:
    """Export a document without Inkscape.

    Returns:
        The G-code and the messages shown to the user.
    """
    messages: list[str] = []

    def record(_settings: MachineSettings, message: str, level: DebugLevel) -> None:
        """Keep the messages shown at the default level."""
        if level is not DebugLevel.INFO:
            messages.append(message)

    monkeypatch.setattr(export_layers, "debug_output", record)
    exporter = ExportGCode()
    exporter.tempdir = ""
    exporter.options.input_file = None
    exporter._settings = MachineSettings(**settings)
    exporter.document = inkex.load_svg(svg.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    return (tmp_path / "d.nc").read_text(encoding="utf-8"), messages


# ----------------------------------------------------------------------
# Inner contours first
# ----------------------------------------------------------------------


def test_containers() -> None:
    """Nested, open, neighbouring, touching and duplicated contours."""
    segments = [
        _square("outer", 0, 0, 100),
        _square("hole", 10, 10, 50),
        _square("island", 20, 20, 10),
        _line("mark", (70, 70), (80, 80)),
        _square("outside", 200, 0, 10),
        _square("corner", 0, 0, 5),
        _square("twin", 200, 0, 10),
    ]
    assert find_containers(segments) == [[], [0], [0, 1], [0], [], [0], []]


def test_bounding_box_is_not_enough() -> None:
    """A square in the notch of an L shape is outside of it."""
    notch = _line("L", (0, 0), (50, 0), (50, 10), (10, 10), (10, 50), (0, 50), (0, 0))
    notch.path_type = PathType.CLOSED
    assert find_containers([notch, _square("s", 30, 30, 10)]) == [[], []]


def test_inner_first_beats_shorter_travel() -> None:
    """The outline is nearest to the head but waits for its holes."""
    segments = [
        _square("outer", 0, 0, 100),
        _square("hole", 40, 40, 20),
        _square("island", 45, 45, 5),
        _square("other", 200, 0, 10),
    ]
    ordered, _ = PathOptimizer().optimize(
        segments, containers=find_containers(segments)
    )
    names = _ids(ordered)
    assert names.index("island") < names.index("hole") < names.index("outer")
    assert sorted(names) == ["hole", "island", "other", "outer"]


def test_inner_first_without_path_optimization() -> None:
    """Document order is kept apart from the holes."""
    segments = [
        _square("a", 0, 0, 10),
        _square("outer", 100, 0, 100),
        _square("b", 20, 0, 10),
        _square("hole", 110, 10, 50),
        _square("island", 120, 20, 5),
    ]
    ordered = order_inner_first(segments, find_containers(segments))
    assert _ids(ordered) == ["a", "island", "hole", "outer", "b"]


@pytest.mark.parametrize("optimize", [True, False])
def test_compound_path_is_cut_from_inside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, optimize: bool
) -> None:
    """The hole of a compound path is cut first in the G-code."""
    svg = (
        HEAD
        + """<g inkscape:groupmode="layer" id="L" data-job-0='{"type":"cut"}'>
      <path id="o" d="M 0 0 H 40 V 40 H 0 Z M 10 10 H 30 V 30 H 10 Z"/></g></svg>"""
    )
    gcode, _ = _export(tmp_path, monkeypatch, svg, path_optimization=optimize)
    xs = [float(x) for x in re.findall(r"X([\d.]+)", gcode)]
    assert xs.index(40) > xs.index(30)


# ----------------------------------------------------------------------
# Engrave, then cut
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cut_last", "expected"), [(False, ["cut", "fill"]), (True, ["fill", "cut"])]
)
def test_cut_last(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cut_last: bool,
    expected: list[str],
) -> None:
    """Cuts of every layer wait for the end only when asked."""
    gcode, _ = _export(tmp_path, monkeypatch, TWO_LAYERS, cut_last=cut_last)
    assert re.findall(r"; Job: (\w+)", gcode) == expected


# ----------------------------------------------------------------------
# Machine zero and report
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("origin", "corner"),
    [
        # Drawing: X 20 to 80 mm, Y 30 to 70 mm from the page corner.
        (Origin.PAGE_CORNER, (20, 30)),
        (Origin.PAGE_CENTER, (-30, -10)),
        (Origin.DRAWING_CORNER, (0, 0)),
        (Origin.DRAWING_CENTER, (-30, -20)),
    ],
)
def test_origin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    origin: Origin,
    corner: tuple[float, float],
) -> None:
    """The cut rectangle moves with the zero; the head returns to zero."""
    gcode, messages = _export(tmp_path, monkeypatch, TWO_LAYERS, origin=origin)
    cut = gcode.split("; Job: cut")[1].split("; Layer")[0]
    assert min(float(x) for x in re.findall(r"X(-?[\d.]+)", cut)) == corner[0]
    assert min(float(y) for y in re.findall(r"Y(-?[\d.]+)", cut)) == corner[1]
    assert gcode.endswith("G0X0Y0\nM2\n")
    assert f"(X {corner[0]:.1f} to" in messages[-1]
    assert not any("work area" in message for message in messages)


def test_drawing_origin_ignores_shapes_without_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only exported objects define the drawing."""
    helper = '<g inkscape:groupmode="layer" id="h"><rect width="1" height="80"/></g>'
    svg = TWO_LAYERS.replace("</svg>", helper + "</svg>")
    _, messages = _export(
        tmp_path, monkeypatch, svg, origin=Origin.DRAWING_CORNER
    )
    assert "(X 0.0 to 60.0" in messages[-1]


def test_drawing_origin_with_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The frame of an image counts as drawing."""
    image = """<g inkscape:groupmode="layer" id="i" data-job-0='{"type":"raster"}'>
      <image x="10" y="60" width="5" height="10"/></g>"""
    svg = TWO_LAYERS.replace("</svg>", image + "</svg>")
    _, messages = _export(
        tmp_path, monkeypatch, svg, origin=Origin.DRAWING_CORNER
    )
    assert "(X 10.0 to 70.0, Y 20.0 to" in messages[-1]


def test_oversize_with_relative_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a zero inside the work area, only the size is checked."""
    _, messages = _export(
        tmp_path,
        monkeypatch,
        TWO_LAYERS,
        origin=Origin.DRAWING_CENTER,
        work_width=50,
        work_height=400,
    )
    assert any("more than the work area" in message for message in messages)


@pytest.mark.parametrize(
    ("origin", "angle", "overscan", "expected"),
    [
        (Origin.DRAWING_CORNER, 0, True, "1.25 mm to the left of the start point and 0.00"),
        (Origin.DRAWING_CORNER, 90, True, "0.00 mm to the left of the start point and 1.25"),
        (Origin.DRAWING_CORNER, 0, False, None),
        (Origin.DRAWING_CENTER, 0, True, None),
    ],
)
def test_room_needed_behind_the_start_point(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    origin: Origin,
    angle: int,
    overscan: bool,
    expected: str | None,
) -> None:
    """The overscan can push the head against its stops, even at the drawing corner."""
    job = Job.create_default(JobType.FILL)
    job.speed = 3000
    job.params.update({"angle": angle, "overscan": overscan})
    svg = (
        f"""{HEAD}<g inkscape:groupmode="layer" id="l" data-job-0='{job.to_json()}'>"""
        '<rect id="r" x="20" y="20" width="10" height="10"/></g></svg>'
    )
    _, messages = _export(
        tmp_path, monkeypatch, svg, origin=origin, acceleration=1000
    )
    warnings = [message for message in messages if "start point" in message]
    assert len(warnings) == (expected is not None)
    assert expected is None or expected in warnings[0]


def test_empty_export_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No active job gives an explicit message."""
    _, messages = _export(tmp_path, monkeypatch, HEAD + "</svg>")
    assert "Nothing to engrave" in messages[-1]


# ----------------------------------------------------------------------
# Duration
# ----------------------------------------------------------------------


def _duration(moves: list[tuple[float, float, float]], acceleration: float) -> float:
    """Duration of a list of moves."""
    timer = TimeEstimator(acceleration)
    for move in moves:
        timer.add(*move)
    return timer.seconds


def test_single_moves() -> None:
    """Trapezoidal and triangular speed profiles."""
    assert _duration([(100, 0, 6000)], 0) == pytest.approx(1.0)
    assert _duration([(100, 0, 6000)], 1000) == pytest.approx(1.1)
    assert _duration([(1, 0, 6000)], 1000) == pytest.approx(2 * math.sqrt(0.001))


def test_aligned_moves_do_not_stop_but_reversals_do() -> None:
    """Splitting a line costs nothing; going back costs a full stop."""
    assert _duration([(50, 0, 6000)] * 2, 1000) == pytest.approx(1.1)
    there_and_back = [(50, 0, 6000), (-50, 0, 6000)]
    assert _duration(there_and_back, 1000) == pytest.approx(1.2)


def test_short_moves_are_limited_by_the_look_ahead() -> None:
    """15 moves of 0.1 mm leave 1.5 mm to stop: about 55 mm/s, not 100."""
    seconds = _duration([(0.1, 0, 6000)] * 10000, 1000)
    assert seconds == pytest.approx(1000 / math.sqrt(2 * 1000 * 1.5), rel=0.05)


def test_planning_by_chunks_changes_nothing() -> None:
    """A long program gives the same result as one planned at once."""
    moves = [(1 + i % 3, (-1) ** (i // 7), 3000) for i in range(9000)]
    timer = TimeEstimator(1000)
    whole = TimeEstimator(1000)
    for dx, dy, speed in moves:
        timer.add(dx, dy, speed)
        length = math.hypot(dx, dy)
        whole._moves.append((dx / length, dy / length, length, speed / 60))
    assert timer.seconds == pytest.approx(whole.seconds, rel=1e-9)


def test_format_duration() -> None:
    """Seconds, minutes and hours."""
    texts = [format_duration(s) for s in (8.4, 750, 3900)]
    assert texts == ["8 s", "12 min 30 s", "1 h 05 min"]


def test_settings_round_trip(tmp_path: Path) -> None:
    """The two settings are saved."""
    path = str(tmp_path / "inkburn.ini")
    settings = MachineSettings(origin=Origin.DRAWING_CENTER, cut_last=True)
    save_machine_settings(settings, path)
    assert load_machine_settings(path) == settings


_FRAMED = (
    HEAD
    + """<g inkscape:groupmode="layer" id="L" inkscape:label="Part"
  data-job-0='{"type":"JOB"}'><path id="frame" inkscape:label="Icon frame"
  d="M 0 0 H 90 V 70 H 0 Z" style="fill:none"/><path id="part"
  d="M 20 30 H 30 V 50 H 20 Z" style="fill:none;stroke:#f00"/></g></svg>"""
)


@pytest.mark.parametrize("job", ["cut", "contour"])
def test_invisible_object_is_not_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, job: str
) -> None:
    """It is named, and does not move the start point of the drawing."""
    svg = _FRAMED.replace("JOB", job)
    gcode, messages = _export(tmp_path, monkeypatch, svg, origin=Origin.DRAWING_CORNER)
    assert "path#part" in gcode and "path#frame" not in gcode
    assert "X10Y" in gcode or "X10\n" in gcode
    assert max(float(x) for x in re.findall(r"X([\d.]+)", gcode)) == 10
    (message,) = [text for text in messages if "no fill and no stroke" in text]
    assert "'Part'" in message and "Icon frame" in message and "part" not in message


def test_fill_job_does_not_name_the_unfilled_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fill only looks for filled objects: outlines are normal there."""
    svg = _FRAMED.replace("JOB", "fill")
    _, messages = _export(tmp_path, monkeypatch, svg)
    assert not any("no fill and no stroke" in text for text in messages)
