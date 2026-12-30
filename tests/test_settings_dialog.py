"""Tests for Settings. They need GTK: run them with Inkscape's Python."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dataclasses import fields, replace
from pathlib import Path

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

import config_global as dialog
import persistence.materials as materials
import persistence.preferences as preferences
from constants import VERSION
from dialog_tools import hidden_height, press, show, walk
from translation_tools import use_french
from models.document import DocumentSettings
from models.library import MACHINE_SPECS, MachineId
from models.machine import AirCommand, DebugLevel, MachineSettings, Origin

_CUSTOM = MachineSettings(
    manufacturer="Maker",
    model="A",
    max_power=900,
    max_speed=5000,
    travel_speed=5500,
    resolution=0.05,
    kerf_width=0.18,
    laser_mode=False,
    air_command=AirCommand.M8,
    acceleration=800.0,
    work_width=410.0,
    work_height=400.0,
    rapid_gap=7.0,
    scan_offsets=((3000.0, 0.05),),
    origin=Origin.PAGE_CENTER,
    cut_last=True,
    debug_level=DebugLevel.INFO,
    path_optimization=False,
    direction_optimization=False,
    module_power=10.0,
    autolaunch=True,
    arcs=True,
    start_gcode="G4 P1\n; a",
    end_gcode="G0 X1",
)
"""Settings that all differ from the defaults."""


@pytest.fixture(autouse=True)
def isolated_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep the files of the user out of the tests."""
    monkeypatch.setattr(materials, "_LIBRARY_PATH", tmp_path / "materials.json")
    monkeypatch.setattr(preferences, "_INI_PATH", str(tmp_path / "inkburn.ini"))
    preferences.save_machine_settings(_CUSTOM)


def _open() -> dialog.SettingsWindow:
    """Open the window on the saved files."""
    return dialog.SettingsWindow(
        preferences.load_machine_settings(), materials.load_library()
    )


def _name(window: dialog.SettingsWindow, maker: str, model: str) -> None:
    """Type the name of a machine."""
    window._maker.get_child().set_text(maker)
    window._model.get_child().set_text(model)


def test_tabs_match_what_the_library_keeps() -> None:
    """The Machine tab holds exactly what is saved with the machine."""
    machine = {f.name for f in (*dialog._MACHINE_LEFT, *dialog._MACHINE_RIGHT)}
    others = {f.name for f in (*dialog._PREFERENCES_LEFT, *dialog._PREFERENCES_RIGHT)}
    assert machine == {spec.name for spec in MACHINE_SPECS}
    document = {f.name for f in fields(DocumentSettings)} - {"rejected"}
    groups = (machine, others, document, {"manufacturer", "model"})
    names = [name for group in groups for name in group]
    assert sorted(names) == sorted(f.name for f in fields(MachineSettings))
    assert set(dialog._TOOLTIPS) == machine | others


def test_settings_survive_a_round_trip() -> None:
    """Saving without a change keeps every value, and registers the machine."""
    press(_open().window, "Save")
    assert preferences.load_machine_settings() == _CUSTOM
    assert MachineId("Maker", "A") in materials.load_library().machines


def test_picking_a_machine_loads_it_and_keeps_preferences() -> None:
    """Characteristics follow the machine; preferences do not."""
    press(_open().window, "Save")
    window = _open()
    _name(window, "Maker", "B")
    window._widgets["max_power"].set_value(255)
    window._widgets["autolaunch"].set_active(False)
    press(window.window, "Save")
    assert preferences.load_machine_settings().max_power == 255

    window = _open()
    assert [row[0] for row in window._model.get_model()] == ["A", "B"]
    window._model.set_active(0)
    press(window.window, "Save")
    assert preferences.load_machine_settings() == replace(_CUSTOM, autolaunch=False)


def test_bad_scan_offsets_are_refused() -> None:
    """The window stays open and nothing is saved."""
    window = _open()
    window._widgets["scan_offsets"].set_text("3000")
    window._widgets["max_power"].set_value(1)
    show(window.window)
    window._tabs.set_current_page(1)
    press(window.window, "Save")
    assert window.window.get_visible()
    assert window._tabs.get_current_page() == dialog._MACHINE_TAB
    press(window.window, "Cancel")
    assert preferences.load_machine_settings() == _CUSTOM


def test_defaults_changed_meanwhile_are_kept() -> None:
    """Another window may set the document defaults while this one is open."""
    window = _open()
    preferences.save_document_defaults(DocumentSettings(Origin.DRAWING_CENTER, False))
    press(window.window, "Save")
    assert preferences.load_machine_settings() == replace(
        _CUSTOM, origin=Origin.DRAWING_CENTER, cut_last=False
    )


def test_reset_keeps_the_machine_name() -> None:
    """Defaults replace every value but the name and those of the document."""
    window = _open()
    press(window.window, "Reset Defaults")
    press(window.window, "Save")
    assert preferences.load_machine_settings() == replace(
        MachineSettings(),
        manufacturer="Maker",
        model="A",
        origin=_CUSTOM.origin,
        cut_last=_CUSTOM.cut_last,
    )


def test_everything_is_visible() -> None:
    """The window opens at the size of its content."""
    window = _open().window
    show(window)
    area = dialog.Gdk.Display.get_default().get_monitor(0).get_workarea()
    if area.height > 900 and area.width > 1400:
        assert hidden_height(window) == 0
    window.destroy()


def test_window_in_french(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labels, tooltips and lists are translated, and nothing is cut."""
    use_french(monkeypatch)
    window = _open()
    show(window.window)
    assert window.window.get_title() == "Ink/Burn\u00a0: Paramètres"
    assert window._widgets["laser_mode"].get_label() == "Mode laser ($32=1)"
    assert window._widgets["arcs"].get_tooltip_text().startswith("Courbes plus lisses")
    assert window._widgets["debug_level"].get_active_text() == "Informations"
    area = dialog.Gdk.Display.get_default().get_monitor(0).get_workarea()
    if area.height > 900 and area.width > 1400:
        assert hidden_height(window.window) == 0
    labels = [w for w in walk(window.window) if isinstance(w, dialog.Gtk.Label)]
    assert not any(label.get_layout().is_ellipsized() for label in labels)


def test_saved_files_do_not_depend_on_the_language(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The settings and the library hold values, not shown texts."""

    def saved(button: str) -> tuple[bytes, bytes]:
        """Reset, save and read both files."""
        preferences.save_machine_settings(_CUSTOM)
        window = _open()
        window._widgets["air_command"].set_active_id("none")
        window._widgets["debug_level"].set_active_id("critical")
        press(window.window, button)
        return (
            (tmp_path / "inkburn.ini").read_bytes(),
            (tmp_path / "materials.json").read_bytes(),
        )

    english = saved("Save")
    assert b"critical" in english[0]
    use_french(monkeypatch)
    assert saved("Enregistrer") == english


def test_version_is_shown() -> None:
    """It is visible whichever tab is open."""
    window = _open()
    show(window.window)
    (label,) = [
        w
        for w in walk(window.window)
        if isinstance(w, Gtk.Label) and w.get_text() == f"Ink/Burn {VERSION}"
    ]
    assert label.get_mapped() and not label.is_ancestor(window._tabs)
    window.window.destroy()
