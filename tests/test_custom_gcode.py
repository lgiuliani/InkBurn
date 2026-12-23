"""Tests for the user's start and end G-code."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from inkex.transforms import Vector2d

from gcode.generator import GCodeGenerator
from models.job import Job, JobType
from models.machine import MachineSettings
from models.path import PathSegment
from persistence.preferences import load_machine_settings, save_machine_settings


def _program(**settings: str) -> list[str]:
    """Blocks of a program with one cut, without the comments."""
    generator = GCodeGenerator(MachineSettings(**settings))
    generator.add_header("test")
    line = PathSegment([Vector2d(0, 0), Vector2d(5, 0)], "a", "path")
    generator.add_job([line], Job.create_default(JobType.CUT), 0)
    generator.add_footer()
    return [b for b in generator.get_gcode().splitlines() if b[0] != ";"]


def test_nothing_changes_without_custom_gcode() -> None:
    """Blank text adds no block."""
    assert _program(start_gcode=" \n\n") == _program()


def test_start_gcode_cannot_leave_a_mode_active() -> None:
    """Units, distances and laser are set again, and no word is skipped."""
    blocks = _program(start_gcode="G91\n\n  M3 S50 \nG0 X5")
    assert blocks[:8] == ["G21", "G90", "G91", "M3 S50", "G0 X5", "G21", "G90", "M5"]
    assert blocks[8:12] == ["M7", "G0X0Y0", "M3S0", "G1X5F800S600"]


def test_end_gcode_runs_at_zero_with_the_laser_off_after_it() -> None:
    """The program ends with the laser and the air off, whatever is added."""
    blocks = _program(end_gcode="M3 S100\nG0 X0 Y300")
    end = blocks[blocks.index("M3 S100") - 1:]
    assert end == ["G0X0", "M3 S100", "G0 X0 Y300", "M5", "M9", "M2"]


def test_settings_round_trip(tmp_path: Path) -> None:
    """Comments, percent signs and blank lines survive the INI file."""
    path = str(tmp_path / "inkburn.ini")
    settings = MachineSettings(start_gcode="; note 100 %\n\nG4 P1", end_gcode="é = [x]")
    save_machine_settings(settings, path)
    assert load_machine_settings(path) == settings


def test_older_settings_load(tmp_path: Path) -> None:
    """Files without the new keys have no custom G-code."""
    path = tmp_path / "inkburn.ini"
    path.write_text("[InkBurn]\nmax_power = 900\n", encoding="utf-8")
    settings = load_machine_settings(str(path))
    assert (settings.max_power, settings.start_gcode, settings.end_gcode) == (900, "", "")
