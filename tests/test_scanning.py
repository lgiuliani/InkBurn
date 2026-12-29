"""Tests for overscan, blank crossing, scan offsets and work area warnings."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.transforms import Vector2d

import export_layers
from export_layers import ExportGCode
from gcode.generator import GCodeGenerator
from geometry.scanning import adjust_scan_line, overscan_distance, scan_offset
from models.job import Job, JobType
from models.layer import Layer
from models.machine import (
    DebugLevel,
    MachineSettings,
    format_scan_offsets,
    parse_scan_offsets,
)
from models.path import Bounds, OptimizationMetrics, PathSegment
from persistence.preferences import load_machine_settings, save_machine_settings

SQUARE = """<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm"
  viewBox="0 0 100 100"><g id="L"><rect id="r" x="{x}" y="40" width="10"
  height="3"/></g></svg>"""


def _line(*xs: float, **kwargs: object) -> PathSegment:
    """Horizontal scan line through the given X positions."""
    points = [Vector2d(x, 0) for x in xs]
    return PathSegment(points, "s", "raster", **kwargs)


def _xs(segment: PathSegment) -> list[float]:
    """X positions of a segment."""
    return [round(p.x, 6) for p in segment.points]


def _blocks(settings: MachineSettings, segment: PathSegment) -> list[str]:
    """G-code blocks of a raster job made of one line."""
    gen = GCodeGenerator(settings)
    gen.add_segment(segment, Job(type=JobType.RASTER, speed=1000))
    return [b for b in gen.get_gcode().splitlines() if not b.startswith(";")]


@pytest.fixture()
def warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect the warnings shown to the Inkscape user."""
    messages: list[str] = []

    def record(_settings: MachineSettings, message: str, level: DebugLevel) -> None:
        """Keep warnings only."""
        if level is DebugLevel.WARNING:
            messages.append(message)

    monkeypatch.setattr(export_layers, "debug_output", record)
    return messages


def _export(settings: MachineSettings, job: Job, x: float = 40) -> str:
    """Export one filled rectangle and return its G-code."""
    svg = inkex.load_svg(SQUARE.format(x=x).encode()).getroot()
    exporter = ExportGCode()
    exporter._settings = settings
    exporter._generator = GCodeGenerator(settings)
    exporter._process_layer(
        Layer("L", "L", jobs=[job]), svg.getElementById("L"), OptimizationMetrics()
    )
    exporter._warn_motion_limits()
    return exporter._generator.get_gcode()


def _fill(**kwargs: object) -> Job:
    """Horizontal fill job at 6000 mm/min."""
    job = Job.create_default(JobType.FILL)
    job.speed = 6000
    job.params.update({"angle": 0.0, "spacing": 1.0, **kwargs})
    return job


def test_overscan_distance() -> None:
    """100 mm/s at 1000 mm/s² takes 5 mm; unknown acceleration gives none."""
    assert overscan_distance(6000, 1000) == pytest.approx(5)
    assert overscan_distance(6000, 0) == 0


def test_scan_offset_interpolation() -> None:
    """Offsets start at zero, are interpolated, then held."""
    table = ((3000.0, 0.1), (6000.0, 0.3))
    speeds = (1500, 3000, 4500, 9000)
    expected = [0.05, 0.1, 0.2, 0.3]
    assert [scan_offset(table, s) for s in speeds] == pytest.approx(expected)
    assert scan_offset((), 3000) == 0


def test_overscan_adds_dark_moves() -> None:
    """Both ends are extended at zero power; burnt runs do not move."""
    line = adjust_scan_line(_line(10, 12, 15, powers=[0, 300, 600]), 1, 2, 0)
    assert _xs(line) == [8, 10, 12, 15, 17]
    assert line.powers == [0, 0, 300, 600, 0]


def test_overscan_uses_segment_then_job_power() -> None:
    """A hatch without per-point powers keeps its own or the job power."""
    assert adjust_scan_line(_line(0, 5, power=250), 600, 1, 0).powers == [0, 0, 250, 0]
    assert adjust_scan_line(_line(0, 5), 600, 1, 0).powers == [0, 0, 600, 0]


def test_offset_moves_each_line_backwards() -> None:
    """Forward and backward lines shift by half the gap in opposite ways."""
    assert _xs(adjust_scan_line(_line(10, 20), 1, 0, 0.2)) == [9.9, 19.9]
    assert _xs(adjust_scan_line(_line(20, 10), 1, 0, 0.2)) == [20.1, 10.1]


def test_long_blank_is_crossed_with_g0() -> None:
    """Only blanks above the threshold use G0, then G1 resumes with its power."""
    line = _line(0, 1, 4, 5, 15, 16, powers=[0, 600, 0, 600, 0, 600])
    assert _blocks(MachineSettings(rapid_gap=5), line) == [
        "G0X0Y0", "M3S0", "G1X1F1000S600", "X4S0", "X5S600",
        "G0X15", "G1X16",
    ]


@pytest.mark.parametrize(
    "settings",
    [MachineSettings(rapid_gap=0), MachineSettings(laser_mode=False)],
)
def test_blank_stays_g1(settings: MachineSettings) -> None:
    """Without a threshold or without $32=1, blanks stay G1 at S0."""
    line = _line(0, 1, 15, 16, powers=[0, 600, 0, 600])
    assert "X15S0" in _blocks(settings, line)


def test_overscan_moves_stay_g1() -> None:
    """Overscan is run at the engraving feed rate, even when it is long."""
    line = _line(0, 10, 11, 21, powers=[0, 0, 600, 0])
    assert _blocks(MachineSettings(rapid_gap=5), line)[2:] == [
        "G1X10F1000", "X11S600", "X21S0",
    ]


def test_fill_export_has_overscan() -> None:
    """Fill lines of a 40..50 mm square run from 35 to 55 mm."""
    gcode = _export(MachineSettings(acceleration=1000), _fill())
    assert "G0X35Y40.5" in gcode
    assert "X50S600" in gcode
    assert "X55S0" in gcode


@pytest.mark.parametrize(
    ("settings", "job"),
    [
        (MachineSettings(acceleration=1000), _fill(overscan=False)),
        (MachineSettings(acceleration=1000, laser_mode=False), _fill()),
        (MachineSettings(acceleration=1000), Job(speed=6000)),
    ],
)
def test_no_overscan(
    settings: MachineSettings, job: Job, warnings: list[str]
) -> None:
    """Disabled option, $32=0 and cut jobs add no overscan and no warning."""
    gcode = _export(settings, job)
    assert "X35" not in gcode
    assert "X55" not in gcode
    assert warnings == []


def test_unknown_acceleration_warns(warnings: list[str]) -> None:
    """The user learns why overscan is missing."""
    _export(MachineSettings(), _fill())
    (message,) = warnings
    assert "$120" in message


@pytest.mark.parametrize("x", [2, 88])
def test_overscan_outside_work_area_warns(warnings: list[str], x: float) -> None:
    """Overscan below zero or beyond the known width is reported."""
    settings = MachineSettings(acceleration=1000, work_width=100, work_height=100)
    _export(settings, _fill(), x=x)
    (message,) = warnings
    assert "work area" in message
    assert "5.00 mm" in message


def test_bounds_with_unknown_size() -> None:
    """Without a size, only negative positions are outside."""
    bounds = Bounds()
    assert not bounds.exceeds(0, 0)
    bounds.add(900, 900)
    assert not bounds.exceeds(0, 0)
    assert bounds.exceeds(400, 0)
    bounds.add(0, -1)
    assert bounds.exceeds(0, 0)


def test_scan_offset_table_text() -> None:
    """The table is sorted, accepts decimal commas and can be blank."""
    assert parse_scan_offsets("6000:0,1 ; 3000:-0.05;") == (
        (3000.0, -0.05), (6000.0, 0.1),
    )
    assert format_scan_offsets(((3000.0, 0.05), (6000.0, 0.1))) == (
        "3000:0.05; 6000:0.1"
    )
    assert parse_scan_offsets(" ") == ()


@pytest.mark.parametrize("text", [
    "3000", "a:1", "0:1", "3000:1;3000:2",
    "3000:nan", "3000:inf", "3000:-inf", "3000:1e999", "nan:0.1", "inf:0.1",
    "1000:0.1; 3000:NaN",
])
def test_bad_scan_offset_table(text: str) -> None:
    """Malformed tables are refused."""
    with pytest.raises(ValueError):
        parse_scan_offsets(text)


_NOT_FINITE = [float("nan"), float("inf"), float("-inf")]


@pytest.mark.parametrize("value", _NOT_FINITE)
def test_scan_corrections_refuse_values_that_are_not_finite(value: float) -> None:
    """Settings built without the parser cannot shift a line to nowhere."""
    for table in (((3000.0, value),), ((value, 0.1),), ((1000.0, 0.1), (9000.0, value))):
        with pytest.raises(ValueError):
            scan_offset(table, 500.0)
    for overscan, offset in ((0.0, value), (value, 0.0)):
        with pytest.raises(ValueError):
            adjust_scan_line(_line(0, 10), 100, overscan, offset)


def test_settings_round_trip_and_old_file(tmp_path: Path) -> None:
    """New settings are saved; older files get the defaults."""
    path = tmp_path / "inkburn.ini"
    settings = MachineSettings(
        acceleration=123.0,
        work_width=200.0,
        work_height=100.0,
        rapid_gap=7.5,
        scan_offsets=((3000.0, 0.05), (6000.0, 0.1)),
    )
    save_machine_settings(settings, str(path))
    assert load_machine_settings(str(path)) == settings
    path.write_text("[InkBurn]\nmax_power = 1000\n", encoding="utf-8")
    assert load_machine_settings(str(path)) == MachineSettings()


def test_saved_job_without_overscan_key() -> None:
    """Jobs saved before the option existed get its default."""
    job = Job.from_dict({"type": "raster", "params": {"dpi": 100}})
    assert job.params["overscan"] is True
