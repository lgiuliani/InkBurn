"""Tests for the lines of a fill job, through the export."""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json
import math
from pathlib import Path
from typing import List, Tuple

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.job import Job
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


# ----------------------------------------------------------------------
# Cross-hatch
# ----------------------------------------------------------------------

Move = Tuple[Tuple[float, float], Tuple[float, float], float]

GRADIENT = """<defs><linearGradient id="g" gradientUnits="userSpaceOnUse" x1="10"
  y1="0" x2="30" y2="0"><stop offset="0" stop-color="#fff"/><stop offset="1"
  stop-color="#000"/></linearGradient></defs>"""


def _moves(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: str,
    settings: MachineSettings = MachineSettings(),
    passes: int = 1,
    **params: object,
) -> List[Move]:
    """Export a fill job and list the G1 moves: start, end and power."""
    values = {"angle": 0, "spacing": 1, "overscan": False, **params}
    job = {"type": "fill", "passes": passes, "power_max": 600, "params": values}
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    exporter = ExportGCode()
    exporter._settings = settings
    exporter.tempdir = str(tmp_path)
    text = SVG.format(job=json.dumps(job), content=content)
    exporter.document = inkex.load_svg(text.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    exporter.write_gcode(tmp_path / "d.nc", "d")
    here, motion, power, moves = (0.0, 0.0), "", 0.0, []
    for row in (tmp_path / "d.nc").read_text(encoding="utf-8").splitlines():
        words = dict(re.findall(r"([GXYS])(-?[\d.]+)", row.split(";")[0]))
        if words.get("G") in ("0", "1"):
            motion = words["G"]
        power = float(words.get("S", power))
        there = (float(words.get("X", here[0])), float(words.get("Y", here[1])))
        if motion == "1" and there != here:
            moves.append((here, there, power))
        here = there
    return moves


def _is_horizontal(move: Move) -> bool:
    """Tell whether a move keeps its Y."""
    return abs(move[0][1] - move[1][1]) < 1e-6


@pytest.mark.parametrize("optimized", [True, False])
def test_cross_hatch_sweeps_follow_each_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, optimized: bool
) -> None:
    """In each pass, every shape is swept one way, then the other."""
    two = SQUARE + '<path id="u" d="M 50 10 H 60 V 20 H 50 Z"/>'
    moves = _moves(
        tmp_path,
        monkeypatch,
        two,
        MachineSettings(path_optimization=optimized),
        passes=2,
        cross_hatch=True,
    )
    # 10 rows in each shape, then 20 and 10 columns.
    sweeps = [True] * 20 + [False] * 30
    assert [_is_horizontal(move) for move in moves] == sweeps * 2
    columns = sorted({round(move[0][0], 3) for move in moves[20:50]})
    assert columns == [10.5 + i for i in range(20)] + [50.5 + i for i in range(10)]


def test_cross_hatch_adds_to_the_same_first_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without it, or without the key, nothing changes."""
    plain = _moves(tmp_path, monkeypatch, SQUARE)
    assert _moves(tmp_path, monkeypatch, SQUARE, cross_hatch=False) == plain
    assert _moves(tmp_path, monkeypatch, SQUARE, cross_hatch=True)[:10] == plain


def test_cross_hatch_uses_the_chosen_angle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second sweep is at right angles to the first."""
    moves = _moves(tmp_path, monkeypatch, SQUARE, angle=30, cross_hatch=True)
    slopes = {
        round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180)
        for a, b, _ in moves
        if math.dist(a, b) > 2
    }
    assert slopes == {30, 120}


def test_both_sweeps_follow_a_gradient(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows change power on their way, columns have one power each."""
    shape = GRADIENT + SQUARE.replace("/>", ' fill="url(#g)"/>')
    moves = _moves(tmp_path, monkeypatch, shape, cross_hatch=True)
    rows = [move for move in moves if _is_horizontal(move)]
    columns = [move for move in moves if not _is_horizontal(move)]
    assert len({power for *_, power in rows}) > 10
    by_x = sorted({(a[0], power) for a, _, power in columns})
    assert [power for _, power in by_x] == sorted(power for _, power in by_x)
    assert by_x[0][1] < 50 and by_x[-1][1] > 550


def test_both_sweeps_have_overscan_and_offset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run-up is along each line, and the shift against its direction."""
    settings = MachineSettings(acceleration=100, scan_offsets=((800.0, 0.2),))
    moves = _moves(
        tmp_path, monkeypatch, SQUARE, settings, cross_hatch=True, overscan=True
    )
    burnt = [move for move in moves if move[2]]
    assert len(moves) == 3 * len(burnt) == 90
    for index, low in ((0, 10.0), (1, 80.0)):
        lines = [m for m in burnt if _is_horizontal(m) is (index == 0)]
        forward = {round(a[index], 3) for a, b, _ in lines if b[index] > a[index]}
        backward = {round(b[index], 3) for a, b, _ in lines if b[index] < a[index]}
        assert (forward, backward) == ({low - 0.1}, {low + 0.1})


def test_cross_hatch_in_one_direction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both sweeps then keep their direction."""
    moves = _moves(
        tmp_path, monkeypatch, SQUARE, cross_hatch=True, alternate=False
    )
    assert {_is_horizontal(m): 0 for m in moves}.keys() == {True, False}
    assert all(b[0] > a[0] for a, b, _ in moves[:10])
    assert len({b[1] > a[1] for a, b, _ in moves[10:]}) == 1


def test_old_jobs_have_no_cross_hatch() -> None:
    """The key is new; the summary tells when it is on."""
    job = Job.from_dict({"type": "fill", "params": {"angle": 45}})
    assert job.params["cross_hatch"] is False
    assert "45° " in job.get_summary()
    job.params["cross_hatch"] = True
    assert "45°+90° " in job.get_summary()
