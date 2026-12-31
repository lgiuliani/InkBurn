"""Tests for the parts of the G-code writer that run once for each move."""

import math
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.transforms import Vector2d
from PIL import Image
from test_kerf import _fake_inkscape

import export_layers
from export_layers import ExportGCode
from gcode.estimator import JUNCTION_DEVIATION, LOOK_AHEAD, TimeEstimator
from gcode.generator import GCodeGenerator, _format_coordinate, format_number
from geometry import offset
from geometry.scanning import adjust_scan_line
from models.job import Job, JobType
from models.machine import MachineSettings
from models.path import Bounds, PathSegment


def test_coordinates_are_written_as_before() -> None:
    """Every hundredth near zero, then large and random values."""
    rng = random.Random(1)
    values = [i / 100 for i in range(-30_000, 30_000)]
    values += [rng.uniform(-(10**size), 10**size) for size in range(12) for _ in range(500)]
    for value in values:
        rounded = round(value, 2) + 0.0
        assert _format_coordinate(rounded) == format_number(rounded)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_coordinate_must_be_finite(value: float) -> None:
    """GRBL cannot read such a position, so nothing is written."""
    with pytest.raises(ValueError):
        _format_coordinate(value)
    with pytest.raises(ValueError):
        GCodeGenerator().move_to(Vector2d(value, 0), is_cutting=True)


def _duration(moves: list[tuple[float, float, float]], accel: float) -> float:
    """Plan moves with plain speeds, following the documentation of GRBL."""
    known = [(dx, dy, math.hypot(dx, dy), speed / 60) for dx, dy, speed in moves]
    known = [move for move in known if move[2]]
    entries = [0.0]
    for a, b in zip(known, known[1:]):
        cosine = (a[0] * b[0] + a[1] * b[1]) / (a[2] * b[2])
        half = math.sqrt(max(0.0, 0.5 * (1 + cosine)))
        corner = math.inf
        if half <= 0.999999:
            corner = math.sqrt(accel * JUNCTION_DEVIATION * half / (1 - half))
        entries.append(min(a[3], b[3], corner))
    entries.append(0.0)
    for i in range(len(known) - 1, 0, -1):
        reach = sum(move[2] for move in known[i : i + LOOK_AHEAD])
        slowed = math.sqrt(entries[i + 1] ** 2 + 2 * accel * known[i][2])
        entries[i] = min(entries[i], math.sqrt(2 * accel * reach), slowed)
    total = 0.0
    for i, (_dx, _dy, length, rate) in enumerate(known):
        start = entries[i]
        end = min(entries[i + 1], math.sqrt(start**2 + 2 * accel * length))
        entries[i + 1] = end
        peak = min(rate, math.sqrt(accel * length + (start**2 + end**2) / 2))
        peak = max(peak, start, end)
        ramps = (2 * peak**2 - start**2 - end**2) / (2 * accel)
        total += (2 * peak - start - end) / accel + max(0.0, length - ramps) / peak
    return total


@pytest.mark.parametrize("accel", [5.0, 500.0, 8000.0])
@pytest.mark.parametrize("count", [1, 2, 40, 5000])
def test_duration_is_the_one_of_the_plain_calculation(accel: float, count: int) -> None:
    """Short, long, aligned and turning moves, over several batches."""
    rng = random.Random(count)
    moves = [
        (
            rng.choice((0.0, 0.1, 1.0, rng.uniform(-30, 30))),
            rng.choice((0.0, 0.0, rng.uniform(-30, 30))),
            rng.choice((600.0, 3000.0, 10_000.0)),
        )
        for _ in range(count)
    ]
    timer = TimeEstimator(accel)
    for move in moves:
        timer.add(*move)
    assert timer.seconds == pytest.approx(_duration(moves, accel), rel=1e-9)


def test_extent_of_the_moves() -> None:
    """The first point sets the four sides."""
    rng = random.Random(4)
    points = [(rng.uniform(-9, 9), rng.uniform(-9, 9)) for _ in range(50)]
    for count in (1, 2, 50):
        bounds = Bounds()
        assert bounds.is_empty
        for point in points[:count]:
            bounds.add(*point)
        xs, ys = zip(*points[:count])
        assert (bounds.x_min, bounds.x_max) == (min(xs), max(xs))
        assert (bounds.y_min, bounds.y_max) == (min(ys), max(ys))


def test_line_without_shift_keeps_its_points() -> None:
    """The overscan is added to a copy: another pass reads the line again."""
    points = [Vector2d(x, 1.5) for x in (0, 3, 10)]
    line = PathSegment(list(points), "i", "image", powers=[0.0, 5.0, 9.0])
    longer = adjust_scan_line(line, 100, 2.0, 0.0)
    assert [p.to_tuple() for p in longer.points] == [
        (-2, 1.5), (0, 1.5), (3, 1.5), (10, 1.5), (12, 1.5)
    ]
    assert longer.powers == [0.0, 0.0, 5.0, 9.0, 0.0]
    assert line.points == points and line.powers == [0.0, 5.0, 9.0]


def test_powers_of_a_line_are_limited_one_by_one() -> None:
    """Rounded and clamped, at the move that they belong to."""
    values = [0.0, 12.4, 12.6, 5000.0, -3.0, 12.4]
    line = PathSegment([Vector2d(i, 0) for i in range(6)], "i", "image", powers=values)
    writer = GCodeGenerator(MachineSettings(max_power=1000))
    writer.add_segment(line, Job.create_default(JobType.RASTER))
    moves = [text for text in writer.get_gcode().splitlines() if "X" in text and "S" in text]
    assert [text.partition("S")[2] for text in moves] == ["12", "13", "1000", "0", "12"]


_SVG = b"""<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="40mm" height="40mm" viewBox="0 0 40 40">
  <g inkscape:groupmode="layer" id="A" inkscape:label="A"
    data-job-0='{"type": "cut"}' data-job-1='{"type": "cut", "offset": 1}'
    data-job-2='{"type": "raster", "params": {"source": "layer"}}'>
    <path id="p" d="M 5 5 H 25 V 25 H 5 Z"/></g></svg>"""


def test_prepared_data_is_freed_with_its_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Offset contours and page bitmaps are used once: they must not pile up."""
    monkeypatch.setattr(offset, "inkscape", _fake_inkscape)
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    monkeypatch.setattr(
        export_layers,
        "render_layers",
        lambda *_: {("A", 2): Image.new("RGBA", (40, 40), "black")},
    )
    exporter = ExportGCode()
    exporter._settings = MachineSettings(kerf_width=0.2)
    exporter.tempdir = str(tmp_path)
    exporter.document = inkex.load_svg(_SVG)
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    held = []
    write = GCodeGenerator.add_job

    def watched(self: GCodeGenerator, segments: object, job: Job, index: int) -> None:
        """Note what is still kept when a job is written."""
        held.append([*exporter._offset_cuts, *exporter._bitmaps])
        write(self, segments, job, index)

    monkeypatch.setattr(GCodeGenerator, "add_job", watched)
    exporter.write_gcode(tmp_path / "d.nc", "d")
    assert held == [[("A", 1), ("A", 2)], [("A", 2)], []]
