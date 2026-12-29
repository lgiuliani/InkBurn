"""Tests for G-code output optimization."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from inkex.transforms import Vector2d

from gcode.generator import GCodeGenerator, format_number
from geometry.simplify import simplify_polyline
from models.job import Job, JobType
from models.machine import MachineSettings
from models.path import PathSegment


def _segment(points: list[tuple[float, float]], **kwargs: object) -> PathSegment:
    """Build a segment from coordinate tuples."""
    return PathSegment(
        points=[Vector2d(*p) for p in points],
        element_id="s",
        element_type="path",
        **kwargs,
    )


def _lines(gen: GCodeGenerator) -> list[str]:
    """Return the non-comment G-code blocks."""
    return [l for l in gen.get_gcode().splitlines() if l and not l.startswith(";")]


class TestNumberFormatting:
    """Compact number formatting."""

    def test_strips_trailing_zeros(self) -> None:
        """Trailing zeros and dot are removed."""
        assert format_number(10.0) == "10"
        assert format_number(10.5) == "10.5"
        assert format_number(10.256) == "10.26"

    def test_negative_zero(self) -> None:
        """Values rounding to zero never print as ``-0``."""
        assert format_number(-0.001) == "0"

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_values_that_are_not_finite_are_never_written(self, value: float) -> None:
        """No coordinate can be ``Xnan`` or ``Yinf``."""
        with pytest.raises(ValueError):
            format_number(value)
        for point in (Vector2d(value, 0), Vector2d(0, value)):
            for is_cutting in (False, True):
                generator = GCodeGenerator()
                with pytest.raises(ValueError):
                    generator.move_to(point, is_cutting, speed=100, power=10)
                assert generator.get_gcode() == ""

    def test_move_never_emits_negative_zero(self) -> None:
        """A tiny negative coordinate is written as 0."""
        gen = GCodeGenerator()
        gen.move_to(Vector2d(-0.001, 5), is_cutting=False)
        assert _lines(gen) == ["G0X0Y5"]


class TestModalSuppression:
    """Redundant words and blocks are not emitted."""

    def test_no_block_when_position_unchanged(self) -> None:
        """Switching motion mode without moving emits nothing."""
        gen = GCodeGenerator()
        gen.move_to(Vector2d(1, 1), is_cutting=True, speed=100, power=10)
        gen.move_to(Vector2d(1, 1), is_cutting=False)
        assert _lines(gen) == ["G1X1Y1F100S10"]

    def test_modal_words_omitted(self) -> None:
        """G, F and S are only written when they change."""
        gen = GCodeGenerator()
        gen.move_to(Vector2d(0, 0), is_cutting=True, speed=100, power=10)
        gen.move_to(Vector2d(5, 0), is_cutting=True, speed=100, power=10)
        gen.move_to(Vector2d(5, 5), is_cutting=True, speed=100, power=20)
        assert _lines(gen) == ["G1X0Y0F100S10", "X5", "Y5S20"]


class TestLaserToggling:
    """Laser on/off commands are minimised."""

    def test_laser_enabled_once_per_job_in_laser_mode(self) -> None:
        """With $32=1 the laser is armed once and travel uses G0."""
        gen = GCodeGenerator(MachineSettings(laser_mode=True))
        job = Job.create_default(JobType.CUT)
        segments = [_segment([(0, 0), (10, 0)]), _segment([(20, 0), (30, 0)])]
        gen.add_job(segments, job, 0)
        gen.add_footer()
        lines = _lines(gen)
        assert lines.count("M3S0") == 1
        assert lines.count("M5") == 1
        assert "G0X20" in lines

    def test_laser_toggled_per_segment_without_laser_mode(self) -> None:
        """With $32=0 the laser is switched off before every travel."""
        gen = GCodeGenerator(MachineSettings(laser_mode=False))
        job = Job.create_default(JobType.CUT)
        segments = [_segment([(0, 0), (10, 0)]), _segment([(20, 0), (30, 0)])]
        gen.add_job(segments, job, 0)
        lines = _lines(gen)
        assert lines.count("M3S0") == 2
        assert lines.index("M5") < lines.index("G0X20")

    def test_air_assist_switched_only_on_change(self) -> None:
        """M7 is written once for consecutive jobs with air assist."""
        gen = GCodeGenerator()
        job = Job.create_default(JobType.CUT)
        gen.add_job([_segment([(0, 0), (1, 0)])], job, 0)
        gen.add_job([_segment([(2, 0), (3, 0)])], job, 1)
        gen.add_footer()
        lines = _lines(gen)
        assert lines.count("M7") == 1
        assert lines.count("M9") == 1

    def test_air_assist_off_enforced_on_first_job(self) -> None:
        """A first job without air assist writes M9 (controller state unknown)."""
        gen = GCodeGenerator()
        job = Job.create_default(JobType.CUT)
        job.air_assist = False
        gen.add_job([_segment([(0, 0), (1, 0)])], job, 0)
        gen.add_footer()
        assert _lines(gen).count("M9") == 1

    def test_mode_switch_without_m5(self) -> None:
        """Changing from M3 to M4 re-arms the laser without M5."""
        gen = GCodeGenerator()
        cut = Job.create_default(JobType.CUT)
        raster = Job.create_default(JobType.RASTER)
        gen.add_job([_segment([(0, 0), (1, 0)])], cut, 0)
        gen.add_job([_segment([(2, 0), (3, 0)])], raster, 1)
        lines = _lines(gen)
        assert "M4S0" in lines
        assert "M5" not in lines


class TestSimplify:
    """Collinear, equal-power merge."""

    def test_collinear_points_merged(self) -> None:
        """Intermediate points on a straight line are dropped."""
        points = [Vector2d(x, 0) for x in range(10)]
        merged, powers = simplify_polyline(points, [5] * len(points), 0.01)
        assert merged == [points[0], points[-1]]
        assert powers == [5, 5]

    def test_power_change_kept(self) -> None:
        """A vertex where power changes is preserved."""
        points = [Vector2d(x, 0) for x in range(4)]
        merged, powers = simplify_polyline(points, [0, 5, 5, 9], 0.01)
        assert merged == [points[0], points[2], points[3]]
        assert powers == [0, 5, 9]

    def test_corner_kept(self) -> None:
        """A real corner is preserved."""
        points = [Vector2d(0, 0), Vector2d(5, 0), Vector2d(5, 5)]
        merged, _ = simplify_polyline(points, [5] * len(points), 0.01)
        assert merged == points

    def test_backtrack_kept(self) -> None:
        """A collinear U-turn is not collapsed."""
        points = [Vector2d(0, 0), Vector2d(10, 0), Vector2d(5, 0)]
        merged, _ = simplify_polyline(points, [5] * len(points), 0.01)
        assert merged == points
