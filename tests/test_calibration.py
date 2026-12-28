"""Tests for the kerf and scan offset patterns."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Tuple

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.calibration import KerfPlan, ScanOffsetPlan
from models.grid import Axis
from models.job import Job, JobType
from models.machine import MachineSettings
from persistence.svg_io import load_layers
from svg_calibration import draw_kerf_test, draw_scan_offset_test

_KERF = KerfPlan(
    material="MDF 3 mm",
    job=Job.create_default(JobType.CUT),
    strips=10,
    strip_width=5,
    height=25,
    label_job=Job.create_default(JobType.CONTOUR),
)
_OFFSET = ScanOffsetPlan(
    material="",
    job=replace(Job.create_default(JobType.FILL), passes=3),
    speeds=Axis("speed", 1000, 6000, 2),
    lines=10,
    length=20,
    label_job=None,
)

Move = Tuple[Tuple[float, float], Tuple[float, float]]


def _page() -> inkex.SvgDocumentElement:
    """Create a page whose user unit is half a millimetre."""
    return inkex.load_svg(
        '<svg xmlns="http://www.w3.org/2000/svg" width="200mm" height="200mm" '
        'viewBox="0 0 400 400"/>'
    ).getroot()


def _burnt(
    svg: inkex.SvgDocumentElement,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    settings: MachineSettings,
) -> list[Move]:
    """Export a page without Inkscape and list the burnt moves, in order."""
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    exporter = ExportGCode()
    exporter._settings = settings
    exporter.tempdir = str(tmp_path)
    exporter.document = svg.getroottree()
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    exporter.write_gcode(tmp_path / "test.nc", "test")
    here, power, mode, moves = (0.0, 0.0), 0, "G0", []
    for line in (tmp_path / "test.nc").read_text(encoding="utf-8").splitlines():
        words = dict(re.findall(r"([XYS])(-?[\d.]+)", line.partition(";")[0]))
        mode = (re.findall(r"G[01](?!\d)", line) or [mode])[0]
        power = float(words.get("S", power))
        there = (float(words.get("X", here[0])), float(words.get("Y", here[1])))
        if mode == "G1" and power and there != here:
            moves.append((here, there))
        here = there
    return moves


def _is_vertical(move: Move) -> bool:
    """Tell whether a move goes along the strips."""
    return move[0][0] == move[1][0]


@pytest.mark.parametrize("optimized", [True, False])
def test_every_line_of_the_kerf_test_is_cut_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, optimized: bool
) -> None:
    """Ten strips need eleven cuts, those of the outline at the end."""
    svg = _page()
    size = draw_kerf_test(svg, replace(_KERF, label_job=None))
    settings = MachineSettings(kerf_width=0.2, path_optimization=optimized)
    moves = _burnt(svg, tmp_path, monkeypatch, settings)
    columns = [round(move[0][0], 3) for move in moves if _is_vertical(move)]
    assert sorted(columns) == [10 + 5 * index for index in range(11)]
    assert {round(abs(a[1] - b[1]), 3) for a, b in filter(_is_vertical, moves)} == {25}
    assert all(map(_is_vertical, moves[:9]))
    assert set(columns[:9]) == {15 + 5 * index for index in range(9)}
    assert len(moves) == 13
    assert size == (60, 35)


def test_the_gap_is_one_kerf_per_cut() -> None:
    """Formula of the title, with any number of strips."""
    kerf, width = 0.17, 50.0
    for strips in (2, 7, 10):
        gap = (width + kerf) - strips * (width / strips - kerf)
        assert gap / (strips + 1) == pytest.approx(kerf)
    assert _KERF.title() == ["MDF 3 mm", "Cut S600 F800 x1 M3 air", "kerf = gap / 11"]


def test_kerf_layer_can_be_saved_as_the_material() -> None:
    """It carries the material; the text is marked before the cut."""
    svg = _page()
    draw_kerf_test(svg, _KERF)
    labels, kerf = [layer for layer in load_layers(svg)[0] if layer.jobs]
    assert (labels.label, kerf.label, kerf.material) == ("Labels", "Kerf", "MDF 3 mm")
    assert kerf.jobs[0].params["kerf"] is False


def _starts(moves: list[Move], forward: bool) -> set[float]:
    """Left ends of the lines that run in one direction."""
    return {
        round(min(a[0], b[0]), 3) for a, b in moves if (b[0] > a[0]) is forward
    }


def test_scan_offset_blocks_alternate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a table, both directions are burnt at the same place, once."""
    svg = _page()
    size = draw_scan_offset_test(svg, _OFFSET)
    settings = MachineSettings(acceleration=1000)
    moves = _burnt(svg, tmp_path, monkeypatch, settings)
    assert len(moves) == 20
    assert len({round(move[0][1], 3) for move in moves}) == 20
    assert _starts(moves, True) == _starts(moves, False) == {24}
    directions = [b[0] > a[0] for a, b in moves[:10]]
    assert directions in ([True, False] * 5, [False, True] * 5)
    assert size == (44, 34)


def test_the_table_is_applied_to_the_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """That is why the user must empty it first."""
    svg = _page()
    draw_scan_offset_test(svg, _OFFSET)
    settings = MachineSettings(acceleration=1000, scan_offsets=((1000.0, 0.1),))
    moves = _burnt(svg, tmp_path, monkeypatch, settings)
    assert _starts(moves, True) == {23.95}
    assert _starts(moves, False) == {24.05}


def test_scan_offset_layers() -> None:
    """One layer per speed, the fastest first; none can replace a material."""
    svg = _page()
    plan = replace(
        _OFFSET, material="MDF 3 mm", label_job=Job.create_default(JobType.CONTOUR)
    )
    draw_scan_offset_test(svg, plan)
    layers = [layer for layer in load_layers(svg)[0] if layer.jobs]
    assert [layer.label for layer in layers] == ["Labels", "F6000", "F1000"]
    assert {layer.material for layer in layers} == {""}
    jobs = [layer.jobs[0] for layer in layers[1:]]
    assert [job.speed for job in jobs] == [6000, 1000]
    assert {job.passes for job in jobs} == {1}
    texts = {text.text for text in svg.xpath("//svg:text")}
    assert texts == {"MDF 3 mm", "Scan offset: Fill S600 M4 air", "F1000", "F6000"}


@pytest.mark.parametrize(
    "draw",
    [
        lambda svg: draw_kerf_test(svg, _KERF),
        lambda svg: draw_scan_offset_test(
            svg, replace(_OFFSET, label_job=_KERF.label_job)
        ),
    ],
)
def test_text_stays_above_the_pattern(
    draw: Callable[[inkex.SvgDocumentElement], object],
) -> None:
    """The title does not overlap the first shape."""
    svg = _page()
    draw(svg)
    top = min(float(rect.get("y")) for rect in svg.xpath("//svg:rect"))
    titles = svg.xpath("//svg:text[contains(@style, 'text-anchor:start')]")
    assert titles
    assert all(float(text.get("y")) < top - 1 for text in titles)
