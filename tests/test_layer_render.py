"""Tests for raster jobs that engrave a whole layer."""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.command import ProgramRunError
from PIL import Image

import export_layers
import export_prepare
from export_layers import ExportGCode
from models.machine import DebugLevel, MachineSettings
from raster import layer as layer_module

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="40mm" height="20mm" viewBox="0 0 80 40">
  <defs><clipPath id="c"><path d="M 0 0 H 5 V 5 Z"/></clipPath></defs>
  <g inkscape:groupmode="layer" id="L" data-job-0='{"type":"raster",
   "params":{"source":"layer","dpi":25,"overscan":false}}'>
   <path id="p" d="M 0 0 H 9 V 9 Z" clip-path="url(#c)"/>
   <g inkscape:groupmode="layer" id="S"><path id="q" d="M 0 0 H 9 V 9 Z"/></g>
  </g></svg>"""


def _exporter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run: object
) -> tuple[ExportGCode, list[str]]:
    """Prepare an export whose Inkscape calls go to *run*."""
    messages: list[str] = []

    def record(_settings: MachineSettings, message: str, level: DebugLevel) -> None:
        """Keep the messages shown at the default level."""
        if level is not DebugLevel.INFO:
            messages.append(message)

    monkeypatch.setattr(export_layers, "debug_output", record)
    monkeypatch.setattr(export_prepare, "debug_output", record)
    monkeypatch.setattr(layer_module, "inkscape", run)
    exporter = ExportGCode()
    exporter._settings = MachineSettings()
    exporter.tempdir = str(tmp_path)
    exporter.document = inkex.load_svg(SVG.encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    return exporter, messages


def test_layer_bitmap_is_placed_on_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two black dots at 10 mm from the left and 5 mm from the top."""
    hidden: list[bool] = []

    def run(svg_file: str, **options: object) -> None:
        """Draw what Inkscape would export, one pixel per millimetre."""
        root = inkex.load_svg(Path(svg_file).read_bytes()).getroot()
        hidden.append(root.getElementById("S").style.get("display") == "none")
        assert options["export_id"] == "L"
        assert options["export_id_only"] is True
        image = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
        image.putpixel((10, 5), (0, 0, 0, 255))
        image.putpixel((11, 5), (0, 0, 0, 255))
        image.save(str(options["export_filename"]))

    exporter, messages = _exporter(tmp_path, monkeypatch, run)
    exporter.save(None)
    gcode = (tmp_path / "d.nc").read_text(encoding="utf-8")
    assert "G0X10Y14.5\n" in gcode
    assert re.search(r"G1X12F800S600\n", gcode)
    assert hidden == [True]
    assert "S" not in {
        e.get("id")
        for e in exporter.document.getroot().iterdescendants()
        if isinstance(e, inkex.BaseElement) and e.style.get("display") == "none"
    }
    assert not any("clip" in message for message in messages)


def test_empty_layer_engraves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fully transparent rendering gives no move."""

    def run(_svg_file: str, **options: object) -> None:
        """Export a blank page."""
        Image.new("RGBA", (40, 20)).save(str(options["export_filename"]))

    exporter, messages = _exporter(tmp_path, monkeypatch, run)
    exporter.save(None)
    assert "Nothing to engrave" in messages[-1]


def test_inkscape_failure_aborts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No G-code is written without the rendering."""

    def crash(*_args: object, **_kwargs: object) -> None:
        """Fail like a crashed Inkscape."""
        raise ProgramRunError("inkscape", 139, b"boom", b"", [])

    exporter, _ = _exporter(tmp_path, monkeypatch, crash)
    with pytest.raises(inkex.AbortExtension):
        exporter.save(None)
    assert not (tmp_path / "d.nc").exists()
