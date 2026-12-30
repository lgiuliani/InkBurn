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
    power_min: float = 0,
    **params: object,
) -> List[Move]:
    """Export a fill job and list the G1 moves: start, end and power."""
    values = {"angle": 0, "spacing": 1, "overscan": False, **params}
    job = {"type": "fill", "passes": passes, "power_max": 600, "params": values}
    job["power_min"] = power_min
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


# ----------------------------------------------------------------------
# Whole layer at once
# ----------------------------------------------------------------------


def _rect(name: str, x: float, width: float, fill: str = "#000") -> str:
    """Draw a rectangle 4 mm high, at Y 80 to 84 on the machine."""
    return f'<path id="{name}" d="M {x} 16 h {width} v 4 h -{width} Z" fill="{fill}"/>'


def _burnt_parts(moves: List[Move]) -> List[Tuple[float, float, float]]:
    """List the burnt parts of the first row met: ends in X, and power."""
    y = moves[0][0][1]
    return sorted(
        (min(a[0], b[0]), max(a[0], b[0]), power)
        for a, b, power in moves
        if power and a[1] == y
    )


def test_one_line_crosses_every_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Short blanks are followed at S0, and each shape keeps its power."""
    shapes = _rect("a", 10, 5) + _rect("b", 18, 4, "#808080") + _rect("c", 25, 5)
    moves = _moves(tmp_path, monkeypatch, shapes, sweep="layer")
    assert len(moves) == 4 * 5
    first = moves[:5]
    assert [round(a[0]) for a, *_ in first] == [10, 15, 18, 22, 25]
    powers = [power for *_, power in first]
    assert powers[0] == powers[4] == 600 and powers[1] == powers[3] == 0
    assert 0 < powers[2] < 600
    assert len({a[1] for a, *_ in moves}) == 4
    directions = [moves[i][1][0] > moves[i][0][0] for i in range(0, 20, 5)]
    assert directions == [True, False, True, False]


def test_long_blanks_are_crossed_with_g0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They follow the setting of the machine."""
    shapes = _rect("a", 10, 5) + _rect("b", 40, 5)
    short = _moves(tmp_path, monkeypatch, shapes, sweep="layer")
    assert {power for *_, power in short} == {600}
    followed = _moves(
        tmp_path, monkeypatch, shapes, MachineSettings(rapid_gap=0), sweep="layer"
    )
    assert sum(power == 0 for *_, power in followed) == 4


def test_one_run_up_at_each_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Separate shapes need two each."""
    shapes = _rect("a", 10, 5) + _rect("b", 18, 5)
    settings = MachineSettings(acceleration=100)
    moves = _moves(
        tmp_path, monkeypatch, shapes, settings, sweep="layer", overscan=True
    )
    # Run-up, shape, blank, shape, run-out.
    assert len(moves) == 4 * 5
    apart = _moves(tmp_path, monkeypatch, shapes, settings, overscan=True)
    assert len(apart) == 4 * 6


@pytest.mark.parametrize(
    ("shapes", "expected"),
    [
        (
            _rect("low", 10, 20) + _rect("top", 15, 5, "#808080"),
            [(10, 15, 600), (15, 20, 299), (20, 30, 600)],
        ),
        (
            _rect("low", 15, 5, "#808080") + _rect("top", 10, 20),
            [(10, 30, 600)],
        ),
        (
            _rect("low", 10, 20) + _rect("top", 15, 5, "#fff"),
            [(10, 15, 600), (20, 30, 600)],
        ),
        (
            _rect("low", 10, 20) + _rect("top", 15, 5, "none"),
            [(10, 30, 600)],
        ),
        (
            _rect("low", 10, 10) + _rect("top", 15, 10),
            [(10, 25, 600)],
        ),
    ],
)
def test_the_shape_on_top_wins(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    shapes: str,
    expected: List[Tuple[float, float, float]],
) -> None:
    """Nothing burns twice, and white hides what is below."""
    parts = _burnt_parts(_moves(tmp_path, monkeypatch, shapes, sweep="layer"))
    assert [part[:2] for part in parts] == [part[:2] for part in expected]
    assert [part[2] for part in parts] == pytest.approx(
        [part[2] for part in expected], abs=2
    )


def test_gradients_are_kept_in_both_directions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dark side stays on the right, whatever the direction of the line."""
    shape = GRADIENT + SQUARE.replace("/>", ' fill="url(#g)"/>') + _rect("b", 40, 5)
    moves = _moves(tmp_path, monkeypatch, shape, sweep="layer")
    for row in {a[1] for a, *_ in moves}:
        parts = sorted(
            (min(a[0], b[0]), power)
            for a, b, power in moves
            if a[1] == row and max(a[0], b[0]) <= 30
        )
        powers = [power for _, power in parts]
        assert len(powers) > 10 and powers == sorted(powers)


def test_hole_and_angle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A single shape gives the same burnt length as the other mode."""
    ring = (
        '<path id="o" fill-rule="evenodd" d="M 10 10 H 40 V 40 H 10 Z '
        'M 20 20 H 30 V 30 H 20 Z"/>'
    )

    def burnt(sweep: str) -> float:
        """Total length burnt at 30 degrees, in both directions."""
        moves = _moves(
            tmp_path, monkeypatch, ring, angle=30, sweep=sweep, cross_hatch=True
        )
        return sum(math.dist(a, b) for a, b, power in moves if power)

    assert burnt("layer") == pytest.approx(burnt("shape"), abs=0.5)
    assert burnt("layer") == pytest.approx(2 * 800, rel=0.02)


def test_rows_start_from_the_nearest_side_in_one_direction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rows follow each other, and all run the same way when asked."""
    moves = _moves(
        tmp_path, monkeypatch, SQUARE, sweep="layer", alternate=False, passes=2
    )
    heights = [a[1] for a, *_ in moves]
    assert heights == [80.5 + i for i in range(10)] * 2
    assert all(b[0] > a[0] for a, b, _ in moves)


def test_shapes_stay_separate_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old jobs have no key."""
    assert Job.from_dict({"type": "fill"}).params["sweep"] == "shape"
    shapes = _rect("a", 10, 5) + _rect("b", 18, 5)
    default = _moves(tmp_path, monkeypatch, shapes)
    assert default == _moves(tmp_path, monkeypatch, shapes, sweep="shape")
    assert len(default) == 8 and all(power for *_, power in default)


def test_nothing_to_sweep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty or white layer gives no line."""
    assert not _moves(tmp_path, monkeypatch, _rect("a", 10, 5, "#fff"), sweep="layer")
    assert not _moves(tmp_path, monkeypatch, "", sweep="layer")


# ----------------------------------------------------------------------
# Transparent parts of gradients
# ----------------------------------------------------------------------


def _fading(edge: float = 20.0) -> str:
    """Black gradient, transparent from *edge*, on a line from X 10 to X 30."""
    return (
        '<defs><linearGradient id="f" gradientUnits="userSpaceOnUse" x1="10" y1="0" '
        f'x2="{edge}" y2="0"><stop offset="0" stop-color="#000"/><stop offset="1" '
        'stop-color="#000" stop-opacity="0"/></linearGradient></defs>'
    )


@pytest.mark.parametrize("sweep", ["shape", "layer"])
def test_transparent_part_of_a_gradient(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sweep: str
) -> None:
    """The lowest power is for white, not for nothing."""
    shape = _fading() + SQUARE.replace("/>", ' fill="url(#f)"/>')
    moves = _moves(tmp_path, monkeypatch, shape, sweep=sweep, power_min=100)
    burnt = [(a, b, power) for a, b, power in moves if power > 0]
    assert len({a[1] for a, *_ in burnt}) == 10
    assert min(power for *_, power in burnt) >= 100
    # A line can end up to one step after the edge.
    assert max(max(a[0], b[0]) for a, b, _ in burnt) <= 21


def test_white_part_of_a_gradient_still_burns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the transparency counts."""
    shape = _fading().replace(' stop-opacity="0"', "").replace(
        'offset="1" stop-color="#000"', 'offset="1" stop-color="#fff"'
    ) + SQUARE.replace("/>", ' fill="url(#f)"/>')
    moves = _moves(tmp_path, monkeypatch, shape, power_min=100)
    assert min(power for *_, power in moves) == 100
    assert max(max(a[0], b[0]) for a, b, _ in moves) == 30


@pytest.mark.parametrize("power_min", [0, 100])
def test_shape_below_a_transparent_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, power_min: int
) -> None:
    """It is seen on the screen, so it is engraved."""
    shapes = _fading() + _rect("low", 10, 20) + _rect("top", 10, 20, "url(#f)")
    moves = _moves(tmp_path, monkeypatch, shapes, sweep="layer", power_min=power_min)
    full = [m for m in moves if min(m[0][0], m[1][0]) >= 19.95]
    assert full and {power for *_, power in full} == {600}
    assert max(max(a[0], b[0]) for a, b, _ in full) == 30
