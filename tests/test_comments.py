"""Tests for the text written in the G-code."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest

import export_layers
from gcode.generator import GCodeGenerator, to_ascii
from models.machine import DebugLevel, MachineSettings


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Découpe à l’air", "Decoupe a l'air"),
        ("Œuvre Ä – 3×2", "OEuvre A - 3x2"),
        ("a\nM3 S1000\r\tb", "a M3 S1000  b"),
        ("日本 😀", "__ _"),
        ("plain ; text (1)", "plain ; text (1)"),
    ],
)
def test_to_ascii(text: str, expected: str) -> None:
    """One line, readable, without a byte above 127."""
    assert to_ascii(text) == expected


def test_layer_name_cannot_add_a_command() -> None:
    """Every line made from a name is a comment."""
    generator = GCodeGenerator(MachineSettings(start_gcode="G4 P1 ; début"))
    generator.add_header("pièce")
    generator.add_comment("Layer: é\nM3 S1000")
    generator.add_footer()
    text = generator.get_gcode()
    assert text.isascii()
    assert "G4 P1 ; debut\n" in text
    assert not any(line.startswith("M3") for line in text.splitlines())


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Attention !", "; Attention\n"),
        ("Stop! ~5 mm?", "; Stop5 mm\n"),
        ("！ ～ ‼ ？", "; \n"),
        ("Trait rouge", "; Trait rouge\n"),
    ],
)
def test_comment_has_nothing_that_grbl_runs(name: str, expected: str) -> None:
    """These characters pause or resume the job wherever they are."""
    generator = GCodeGenerator()
    generator.add_comment(name)
    generator.add_comment(name)
    assert generator.get_gcode() == expected * 2
    assert len(generator.cleaned_comments) == (name != "Trait rouge")


def test_own_gcode_only_loses_them_in_its_comments() -> None:
    """The commands are the choice of the user."""
    lines = "G4 P1 ; wait!\n(ready?) M8 (go!)\n!\n(open ~"
    generator = GCodeGenerator(MachineSettings(start_gcode=lines))
    generator.add_header("d")
    text = generator.get_gcode()
    assert "G4 P1 ; wait\n(ready) M8 (go)\n!\n(open\n" in text
    assert len(generator.cleaned_comments) == 4


def _export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layer_name: str, shapes: int = 1
) -> tuple[str, list[str]]:
    """Export a layer; returns the G-code and the warnings about comments."""
    root = inkex.SvgDocumentElement()
    root.set("viewBox", "0 0 100 100")
    layer = inkex.Layer.new(layer_name)
    layer.set("data-job-0", json.dumps({"type": "contour"}))
    for idx in range(shapes):
        mark = "!" if shapes > 1 else ""
        layer.append(inkex.PathElement.new(f"M {idx} 1 V 5", id=f"p{idx}{mark}"))
    root.append(layer)
    messages: list[str] = []

    def record(_settings: MachineSettings, text: str, level: DebugLevel) -> None:
        """Keep the messages shown at the default level."""
        if level is DebugLevel.WARNING and "! ~ ?" in text:
            messages.append(text)

    monkeypatch.setattr(export_layers, "debug_output", record)
    exporter = export_layers.ExportGCode()
    exporter.document = root.getroottree()
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    exporter.write_gcode(tmp_path / "d.nc", "drawing")
    return (tmp_path / "d.nc").read_text(encoding="ascii"), messages


def test_export_tells_which_comments_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One message, and none for ordinary names."""
    gcode, (message,) = _export(tmp_path, monkeypatch, "Attention !")
    assert "; Layer: Attention\n" in gcode
    assert "Layer: Attention !" in message
    assert _export(tmp_path, monkeypatch, "Cut")[1] == []


def test_message_stays_short(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A drawing can have thousands of shapes."""
    gcode, (message,) = _export(tmp_path, monkeypatch, "Cut", shapes=30)
    assert not set("!~?") & set(gcode)
    assert len(message.splitlines()) == 7 and message.endswith("…")
