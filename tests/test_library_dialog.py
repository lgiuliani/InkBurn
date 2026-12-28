"""Tests for the Material Library. They need GTK: run them with Inkscape's Python."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from typing import List

import pytest

pytest.importorskip("gi")

from config_core.library_ui import LibraryWindow, _field_columns
from dialog_tools import press
from models.job import Job, JobType
from models.library import EntryKey, Library, MachineId, machine_values
from models.machine import MachineSettings
from translation_tools import use_french

_A = MachineId("Maker", "A")
_B = MachineId("Maker", "B")
_CUT_A = EntryKey(_A, "Plywood", JobType.CUT)
_CUT_B = EntryKey(_B, "Plywood", JobType.CUT)


@pytest.fixture
def editor() -> LibraryWindow:
    """Open a library of two machines, one of them with a material."""
    library = Library()
    library.machines[_A] = machine_values(
        MachineSettings(max_power=1000, max_speed=6000, module_power=10)
    )
    library.machines[_B] = machine_values(
        MachineSettings(max_power=255, max_speed=700, module_power=5)
    )
    library.store_jobs(_A, "Plywood", [Job.create_default(t) for t in JobType])
    return LibraryWindow(library)


def _edit(editor: LibraryWindow, key: EntryKey, name: str, text: str) -> None:
    """Type a value in the table of materials."""
    row = [row.key for row in editor._materials.rows].index(key)
    editor._materials._on_edited(None, str(row), text, name)


def _copy_to_b(editor: LibraryWindow) -> None:
    """Copy the material to the second machine."""
    editor._materials._view.get_selection().select_path(0)
    editor._copy_target.set_active(1)
    press(editor.window, "Copy")


def test_copy_keeps_the_percentage(editor: LibraryWindow) -> None:
    """A copied power is scaled to the other machine."""
    _copy_to_b(editor)
    source, copied = (editor.library.entries[key] for key in (_CUT_A, _CUT_B))
    assert copied["power_max"] / 255 == pytest.approx(
        source["power_max"] / 1000, abs=0.01
    )


def test_values_are_edited_and_checked(editor: LibraryWindow) -> None:
    """A value above the limits is kept with a warning, a bad one refused."""
    _copy_to_b(editor)
    _edit(editor, _CUT_B, "speed", "650,5")
    assert editor.library.entries[_CUT_B]["speed"] == 650.5
    assert not editor._message.get_text()
    _edit(editor, _CUT_B, "speed", "900")
    assert "Maker B" in editor._message.get_text()
    _edit(editor, _CUT_B, "speed", "abc")
    assert editor.library.entries[_CUT_B]["speed"] == 900.0


def test_empty_cell_forgets_the_value(editor: LibraryWindow) -> None:
    """An empty cell means unknown."""
    _edit(editor, _CUT_A, "speed", "")
    assert "speed" not in editor.library.entries[_CUT_A]


def test_filters(editor: LibraryWindow) -> None:
    """The table shows what matches the name and the action."""
    editor._new_name.set_text("Cork")
    press(editor.window, "+ Add")
    editor._name_filter.set_text("PLY")
    editor._type_filter.set_active(1)
    shown: List[EntryKey] = [row.key for row in editor._materials.rows]
    assert shown == [_CUT_A]


def test_renamed_machine_is_followed(editor: LibraryWindow) -> None:
    """Two renamings in a row still point to the first name."""
    editor._rename_machine(_A, 1, "A1")
    editor._rename_machine(MachineId("Maker", "A1"), 1, "A2")
    assert editor.renamed == {_A: MachineId("Maker", "A2")}
    editor._rename_machine(_B, 1, "A2")
    assert _B in editor.library.machines


def test_save_and_cancel(editor: LibraryWindow) -> None:
    """Only the save button asks for the file to be written."""
    press(editor.window, "Cancel")
    assert not editor.saved
    editor = LibraryWindow(editor.library)
    press(editor.window, "Save & Close")
    assert editor.saved


def test_comment_column(editor: LibraryWindow) -> None:
    """A comment typed on one action shows on all those of the material."""
    editor._edit_title(_CUT_A, 3, "Smells")
    assert editor.library.comment(_A, "Plywood") == "Smells"
    assert {row.titles[3] for row in editor._materials.rows} == {"Smells"}
    editor._edit_title(_CUT_A, 0, "Birch")
    assert editor.library.comment(_A, "Birch") == "Smells"


def _pick(editor: LibraryWindow, key: EntryKey, name: str, line: int) -> None:
    """Pick a line in the list of a cell, as GTK does."""
    table = editor._materials
    row = str([row.key for row in table.rows].index(key))
    position = [spec.name for spec in _field_columns()].index(name)
    column = table._view.get_columns()[4 + position]
    renderer = column.get_cells()[0]
    choices = renderer.get_property("model")
    renderer.emit("changed", row, choices.get_iter(line))
    renderer.emit("edited", row, choices[line][0])


@pytest.mark.parametrize("french", [False, True])
def test_choices_give_values(
    editor: LibraryWindow, monkeypatch: pytest.MonkeyPatch, french: bool
) -> None:
    """The library receives values, whatever the language of the lists."""
    if french:
        use_french(monkeypatch)
        editor = LibraryWindow(editor.library)
    raster = _CUT_A._replace(job_type=JobType.RASTER)
    _pick(editor, raster, "dither", 2)
    _pick(editor, raster, "laser_mode", 0)
    _pick(editor, raster, "air_assist", 1)
    values = editor.library.entries[raster]
    assert (values["dither"], values["laser_mode"], values["air_assist"]) == (
        "threshold", "M3", False,
    )
    editor._type_filter.set_active_id("raster")
    assert [row.key for row in editor._materials.rows] == [raster]
    editor._type_filter.set_active(0)
    editor._machine_filter.set_active(2)
    assert not editor._materials.rows
    editor._machine_filter.set_active(1)
    assert len(editor._materials.rows) == len(JobType)


def test_window_in_french(
    editor: LibraryWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Titles, messages and plurals are translated."""
    use_french(monkeypatch)
    editor = LibraryWindow(editor.library)
    assert editor.window.get_title().endswith("Réglages des matériaux (bibliothèque)")
    assert editor._materials.rows[0].titles[1] == "Découpe"
    _edit(editor, _CUT_A, "speed", "abc")
    assert "un nombre est attendu" in editor._message.get_text()
    editor._materials._view.get_selection().select_path(0)
    editor._copy_target.set_active(1)
    press(editor.window, "Copier")
    assert editor._message.get_text().startswith("4 actions copiées vers Maker B")
