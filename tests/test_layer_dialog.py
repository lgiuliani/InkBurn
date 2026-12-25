"""Tests for the layer dialog. They need GTK: run them with Inkscape's Python."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path
from typing import List

import pytest

pytest.importorskip("gi")

import config_core.ui as ui
import dialog_tools
import persistence.materials as materials
from models.job import Job, JobType
from models.layer import Layer
from models.library import Library, MachineId
from models.machine import MachineSettings

_MACHINE = MachineId("Maker", "A")


def _material_speed(name: str) -> float:
    """Read the cut speed of a material from the file."""
    job = Job.create_default(JobType.CUT)
    return materials.load_library().apply(_MACHINE, name, [job])[0].speed


def _store(name: str, speed: float) -> None:
    """Save a material in the file, as another window would."""
    library = materials.load_library()
    job = Job.create_default(JobType.CUT)
    job.speed = speed
    library.store_jobs(_MACHINE, name, [job])
    materials.save_library(library)


@pytest.fixture
def dialog(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ui.UIManager:
    """Open the dialog on one layer of every job type, away from user files."""
    monkeypatch.setattr(materials, "_LIBRARY_PATH", tmp_path / "materials.json")
    _store("Plywood", 321.0)
    layer = Layer("a", "Layer A", material="Plywood")
    for job_type in JobType:
        layer.add_job(job_type)
    manager = ui.UIManager(
        [layer], {}, MachineSettings(manufacturer="Maker", model="A")
    )
    manager._layer_tv.get_selection().select_path(0)
    manager._job_tv.get_selection().select_path(0)
    return manager


def test_library_is_not_read_again_while_editing(
    dialog: ui.UIManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Editing a value does not touch the disk."""
    reads: List[int] = []

    def load() -> Library:
        """Count the reads."""
        reads.append(1)
        return materials.load_library()

    monkeypatch.setattr(ui, "load_library", load)
    for speed in range(500, 600, 10):
        dialog._param_widgets["speed"].set_value(speed)
    assert dialog.layers[0].jobs[0].speed == 590.0
    assert not reads


def test_saving_keeps_what_another_window_saved(dialog: ui.UIManager) -> None:
    """The file is read again before it is written."""
    _store("Cork", 777.0)
    dialog._param_widgets["speed"].set_value(450)
    dialog._save_material()
    assert _material_speed("Plywood") == 450.0
    assert _material_speed("Cork") == 777.0


def test_apply_uses_the_material_just_saved(dialog: ui.UIManager) -> None:
    """A saved material is immediately available."""
    dialog._param_widgets["speed"].set_value(450)
    dialog._save_material()
    dialog._param_widgets["speed"].set_value(900)
    dialog._apply_material()
    assert dialog.layers[0].jobs[0].speed == 450.0


def test_deleted_material_is_gone(dialog: ui.UIManager) -> None:
    """Deleting updates the file and the list."""
    dialog._delete_material()
    assert "Plywood" not in materials.load_library().materials(_MACHINE)
    assert len(dialog._material_combo.get_model()) == 0


@pytest.mark.parametrize("position", range(len(JobType)))
def test_every_parameter_is_visible_and_explained(
    dialog: ui.UIManager, position: int
) -> None:
    """No job type needs scrolling, and each row has a tooltip."""
    dialog_tools.show(dialog.window)
    dialog._job_tv.get_selection().select_path(position)
    dialog_tools.show(dialog.window)
    assert all(row.get_tooltip_text() for row in dialog._detail_grid.get_children())
    area = ui.Gdk.Display.get_default().get_monitor(0).get_workarea()
    if area.width > ui._WINDOW_SIZE[0] and area.height > ui._WINDOW_SIZE[1] + 80:
        assert dialog_tools.hidden_height(dialog.window) == 0
    dialog.window.destroy()


def test_cancel_does_not_save(dialog: ui.UIManager) -> None:
    """Only the save button asks for the layers to be written."""
    dialog_tools.press(dialog.window, "Cancel")
    assert not getattr(dialog, "saved", False)


def test_save_and_close(dialog: ui.UIManager) -> None:
    """The save button asks for the layers to be written."""
    dialog_tools.press(dialog.window, "Save & Close")
    assert dialog.saved


def test_comment_is_shown_and_saved_with_the_material(dialog: ui.UIManager) -> None:
    """It follows the chosen material, and is empty for a new one."""
    assert dialog._comment.get_text() == ""
    dialog._comment.set_text("Two passes at most")
    dialog._save_material()
    assert materials.load_library().comment(_MACHINE, "Plywood") == "Two passes at most"
    dialog._material_combo.get_child().set_text("New")
    assert dialog._comment.get_text() == ""
    dialog._material_combo.set_active(0)
    assert dialog._comment.get_text() == "Two passes at most"
