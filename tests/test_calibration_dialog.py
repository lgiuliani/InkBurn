"""Tests for the calibration windows. They need GTK."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dataclasses import replace

import pytest

pytest.importorskip("gi")

import config_global
from config_core.calibration_ui import KerfWindow, ScanOffsetWindow
from dialog_tools import press, show
from models.grid import Axis
from models.job import JobType, LaserMode
from models.library import EntryKey, Library, MachineId
from models.machine import MachineSettings
from translation_tools import use_french

_SETTINGS = MachineSettings(manufacturer="Maker", model="A", acceleration=1000)


def _library() -> Library:
    """Create a library with one material."""
    library = Library()
    machine = MachineId("Maker", "A")
    library.put(
        EntryKey(machine, "MDF", JobType.CUT),
        {
            "speed": 250.0, "power_max": 850.0, "passes": 2, "kerf_width": 0.2,
            "laser_mode": "M3", "air_assist": True,
        },
    )
    library.put(
        EntryKey(machine, "MDF", JobType.FILL),
        {"speed": 3000.0, "power_max": 150.0, "passes": 2, "spacing": 0.125,
         "laser_mode": "M4", "air_assist": False},
    )
    return library


def test_kerf_window_uses_the_material() -> None:
    """The cut is the one saved for the material."""
    window = KerfWindow(_SETTINGS, _library())
    window._material.set_active(0)
    show(window.window)
    press(window.window, "Add to the drawing")
    plan = window.plan
    assert (plan.material, plan.strips, plan.strip_width, plan.height) == (
        "MDF", 10, 5, 25,
    )
    job = plan.cut_job()
    assert (job.type, job.speed, job.power_max, job.passes) == (
        JobType.CUT, 250, 850, 2,
    )
    assert job.params["kerf_width"] == 0.2


def test_scan_offset_window_uses_the_material() -> None:
    """The speeds cover the machine, whatever that of the material."""
    window = ScanOffsetWindow(_SETTINGS, _library())
    window._material.set_active(0)
    show(window.window)
    press(window.window, "Add to the drawing")
    plan = window.plan
    assert plan.speeds == Axis("speed", 1000, 6000, 5)
    assert (plan.job.power_max, plan.job.laser_mode) == (150, LaserMode.M4)
    assert plan.job.air_assist is False


def test_scan_offset_window_asks_to_empty_the_table() -> None:
    """The export applies the table to this test too."""
    window = ScanOffsetWindow(_SETTINGS, _library())
    assert "Empty the 'Scan offsets'" in window.window.get_tooltip_text()
    assert "Scan Offset Test" in config_global._TOOLTIPS["scan_offsets"]
    assert window._message.get_text() == ""
    filled = replace(_SETTINGS, scan_offsets=((3000.0, 0.1),))
    window = ScanOffsetWindow(filled, _library())
    assert "empty them before exporting" in window._message.get_text()


def test_scan_offset_needs_the_acceleration() -> None:
    """Without it there is no overscan."""
    window = ScanOffsetWindow(replace(_SETTINGS, acceleration=0), _library())
    assert "acceleration is unknown" in window._message.get_text()


def test_reversed_speeds_are_refused() -> None:
    """The window stays open."""
    window = ScanOffsetWindow(_SETTINGS, _library())
    window._speeds.highest.set_value(500)
    show(window.window)
    press(window.window, "Add to the drawing")
    assert window.plan is None
    assert "above the highest" in window._message.get_text()


def test_windows_in_french(monkeypatch: pytest.MonkeyPatch) -> None:
    """Titles, notes and buttons are translated; the pattern is the same."""
    english = KerfWindow(_SETTINGS, _library())
    press(english.window, "Add to the drawing")
    use_french(monkeypatch)
    window = KerfWindow(_SETTINGS, _library())
    assert window.window.get_title() == "Ink/Burn\u00a0: Test du trait de coupe (kerf)"
    window._material.get_child().set_text("Cork")
    assert "«\u00a0Découpe\u00a0»" in window._message.get_text()
    window._material.get_child().set_text("")
    press(window.window, "Ajouter au dessin")
    assert window.plan.title() == english.plan.title()
    settings = replace(_SETTINGS, scan_offsets=((3000.0, 0.1),))
    offsets = ScanOffsetWindow(settings, _library())
    assert "décalages aller-retour" in offsets._message.get_text()
