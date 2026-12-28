"""Tests for the translated texts and their catalogs."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib.util
import re
from pathlib import Path
from string import Formatter
from types import ModuleType
from typing import List, Set

import inkex
import pytest

import export_layers
import translation
from models.calibration import KerfPlan, ScanOffsetPlan
from models.grid import Axis, GridPlan
from models.job import Job, JobType, job_type_label
from models.layer import Layer
from models.limits import job_warnings
from models.machine import MachineSettings, parse_scan_offsets
from svg_calibration import draw_kerf_test, draw_scan_offset_test
from svg_grid import draw_grid
from translation_tools import LOCALE, use_french

_ROOT = LOCALE.parent
_CATALOGS = sorted(LOCALE.glob("*/LC_MESSAGES/inkburn.po"))
_LANGUAGES = [path.parent.parent.name for path in _CATALOGS]


def _tool() -> ModuleType:
    """Load the development script, which needs Babel."""
    pytest.importorskip("babel")
    path = _ROOT / "tools" / "translations.py"
    spec = importlib.util.spec_from_file_location("translations_tool", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fields(text: str) -> Set[str]:
    """Names between braces in a text."""
    return {name for _, name, _, _ in Formatter().parse(text) if name is not None}


def test_english_without_a_catalog() -> None:
    """The tests, like a missing language, show the texts of the code."""
    assert translation._("Settings") == "Settings"
    assert translation.ngettext("{n} job", "{n} jobs", 1) == "{n} job"
    assert translation.ngettext("{n} job", "{n} jobs", 2) == "{n} jobs"
    with pytest.raises(ValueError, match="Expected speed:offset, got '3000'"):
        parse_scan_offsets("3000")


def test_unknown_language_falls_back_to_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inkscape can pass the folder without a catalog for its language."""
    use_french(monkeypatch)
    monkeypatch.setenv("LANGUAGE", "eo")
    assert translation._("Settings") == "Settings"


def test_other_domain_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """The catalog of Inkscape itself is never used."""
    use_french(monkeypatch)
    monkeypatch.setattr(translation.localization, "GETTEXT_DOMAIN", "inkscape")
    assert translation._("Settings") == "Settings"


def test_messages_in_french(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fields are filled after the translation."""
    use_french(monkeypatch)
    assert translation._("Settings") == "Paramètres"
    with pytest.raises(ValueError, match="Format attendu.*3000"):
        parse_scan_offsets("3000")
    with pytest.raises(ValueError, match="Deux nombres.*a:1"):
        parse_scan_offsets("a:1")


def test_template_is_up_to_date() -> None:
    """Run ``python tools/translations.py`` when this fails."""
    tool = _tool()
    with tool.TEMPLATE.open("rb") as source:
        saved = tool.read_po(source)
    assert {m.id for m in saved} == {m.id for m in tool.build_template()}


@pytest.mark.parametrize("language", _LANGUAGES)
def test_catalog_is_consistent(language: str) -> None:
    """Same fields as in English, and a compiled file that matches."""
    tool = _tool()
    path = LOCALE / language / "LC_MESSAGES" / "inkburn.po"
    with path.open("rb") as source:
        catalog = tool.read_po(source, locale=language)
    with path.with_suffix(".mo").open("rb") as source:
        compiled = translation.gettext.GNUTranslations(source)
    for message in catalog:
        if not message.id or not tool._is_done(message.string):
            continue
        if isinstance(message.id, tuple):
            english, forms = set.union(*map(_fields, message.id)), message.string
            assert all(_fields(form) <= english for form in forms), message.id
            continue
        assert _fields(message.string) == _fields(message.id), message.id
        assert compiled.gettext(message.id) == message.string


def test_french_is_complete() -> None:
    """Every text of the template has a French translation."""
    tool = _tool()
    path = LOCALE / "fr" / "LC_MESSAGES" / "inkburn.po"
    with path.open("rb") as source:
        catalog = tool.read_po(source, locale="fr")
    missing = [
        message.id
        for message in tool.build_template()
        if message.id
        and not (message.id in catalog and tool._is_done(catalog[message.id].string))
    ]
    assert not missing


def test_jobs_in_french(monkeypatch: pytest.MonkeyPatch) -> None:
    """Summaries and warnings are translated, what is saved is not."""
    layer = Layer("a", "A", jobs=[Job.create_default(kind) for kind in JobType])
    settings = MachineSettings(max_speed=700)
    saved = [job.to_json() for job in layer.jobs]
    assert layer.jobs[0].get_summary() == "[✓] S600 F800 1× M3"
    assert layer.jobs[3].get_summary() == "[✓] 300DPI S0-600 horizontal M4"
    assert layer.get_summary() == "4 jobs, 4 active"
    assert job_warnings(layer.jobs[:1], settings) == [
        "Cut: feed rate 800 is above the machine limit 700"
    ]
    use_french(monkeypatch)
    assert job_type_label(JobType.RASTER) == "Image"
    assert layer.jobs[3].get_summary() == "[✓] 300DPI S0-600 horizontale M4"
    assert layer.get_summary() == "4 jobs (actifs\u00a0: 4)"
    layer.jobs = layer.jobs[:1]
    assert layer.get_summary() == "1 job (actif\u00a0: 1)"
    assert "vitesse 800" in job_warnings(layer.jobs, settings)[0]
    assert saved[:1] == [job.to_json() for job in layer.jobs]


def test_patterns_are_drawn_in_english(monkeypatch: pytest.MonkeyPatch) -> None:
    """Texts and layer names added to the drawing do not follow the interface."""
    job, label = Job.create_default(JobType.FILL), Job.create_default(JobType.CONTOUR)
    speeds, powers = Axis("speed", 1000, 3000, 2), Axis("power_max", 100, 300, 2)

    def drawing() -> bytes:
        """Draw every pattern, and hide the random identifiers."""
        svg = inkex.load_svg(
            b'<svg xmlns="http://www.w3.org/2000/svg" width="200mm" height="200mm"/>'
        ).getroot()
        draw_grid(svg, GridPlan("MDF", job, powers, speeds, 8, 3, label))
        cut = Job.create_default(JobType.CUT)
        draw_kerf_test(svg, KerfPlan("MDF", cut, 5, 5, 20, label))
        draw_scan_offset_test(svg, ScanOffsetPlan("MDF", job, speeds, 5, 20, label))
        uuid = rb"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
        return re.sub(uuid + rb'|\bid="[^"]*"', b"", svg.tostring())

    english = drawing()
    assert b"Labels" in english and b"Fill" in english
    use_french(monkeypatch)
    assert drawing() == english


def test_export_in_french(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The messages are translated; the G-code is the same, comments included."""
    layers = "".join(
        f'<g inkscape:groupmode="layer" id="{kind.value}" inkscape:label="Pièce"'
        f" data-job-0='{Job.create_default(kind).to_json()}'>"
        '<path d="M 10 10 h 10 v 10 h -10 Z"/></g>'
        for kind in JobType
    )
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape='
        '"http://www.inkscape.org/namespaces/inkscape" width="50mm" height="50mm" '
        f'viewBox="0 0 50 50">{layers}</svg>'
    )
    shown: List[str] = []
    monkeypatch.setattr(
        export_layers, "debug_output", lambda _s, message, *_: shown.append(message)
    )
    monkeypatch.setattr(export_layers, "compensate_cuts", lambda *_: {})

    def export() -> str:
        """Write the G-code, without its date."""
        shown.clear()
        exporter = export_layers.ExportGCode()
        exporter._settings = MachineSettings(max_speed=700)
        exporter.tempdir = str(tmp_path)
        exporter.document = inkex.load_svg(text.encode())
        monkeypatch.setattr(exporter, "preprocess", lambda: None)
        exporter.write_gcode(tmp_path / "d.nc", "d")
        lines = (tmp_path / "d.nc").read_text(encoding="utf-8").splitlines()
        return "\n".join(line for line in lines if "Date" not in line)

    english = export()
    assert "Job: fill" in english and english.isascii()
    assert any("Estimated time: at least" in message for message in shown)
    count = len(shown)
    use_french(monkeypatch)
    assert export() == english
    assert len(shown) == count
    assert any("Durée estimée\u00a0: au moins" in message for message in shown)
    assert any("aucune image" in message for message in shown)
    assert not any("Layer" in message for message in shown)
