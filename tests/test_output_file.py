"""Tests for the way the G-code file is written."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gc
import time
import warnings
from pathlib import Path

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.machine import MachineSettings

SVG = b"""<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="50mm" height="50mm" viewBox="0 0 50 50">
  <g inkscape:groupmode="layer" id="L" data-job-0='{"type":"contour"}'>
   <path id="p" d="M 0 0 H 9 V 9 Z"/></g></svg>"""


@pytest.fixture
def exporter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ExportGCode:
    """Prepare an export over an existing file."""
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    exporter = ExportGCode()
    exporter._settings = MachineSettings()
    exporter.tempdir = str(tmp_path)
    exporter.document = inkex.load_svg(SVG)
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    (tmp_path / "d.nc").write_text("previous", encoding="utf-8")
    return exporter


def test_complete_file_replaces_the_previous_one(
    exporter: ExportGCode, tmp_path: Path
) -> None:
    """Nothing else is left in the folder."""
    exporter.save(None)
    assert (tmp_path / "d.nc").read_text(encoding="utf-8").endswith("M2\n")
    assert [path.name for path in tmp_path.iterdir()] == ["d.nc"]


def test_error_keeps_the_previous_file(
    exporter: ExportGCode, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A truncated program would leave the laser on."""

    def fail(*_args: object) -> None:
        """Stop in the middle of the file."""
        raise RuntimeError("broken")

    monkeypatch.setattr(export_layers.GCodeGenerator, "add_job", fail)
    with pytest.raises(RuntimeError):
        exporter.save(None)
    assert (tmp_path / "d.nc").read_text(encoding="utf-8") == "previous"
    assert [path.name for path in tmp_path.iterdir()] == ["d.nc"]


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_scan_offset_that_is_not_finite_stops_the_export(
    exporter: ExportGCode, tmp_path: Path, value: float
) -> None:
    """No program with ``Xnan`` replaces the previous file."""
    # Set afterwards, because the settings refuse it.
    exporter._settings.scan_offsets = ((3000.0, value),)
    exporter.document = inkex.load_svg(
        SVG.replace(b'"contour"', b'"fill"').replace(b"<path", b'<path style="fill:#000"')
    )
    with pytest.raises(ValueError, match="finite"):
        exporter.save(None)
    assert (tmp_path / "d.nc").read_text(encoding="utf-8") == "previous"


def test_locked_file_is_explained(
    exporter: ExportGCode, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The user learns which file is in use."""

    def refuse(*_args: object) -> None:
        """Behave like Windows with a file open elsewhere."""
        raise PermissionError(13, "in use")

    monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(inkex.AbortExtension, match=r"d\.nc cannot be written: in use"):
        exporter.save(None)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has its own function")
def test_file_is_opened_without_waiting_nor_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inkscape shows every warning, even that of a program still running."""
    name = "open" if sys.platform == "darwin" else "xdg-open"
    opener = tmp_path / name
    opener.write_text(f'#!/bin/sh\necho "$1" > "{tmp_path}/opened"\nexec sleep 1\n')
    opener.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    start = time.monotonic()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        export_layers._open_file(tmp_path / "a b.nc")
        gc.collect()
    assert time.monotonic() - start < 0.9
    assert not [w for w in caught if issubclass(w.category, ResourceWarning)]
    os.wait()
    assert (tmp_path / "opened").read_text().strip() == str(tmp_path / "a b.nc")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has its own function")
def test_missing_opener_is_an_os_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The export turns it into a message."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(OSError):
        export_layers._open_file(tmp_path / "a.nc")
