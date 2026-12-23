"""Tests for the document preparation run by Inkscape before an export."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import inkex.command
import inkex.extensions
import pytest
from inkex.command import ProgramRunError

import export_layers
from export_layers import ExportGCode

SVG = b"""<svg xmlns="http://www.w3.org/2000/svg"><text id="t">Hi</text></svg>"""


def _exporter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run: object) -> ExportGCode:
    """Build an exporter whose Inkscape calls go to *run*."""
    monkeypatch.setattr(inkex.extensions, "inkscape", run)
    monkeypatch.setattr(export_layers, "inkscape", run, raising=False)
    exporter = ExportGCode()
    exporter.document = inkex.load_svg(SVG)
    exporter.svg = exporter.document.getroot()
    exporter.tempdir = str(tmp_path)
    return exporter


def test_clones_are_unlinked_before_path_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inkscape 1.4.3 crashes when a clone's original is converted first."""
    calls: list[str] = []

    def run(_file: str, actions: str) -> None:
        """Record the requested actions."""
        calls.append(actions)

    _exporter(tmp_path, monkeypatch, run).preprocess()
    (actions,) = [call.split(";") for call in calls]
    assert actions.index("clone-unlink-recursively") < actions.index("object-to-path")
    assert "object-unlink-clones" not in actions
    assert "select-by-element:use" not in actions
    assert "select-by-element:text" in actions


def test_inkscape_crash_aborts_the_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed preparation never leads to incomplete G-code."""

    def crash(_file: str, actions: str) -> None:
        """Fail like a crashed Inkscape."""
        raise ProgramRunError("inkscape", 139, b"boom", b"", [])

    svg_path = tmp_path / "drawing.svg"
    exporter = _exporter(tmp_path, monkeypatch, crash)
    monkeypatch.setattr(exporter, "document_path", lambda: str(svg_path))
    with pytest.raises(inkex.AbortExtension):
        exporter.save(None)
    assert not svg_path.with_suffix(".nc").exists()
