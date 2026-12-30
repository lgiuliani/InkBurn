"""Tests for the settings kept in the drawing."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import re
from pathlib import Path

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.document import DocumentSettings
from models.machine import MachineSettings, Origin
from persistence.preferences import save_document_defaults
from persistence.svg_io import load_document_settings, save_document_settings

_LAYERS = """<g inkscape:groupmode="layer" id="low" data-job-0='{"type":"fill",
  "params":{"angle":0,"spacing":2}}'><path id="f" d="M 60 10 h 20 v 10 h -20 Z"/></g>
  <g inkscape:groupmode="layer" id="top" data-job-0='{"type":"cut"}'><path
  id="c" d="M 20 30 h 10 v 20 h -10 Z"/></g></svg>"""


def _svg(attributes: str = "") -> bytes:
    """Build a drawing with a cut above a fill."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape='
        '"http://www.inkscape.org/namespaces/inkscape" width="100mm" '
        f'height="80mm" viewBox="0 0 100 80" {attributes}>{_LAYERS}'
    ).encode()


def _export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    svg: bytes,
    settings: MachineSettings,
) -> tuple[list[str], list[str]]:
    """Export a drawing; the prepared copy has lost the attributes of the root.

    Returns:
        The lines of G-code and the messages.
    """
    messages: list[str] = []
    monkeypatch.setattr(
        export_layers, "debug_output", lambda _s, text, *_: messages.append(text)
    )
    exporter = ExportGCode()
    exporter.tempdir = ""
    exporter._settings = settings
    exporter.document = inkex.load_svg(svg)

    def prepare() -> None:
        """Replace the document, as Inkscape does."""
        exporter.document = inkex.load_svg(_svg())
        exporter.svg = exporter.document.getroot()

    monkeypatch.setattr(exporter, "preprocess", prepare)
    monkeypatch.setattr(
        exporter, "document_path", lambda: str(tmp_path / "drawing.svg")
    )
    exporter.save(None)
    gcode = (tmp_path / "drawing.nc").read_text(encoding="utf-8")
    return re.sub(r"; Date: .*|id=\S+", "", gcode).splitlines(), messages


def _jobs(gcode: list[str]) -> list[str]:
    """Types of the jobs, in order."""
    return re.findall(r"; Job: (\w+)", "\n".join(gcode))


_INI = MachineSettings(origin=Origin.DRAWING_CORNER, cut_last=True)
_FACTORY = MachineSettings()


def test_drawing_without_attributes_uses_the_ini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An old drawing behaves as before."""
    gcode, _ = _export(tmp_path, monkeypatch, _svg(), _INI)
    assert _jobs(gcode) == ["fill", "cut"]
    explicit = 'data-inkburn-origin="drawing_corner" data-inkburn-cut-last="true"'
    assert gcode == _export(tmp_path, monkeypatch, _svg(explicit), _FACTORY)[0]


def test_attributes_win_over_the_ini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They are read before the document is replaced."""
    attributes = 'data-inkburn-origin="page_corner" data-inkburn-cut-last="false"'
    gcode, _ = _export(tmp_path, monkeypatch, _svg(attributes), _INI)
    assert _jobs(gcode) == ["cut", "fill"]
    assert gcode == _export(tmp_path, monkeypatch, _svg(), _FACTORY)[0]


def test_work_area_check_uses_the_drawing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """From the corner of the drawing, the same objects fit in the area."""
    settings = MachineSettings(work_width=70, work_height=70)
    _, messages = _export(tmp_path, monkeypatch, _svg(), settings)
    assert any("leaves the work area" in text for text in messages)
    attribute = 'data-inkburn-origin="drawing_corner"'
    _, messages = _export(tmp_path, monkeypatch, _svg(attribute), settings)
    assert not any("work area" in text for text in messages)


def test_each_missing_attribute_has_its_own_default() -> None:
    """One attribute alone is enough."""
    root = inkex.load_svg(_svg('data-inkburn-cut-last="false"')).getroot()
    assert load_document_settings(
        root, DocumentSettings.defaults(_INI)
    ) == DocumentSettings(Origin.DRAWING_CORNER, False)


@pytest.mark.parametrize("origin", Origin)
@pytest.mark.parametrize("cut_last", [True, False])
def test_round_trip(origin: Origin, cut_last: bool) -> None:
    """What is written is read back, whatever the defaults."""
    root = inkex.load_svg(_svg()).getroot()
    settings = DocumentSettings(origin, cut_last)
    save_document_settings(root, settings)
    for defaults in (_INI, _FACTORY):
        assert (
            load_document_settings(root, DocumentSettings.defaults(defaults))
            == settings
        )


def test_defaults_leave_the_other_keys_alone(tmp_path: Path) -> None:
    """Even the keys that this version does not know, or that are missing."""
    path = tmp_path / "inkburn.ini"
    path.write_text("[InkBurn]\nmax_power = 900\nfuture = 1\n", encoding="utf-8")
    save_document_defaults(DocumentSettings(Origin.PAGE_CENTER, True), str(path))
    assert path.read_text(encoding="utf-8").split() == (
        "[InkBurn] max_power = 900 future = 1 origin = page_center cut_last = true"
    ).split()


@pytest.mark.parametrize("value", ["", "center", "PAGE_CENTER", "page_center "])
def test_unknown_start_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """The export goes on with the default one, and tells which."""
    expected, before = _export(tmp_path, monkeypatch, _svg(), _INI)
    svg = _svg(f'data-inkburn-origin="{value}"')
    gcode, messages = _export(tmp_path, monkeypatch, svg, _INI)
    assert gcode == expected
    (message,) = [text for text in messages if text not in before]
    assert f"'{value}'" in message and "Drawing, bottom-left corner" in message


@pytest.mark.parametrize("value", ["", "yes", "True", "1"])
def test_unknown_cut_order(value: str) -> None:
    """It used to count as a no, without a message."""
    root = inkex.load_svg(_svg(f'data-inkburn-cut-last="{value}"')).getroot()
    settings = load_document_settings(root, DocumentSettings.defaults(_INI))
    assert settings.cut_last is True
    assert f"'{value}'" in settings.rejected[0]


def test_saving_replaces_the_unknown_values() -> None:
    """The next export has nothing to report."""
    wrong = 'data-inkburn-origin="here" data-inkburn-cut-last="maybe"'
    root = inkex.load_svg(_svg(wrong)).getroot()
    settings = load_document_settings(root, DocumentSettings.defaults(_INI))
    assert len(settings.rejected) == 2
    save_document_settings(root, settings)
    again = load_document_settings(root, DocumentSettings.defaults(_FACTORY))
    assert (again, again.rejected) == (settings, ())
