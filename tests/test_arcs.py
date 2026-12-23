"""Tests for G2 and G3 arcs."""

import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pytest
from inkex import Path as SvgPath
from inkex.transforms import Vector2d

from gcode.generator import GCodeGenerator
from geometry.extractor import flatten_path
from geometry.tabs import add_tabs
from models.job import Job, JobType
from models.machine import MachineSettings
from models.path import PathSegment
from persistence.preferences import load_machine_settings, save_machine_settings

CIRCLE = "M 30 20 A 10 10 0 1 1 10 20 A 10 10 0 1 1 30 20 Z"
WAVE = "M 5 5 C 15 40 30 -20 60 30 S 80 70 90 10"
SQUARE = "M 5 5 H 25 V 25 H 5 Z"


def _generate(segment: PathSegment, job_type: JobType = JobType.CUT) -> str:
    """G-code of one segment with arcs enabled."""
    generator = GCodeGenerator(MachineSettings(arcs=True))
    generator.add_segment(segment, Job.create_default(job_type))
    return generator.get_gcode()


def _contour(data: str) -> PathSegment:
    """Flatten a path like the export does with arcs."""
    return flatten_path(SvgPath(data), "a", "path", 0.01)[0]


def _run(gcode: str) -> list[tuple[float, float]]:
    """Follow the program like GRBL and list the burnt positions.

    Arcs GRBL would reject with error 33 fail the test.
    """
    x = y = 0.0
    mode = ""
    trace: list[tuple[float, float]] = []
    for block in gcode.splitlines():
        if block.startswith((";", "M")):
            continue
        words = dict(re.findall(r"([GXYIJ])(-?[\d.]+)", block))
        mode = words.get("G", mode)
        end = float(words.get("X", x)), float(words.get("Y", y))
        if mode in "23":
            assert "I" in words or "J" in words
            cx, cy = x + float(words.get("I", 0)), y + float(words.get("J", 0))
            radius = math.hypot(x - cx, y - cy)
            assert abs(math.dist(end, (cx, cy)) - radius) <= 0.005
            first = math.atan2(y - cy, x - cx)
            last = math.atan2(end[1] - cy, end[0] - cx)
            sweep = (last - first) % math.tau
            sweep = sweep - math.tau if mode == "2" else sweep
            trace += [
                (cx + radius * math.cos(first + sweep * k / 40),
                 cy + radius * math.sin(first + sweep * k / 40))
                for k in range(41)
            ]
        elif mode == "1":
            trace += [
                (x + (end[0] - x) * k / 40, y + (end[1] - y) * k / 40)
                for k in range(41)
            ]
        x, y = end
    return trace


def _gap(points: list[tuple[float, float]], line: list[tuple[float, float]]) -> float:
    """Largest distance from points to a polyline."""
    start, end = np.array(line[:-1]), np.array(line[1:])
    step = end - start
    square = np.maximum((step**2).sum(axis=1), 1e-12)
    worst = 0.0
    for point in np.array(points):
        ratio = np.clip(((point - start) * step).sum(axis=1) / square, 0, 1)
        nearest = start + step * ratio[:, None]
        worst = max(worst, float(np.hypot(*(point - nearest).T).min()))
    return worst


@pytest.mark.parametrize("data", [CIRCLE, WAVE, SQUARE, "M 1 1 C 2 5 4 5 4 1 Z"])
@pytest.mark.parametrize("reverse", [False, True])
def test_arcs_follow_the_curve(data: str, reverse: bool) -> None:
    """Both directions stay close to the drawing, and cover all of it."""
    contour = _contour(data)
    trace = _run(_generate(contour.reverse() if reverse else contour))
    exact = [
        (p.x, p.y) for p in flatten_path(SvgPath(data), "a", "path", 0.0005)[0].points
    ]
    assert _gap(trace, exact) < 0.05
    assert _gap(exact, trace) < 0.05


def test_circle_needs_few_moves() -> None:
    """A circle takes a handful of arcs, in the right direction."""
    gcode = _generate(_contour(CIRCLE))
    assert re.search("^G3", gcode, re.MULTILINE)
    assert not re.search("^G2", gcode, re.MULTILINE)
    assert len(gcode.splitlines()) <= 7
    assert re.search("^G2", _generate(_contour(CIRCLE).reverse()), re.MULTILINE)


def test_polygons_and_scan_lines_have_no_arc() -> None:
    """Corners stay sharp, and fills are never converted."""
    octagon = [
        Vector2d(20 + 10 * math.cos(k * math.pi / 4), 20 + 10 * math.sin(k * math.pi / 4))
        for k in range(9)
    ]
    for gcode in (
        _generate(_contour(SQUARE)),
        _generate(PathSegment(octagon, "a", "path")),
        _generate(_contour(CIRCLE), JobType.FILL),
    ):
        assert not re.search("G[23]", gcode)


def test_tabs_interrupt_arcs() -> None:
    """The beam stays off along the tabs of a circle."""
    gcode = _generate(add_tabs(_contour(CIRCLE), 2, 1.0, 600))
    assert gcode.count("S0") == 3
    assert re.search(r"G[23].*S600", gcode)
    assert not re.search(r"G[23].*S0$", gcode, re.MULTILINE)


def test_size_includes_the_top_of_arcs() -> None:
    """The reported size does not stop at the ends of the arcs."""
    generator = GCodeGenerator(MachineSettings(arcs=True))
    generator.add_segment(_contour(CIRCLE), Job.create_default(JobType.CUT))
    assert generator.burn_bounds.width == pytest.approx(20, abs=0.03)
    assert generator.burn_bounds.height == pytest.approx(20, abs=0.03)


def test_setting(tmp_path: Path) -> None:
    """Off for older files, and saved."""
    path = str(tmp_path / "inkburn.ini")
    assert load_machine_settings(path).arcs is False
    save_machine_settings(MachineSettings(arcs=True), path)
    assert load_machine_settings(path).arcs is True
