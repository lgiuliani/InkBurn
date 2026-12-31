"""Tests for the lists of shapes shared by the whole export."""

import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from test_kerf import _fake_inkscape

import export_layers
import layer_shapes
from export_layers import ExportGCode
from geometry import offset
from layer_shapes import LayerShapes
from models.machine import MachineSettings, Origin
from svg_layers import iter_visible_shapes
from svg_style import has_visible_fill, is_painted

_SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="90mm" height="90mm" viewBox="0 0 90 90">
  <clipPath id="c"><rect width="9" height="9"/></clipPath>{layers}</svg>"""
_LAYER = """<g inkscape:groupmode="layer" id="{name}" inkscape:label="{name}" {jobs}>
  <path id="{name}-full" d="M {x} 5 h 20 v 20 h -20 Z" clip-path="url(#c)"/>
  <g style="fill:none"><path id="{name}-line" d="M {x} 30 h 20"
    style="stroke:#000"/><path id="{name}-frame" d="M {x} 40 h 9 v 9 Z"/></g>
  <path id="{name}-hidden" d="M {x} 60 h 9 v 9 Z" style="display:none"/></g>"""
_JOBS = [
    {"type": "cut"},
    {"type": "fill", "params": {"spacing": 2}},
    {"type": "cut", "offset": 0.5},
    {"type": "contour"},
]


def _document() -> inkex.SvgDocumentElement:
    """Draw two layers with full, outlined, unpainted and hidden shapes."""
    jobs = " ".join(f"data-job-{i}='{json.dumps(job)}'" for i, job in enumerate(_JOBS))
    layers = "".join(_LAYER.format(name=n, x=x, jobs=jobs) for n, x in (("A", 5), ("B", 45)))
    return inkex.load_svg(_SVG.format(layers=layers).encode())


def _export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **settings: object
) -> tuple[list[str], list[str]]:
    """Export the drawing, and return the messages and the G-code."""
    messages: list[str] = []
    monkeypatch.setattr(offset, "inkscape", _fake_inkscape)
    monkeypatch.setattr(
        export_layers, "debug_output", lambda _settings, text, _level: messages.append(text)
    )
    exporter = ExportGCode()
    exporter._settings = MachineSettings(origin=Origin.DRAWING_CORNER, **settings)
    exporter.tempdir = str(tmp_path)
    exporter.document = _document()
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    exporter.write_gcode(tmp_path / "d.nc", "d")
    lines = (tmp_path / "d.nc").read_text(encoding="utf-8").splitlines()
    return messages, [line for line in lines if not line.startswith(("; Date", "; Job"))]


@pytest.mark.parametrize("kerf", [0.0, 0.2])
@pytest.mark.parametrize("cut_last", [False, True])
def test_shapes_are_listed_once(
    kerf: float, cut_last: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The origin, two warnings and each job used to read the styles again."""
    count: Counter[str] = Counter()
    for name in ("iter_visible_shapes", "is_painted", "has_visible_fill"):
        original = getattr(layer_shapes, name)

        def counted(elem: inkex.BaseElement, name=name, original=original) -> object:
            """Note which element is read."""
            count[f"{name} {elem.get('id')}"] += 1
            return original(elem)

        monkeypatch.setattr(layer_shapes, name, counted)
    _export(tmp_path, monkeypatch, kerf_width=kerf, cut_last=cut_last)
    shapes = [f"{layer}-{kind}" for layer in "AB" for kind in ("full", "line", "frame")]
    assert count == {
        **{f"iter_visible_shapes {layer}": 1 for layer in "AB"},
        **{f"{test} {s}": 1 for test in ("is_painted", "has_visible_fill") for s in shapes},
    }


@pytest.mark.parametrize("kerf", [0.0, 0.2])
def test_lists_change_neither_the_messages_nor_the_gcode(
    kerf: float, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same result as reading the drawing again each time."""
    folders = tmp_path / "once", tmp_path / "again"
    for folder in folders:
        folder.mkdir()
    once = _export(folders[0], monkeypatch, kerf_width=kerf)

    monkeypatch.setattr(
        LayerShapes, "visible", lambda self, layer: list(iter_visible_shapes(layer))
    )
    monkeypatch.setattr(
        LayerShapes,
        "painted",
        lambda self, layer: list(filter(is_painted, iter_visible_shapes(layer))),
    )
    monkeypatch.setattr(
        LayerShapes,
        "filled",
        lambda self, layer: list(filter(has_visible_fill, iter_visible_shapes(layer))),
    )
    assert _export(folders[1], monkeypatch, kerf_width=kerf) == once
    messages, gcode = once
    assert any("A-frame" in text and "not cut" in text for text in messages)
    assert any("A-full" in text and "clip" in text for text in messages)
    assert "; Shape: path#B-line" in gcode
    assert not any("frame" in line or "hidden" in line for line in gcode)


def test_each_list_has_its_own_shapes() -> None:
    """Layers are not mixed, and the paint order is kept."""
    root = _document().getroot()
    shapes = LayerShapes()
    for name in ("B", "A", "B"):
        layer = root.getElementById(name)
        found = [
            [shape.get("id") for shape in read(layer)]
            for read in (shapes.visible, shapes.painted, shapes.filled)
        ]
        full, line, frame = (f"{name}-{kind}" for kind in ("full", "line", "frame"))
        assert found == [[full, line, frame], [full, line], [full]]


def test_a_new_export_reads_the_drawing_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lists of the previous drawing would hide a change."""
    monkeypatch.setattr(offset, "inkscape", _fake_inkscape)
    exporter = ExportGCode()
    exporter.tempdir = str(tmp_path)
    exporter.document = _document()
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    exporter.write_gcode(tmp_path / "a.nc", "d")
    # Inkscape gives a new folder to each export.
    (tmp_path / "second").mkdir()
    exporter.tempdir = str(tmp_path / "second")
    exporter.document.getroot().getElementById("A-full").set("style", "display:none")
    exporter.write_gcode(tmp_path / "b.nc", "d")
    first, second = ((tmp_path / name).read_text() for name in ("a.nc", "b.nc"))
    assert "A-full" in first and "A-full" not in second
