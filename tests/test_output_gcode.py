"""Tests for the G-code format of the File menu."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import io
import re
from pathlib import Path
from typing import Type

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.machine import MachineSettings
from output_gcode import OutputGCode

_SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:xlink="http://www.w3.org/1999/xlink"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="80mm" viewBox="0 0 100 80">
  <g inkscape:groupmode="layer" id="a" inkscape:label="Pièce"
  data-job-0='{{"type":"cut"}}' data-job-1='{{"type":"raster"}}'>
  <path id="c" d="M 20 30 h 10 v 20 h -10 Z"/>{extra}</g></svg>"""


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Folder of the document, apart from the temporary files."""
    path = tmp_path / "document"
    path.mkdir()
    return path


@pytest.fixture
def messages(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect the messages shown to the user."""
    shown: list[str] = []
    monkeypatch.setattr(
        export_layers, "debug_output", lambda _s, text, *_: shown.append(text)
    )
    return shown


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Collect the files opened with the default program."""
    files: list[Path] = []
    monkeypatch.setattr(export_layers, "_open_file", files.append)
    return files


def _exporter(
    kind: Type[ExportGCode],
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    extra: str = "",
    document: str | None = None,
) -> ExportGCode:
    """Prepare an export that does not need Inkscape, with autolaunch on."""
    exporter = kind()
    exporter._settings = MachineSettings(autolaunch=True)
    exporter.tempdir = str(folder.parent)
    exporter.options.input_file = None
    exporter.document = inkex.load_svg(_SVG.format(extra=extra).encode())
    path = str(folder / "drawing.svg") if document is None else document
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: path)
    return exporter


def _without_dates(gcode: bytes) -> bytes:
    """Remove what differs between two runs."""
    return re.sub(rb"; Date: .*|id=\S+", b"", gcode)


def test_both_commands_give_the_same_gcode(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    messages: list[str],
    opened: list[Path],
) -> None:
    """Only the extension command writes beside the SVG and opens the file."""
    stream = io.BytesIO()
    _exporter(OutputGCode, folder, monkeypatch).save(stream)
    assert list(folder.iterdir()) == []
    assert opened == []
    sent_messages = list(messages)
    messages.clear()

    _exporter(ExportGCode, folder, monkeypatch).save(None)
    target = folder / "drawing.nc"
    assert opened == [target]
    assert messages == sent_messages
    assert _without_dates(stream.getvalue()) == _without_dates(target.read_bytes())
    assert stream.getvalue().endswith(b"M2\n")
    assert b"\r" not in stream.getvalue()


@pytest.mark.parametrize("method", ["add_job", "add_footer"])
def test_an_error_sends_nothing(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    messages: list[str],
    method: str,
) -> None:
    """Inkscape would keep a truncated program."""

    def fail(*_args: object) -> None:
        """Stop in the middle of the program."""
        raise RuntimeError("broken")

    monkeypatch.setattr(export_layers.GCodeGenerator, method, fail)
    stream = io.BytesIO()
    with pytest.raises(RuntimeError):
        _exporter(OutputGCode, folder, monkeypatch).save(stream)
    assert stream.getvalue() == b""


def test_unsaved_document(
    folder: Path, monkeypatch: pytest.MonkeyPatch, messages: list[str]
) -> None:
    """It has no path; a linked image that is not found is named."""
    image = '<image id="i" inkscape:label="Logo" xlink:href="logo.png" width="9" height="9"/>'
    stream = io.BytesIO()
    _exporter(OutputGCode, folder, monkeypatch, image, document="").save(stream)
    assert b"; Document: untitled\n" in stream.getvalue()
    assert any("Logo" in text for text in messages)
