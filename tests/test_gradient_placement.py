"""Tests for gradients on layers and objects that were moved or turned."""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path
from typing import List, Tuple

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.machine import MachineSettings

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="100mm" viewBox="0 0 100 100"><defs>{gradient}</defs>
  <g inkscape:groupmode="layer" id="L" transform="{layer}" data-job-0='{{
   "type":"fill","power_min":0,"power_max":1000,
   "params":{{"angle":0,"spacing":2,"alternate":false,"overscan":false}}}}'>
   <path id="p" d="M 10 10 H 30 V 20 H 10 Z" fill="url(#g)" transform="{shape}"/>
  </g></svg>"""
STOPS = '<stop offset="0" stop-color="#000"/><stop offset="1" stop-color="#fff"/>'
USER = (
    '<linearGradient id="g" gradientUnits="userSpaceOnUse" x1="10" y1="0" '
    f'x2="30" y2="0">{STOPS}</linearGradient>'
)
BOX = f'<linearGradient id="g">{STOPS}</linearGradient>'
RADIAL = (
    '<radialGradient id="g" gradientUnits="userSpaceOnUse" cx="10" cy="15" '
    f'r="20">{STOPS}</radialGradient>'
)


def _burns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    gradient: str,
    layer: str = "",
    shape: str = "",
) -> List[Tuple[float, float, float]]:
    """Export and list the end point and the power of each burning move."""
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    exporter = ExportGCode()
    exporter._settings = MachineSettings(resolution=1.0)
    exporter.tempdir = str(tmp_path)
    text = SVG.format(gradient=gradient, layer=layer, shape=shape)
    exporter.document = inkex.load_svg(text.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    state = {"X": 0.0, "Y": 0.0, "S": 0.0, "G": 0.0}
    burns = []
    for line in (tmp_path / "d.nc").read_text(encoding="utf-8").splitlines():
        words = re.findall(r"([GXYS])(-?[\d.]+)", line.split(";")[0])
        state.update({letter: float(value) for letter, value in words})
        if words and state["G"] == 1:
            burns.append((state["X"], state["Y"], state["S"]))
    return burns


@pytest.mark.parametrize("gradient", [USER, BOX, RADIAL])
@pytest.mark.parametrize("moved", ["layer", "shape"])
def test_moved_gradient_keeps_its_shades(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gradient: str, moved: str
) -> None:
    """Moving a drawing moves the G-code and changes no power."""
    still = _burns(tmp_path, monkeypatch, gradient)
    assert max(s for *_, s in still) > 900 and min(s for *_, s in still) < 100
    burns = _burns(tmp_path, monkeypatch, gradient, **{moved: "translate(50,-5)"})
    assert burns == [
        pytest.approx((x + 50, y + 5, s), abs=1.01) for x, y, s in still
    ]


@pytest.mark.parametrize("gradient", [USER, BOX])
def test_turned_gradient_turns_with_the_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gradient: str
) -> None:
    """After a quarter turn, the shades run from top to bottom."""
    burns = _burns(tmp_path, monkeypatch, gradient, shape="rotate(90 20 15)")
    for _x, y, power in burns:
        assert power == pytest.approx((y - 75) / 20 * 1000, abs=1.01)


def test_flattened_shape_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scale of zero leaves nothing to fill, and does not crash."""
    assert not _burns(tmp_path, monkeypatch, USER, shape="scale(0,1)")
