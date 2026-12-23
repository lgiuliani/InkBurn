"""Tests for the tabs that hold cut parts."""

import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.transforms import Vector2d

from export_layers import ExportGCode
from geometry.tabs import add_tabs
from models.job import Job
from models.machine import MachineSettings
from models.path import PathSegment, PathType, distance

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="100mm" viewBox="0 0 100 100">
  <g inkscape:groupmode="layer" id="L" data-job-0='{"type":"cut",
   "params":{"kerf":false,"tabs":2,"tab_width":1}}'>
  <path id="p" d="M 10 50 H 50 V 90 H 10 Z"/></g></svg>"""


def _square(size: float) -> PathSegment:
    """Closed square starting at the origin."""
    points = [(0, 0), (size, 0), (size, size), (0, size), (0, 0)]
    return PathSegment(
        [Vector2d(*p) for p in points], "a", "path", PathType.CLOSED
    )


def _uncut(segment: PathSegment) -> float:
    """Length crossed with the beam off."""
    assert segment.powers is not None
    return sum(
        distance(a, b)
        for a, b, power in zip(segment.points, segment.points[1:], segment.powers[1:])
        if power == 0
    )


@pytest.mark.parametrize("count", [1, 3, 4])
def test_gaps_have_the_requested_length(count: int) -> None:
    """The outline is unchanged, even when a gap goes around a corner."""
    result = add_tabs(_square(20), count, 2.0, 500)
    assert result.length == pytest.approx(80)
    assert _uncut(result) == pytest.approx(2.0 * count)
    assert set(result.powers or []) == {0, 500}


def test_small_contours_get_fewer_tabs() -> None:
    """At least half of the contour is cut."""
    assert _uncut(add_tabs(_square(2), 4, 2.0, 500)) == pytest.approx(4)
    tiny = _square(0.5)
    assert add_tabs(tiny, 4, 2.0, 500) is tiny


def test_open_paths_and_zero_tabs_are_untouched() -> None:
    """Only closed contours hold a part."""
    line = PathSegment([Vector2d(0, 0), Vector2d(50, 0)], "a", "path")
    assert add_tabs(line, 2, 1.0, 500) is line
    square = _square(20)
    assert add_tabs(square, 0, 1.0, 500) is square


def _dark_length(gcode: str) -> float:
    """Distance covered by G1 moves with the beam off."""
    x = y = power = total = 0.0
    mode = ""
    for block in gcode.splitlines():
        if block.startswith(";"):
            continue
        words = dict(re.findall(r"([GXYS])(-?[\d.]+)", block))
        mode = words.get("G", mode)
        power = float(words.get("S", power))
        new_x, new_y = float(words.get("X", x)), float(words.get("Y", y))
        if mode == "1" and power == 0:
            total += math.hypot(new_x - x, new_y - y)
        x, y = new_x, new_y
    return total


@pytest.mark.parametrize("kerf", [0.0, 0.2])
def test_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kerf: float) -> None:
    """The gap is widened by the kerf, so the bridge has the asked width."""
    exporter = ExportGCode()
    exporter._settings = MachineSettings(kerf_width=kerf)
    exporter.document = inkex.load_svg(SVG.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    gcode = (tmp_path / "d.nc").read_text(encoding="utf-8")
    assert _dark_length(gcode) == pytest.approx(2 * (1 + kerf), abs=0.02)


def test_saved_jobs_have_no_tabs() -> None:
    """Older jobs keep cutting the whole contour."""
    assert Job.from_dict({"type": "cut"}).params["tabs"] == 0
