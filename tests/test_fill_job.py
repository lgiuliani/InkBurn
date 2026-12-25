"""Tests for the lines of a fill job, through the export."""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json
from pathlib import Path
from typing import List, Tuple

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.machine import MachineSettings

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="100mm" viewBox="0 0 100 100">
  <g inkscape:groupmode="layer" id="L" data-job-0='{job}'>{content}</g></svg>"""

Line = Tuple[float, float, float]


def _lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str, **options: object
) -> List[Line]:
    """Export horizontal lines and list their start X, end X and Y."""
    params = {"angle": 0, "spacing": 1, "overscan": False}
    power_min = options.pop("power_min", 0)
    job = {"type": "fill", "power_min": power_min, "params": {**params, **options}}
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    exporter = ExportGCode()
    exporter._settings = MachineSettings()
    exporter.tempdir = str(tmp_path)
    text = SVG.format(job=json.dumps(job), content=content)
    exporter.document = inkex.load_svg(text.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    x = y = 0.0
    motion, lines = "", []
    program = (tmp_path / "d.nc").read_text(encoding="utf-8")
    for row in program.split("\nM5")[0].splitlines():
        words = dict(re.findall(r"([GXY])(-?[\d.]+)", row.split(";")[0]))
        motion = words.get("G", motion)
        target = float(words.get("X", x))
        y = float(words.get("Y", y))
        if motion == "1" and target != x:
            lines.append((x, target, y))
        x = target
    return lines


SQUARE = '<path id="s" d="M 10 10 H 30 V 20 H 10 Z"/>'


def test_lines_are_centered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first and the last line are half a spacing from the edges."""
    heights = sorted(y for *_, y in _lines(tmp_path, monkeypatch, SQUARE))
    assert heights == [80.5 + i for i in range(10)]


def test_one_direction_is_respected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The travel optimization must not turn the lines back."""
    lines = _lines(tmp_path, monkeypatch, SQUARE, alternate=False)
    assert len(lines) == 10 and all(start < end for start, end, _y in lines)
    lines = _lines(tmp_path, monkeypatch, SQUARE, alternate=True)
    assert sum(start < end for start, end, _y in lines) == 5


def test_thin_shape_gets_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bar thinner than the spacing is engraved in its middle."""
    bar = '<path id="t" d="M 10 10 H 30 V 10.4 H 10 Z"/>'
    assert _lines(tmp_path, monkeypatch, bar) == [(10.0, 30.0, 89.8)]


def test_open_path_is_filled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SVG closes it for the fill."""
    opened = '<path id="o" d="M 10 10 H 30 V 20 H 10"/>'
    assert _lines(tmp_path, monkeypatch, opened) == _lines(
        tmp_path, monkeypatch, SQUARE
    )


def test_straight_line_has_nothing_to_fill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aligned points enclose nothing."""
    assert not _lines(tmp_path, monkeypatch, '<path id="l" d="M 1 9 L 5 5 L 9 1"/>')


def test_white_is_skipped_unless_it_burns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The head does not follow a shape that leaves no mark."""
    white = SQUARE.replace("/>", ' fill="#fff"/>')
    assert not _lines(tmp_path, monkeypatch, white)
    assert len(_lines(tmp_path, monkeypatch, white, power_min=50)) == 10
