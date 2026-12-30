"""Tests for the layer dialog. They need GTK: run them with Inkscape's Python."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dataclasses import replace
from pathlib import Path
from typing import List

import pytest

pytest.importorskip("gi")

import inkex

import config_core.ui as ui
import config_layers
import dialog_tools
from constants import VERSION
from config_core.copy_dialog import CopyDialog
import persistence.materials as materials
import persistence.preferences as preferences
from models.document import DocumentSettings
from models.job import Job, JobType
from models.layer import Layer
from models.library import Library, MachineId
from models.machine import MachineSettings, Origin
from translation_tools import use_french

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
        [layer],
        {},
        MachineSettings(manufacturer="Maker", model="A"),
        DocumentSettings(Origin.PAGE_CENTER, False),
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


def test_document_settings_follow_the_window(dialog: ui.UIManager) -> None:
    """They start from the drawing, then follow the choices."""
    assert dialog._origin.get_active_id() == "page_center"
    assert not dialog._cut_last.get_active()
    dialog._origin.set_active_id("drawing_corner")
    dialog._cut_last.set_active(True)
    assert dialog.document == DocumentSettings(Origin.DRAWING_CORNER, True)


def test_every_origin_is_offered(dialog: ui.UIManager) -> None:
    """No start point is missing from the list."""
    assert set(ui.ORIGIN_LABELS) == set(Origin)


def test_set_as_default_changes_two_keys(
    dialog: ui.UIManager, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The button writes at once, without closing the window."""
    monkeypatch.setattr(preferences, "_INI_PATH", str(tmp_path / "inkburn.ini"))
    before = MachineSettings(max_power=900, start_gcode="G4 P1")
    preferences.save_machine_settings(before)
    dialog._cut_last.set_active(True)
    dialog_tools.press(dialog.window, "Set as default")
    assert preferences.load_machine_settings() == replace(
        before, origin=Origin.PAGE_CENTER, cut_last=True
    )
    assert not dialog.saved


@pytest.mark.parametrize(
    ("button", "saved"), [("Save & Close", True), ("Cancel", False)]
)
def test_document_is_written_only_when_saved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, button: str, saved: bool
) -> None:
    """Cancel leaves the SVG as it was."""
    monkeypatch.setattr(preferences, "_INI_PATH", str(tmp_path / "inkburn.ini"))
    monkeypatch.setattr(materials, "_LIBRARY_PATH", tmp_path / "materials.json")
    managers: List[ui.UIManager] = []

    def build(*args: object) -> ui.UIManager:
        """Keep the window to press its buttons."""
        managers.append(ui.UIManager(*args))
        return managers[-1]

    def use_window() -> None:
        """Do what the user would do while GTK runs."""
        managers[-1]._cut_last.set_active(True)
        dialog_tools.press(managers[-1].window, button)

    monkeypatch.setattr(config_layers, "UIManager", build)
    monkeypatch.setattr(config_layers.Gtk, "main", use_window)
    monkeypatch.setattr(config_layers.Gtk, "main_quit", lambda *_: None)
    effect = config_layers.LayerConfigDialog()
    effect.document = inkex.load_svg(
        b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.'
        b'inkscape.org/namespaces/inkscape"><g id="a" '
        b'inkscape:groupmode="layer"/></svg>'
    )
    effect.effect()
    root = effect.document.getroot()
    expected = ("page_corner", "true") if saved else (None, None)
    assert (
        root.get("data-inkburn-origin"), root.get("data-inkburn-cut-last")
    ) == expected
    assert root.get("data-inkburn-version") == (VERSION if saved else None)


@pytest.mark.parametrize("spacing", [0.125, 0.0625])
def test_small_spacing_is_shown_and_kept(
    dialog: ui.UIManager, spacing: float
) -> None:
    """GTK reads the text again when the field is left: it must be complete."""
    index = list(JobType).index(JobType.FILL)
    job = dialog.layers[0].jobs[index]
    job.params["spacing"] = spacing
    dialog._job_tv.get_selection().select_path(index)
    field = dialog._param_widgets["spacing"]
    assert field.get_text().replace(",", ".") == str(spacing)
    field.set_text(field.get_text())
    field.update()
    assert job.params["spacing"] == pytest.approx(spacing)


def test_a_third_decimal_can_be_typed(dialog: ui.UIManager) -> None:
    """Even when the current value has fewer."""
    index = list(JobType).index(JobType.FILL)
    dialog._job_tv.get_selection().select_path(index)
    field = dialog._param_widgets["spacing"]
    field.set_text(field.get_text()[:2] + "125")
    field.update()
    assert dialog.layers[0].jobs[index].params["spacing"] == pytest.approx(0.125)


@pytest.fixture
def two_more(dialog: ui.UIManager) -> ui.UIManager:
    """Add two layers, one with its own material and job."""
    cork = Layer("b", "Layer B", material="Cork")
    cork.add_job(JobType.FILL)
    dialog.layers += [cork, Layer("c", "Layer C", visible=False)]
    dialog._populate_layer_list()
    dialog._layer_tv.get_selection().select_path(0)
    dialog._job_tv.get_selection().select_path(1)
    return dialog


def _answer(
    monkeypatch: pytest.MonkeyPatch,
    rows: List[int],
    whole_layer: bool = False,
    confirm: bool = True,
) -> None:
    """Fill the copy window as soon as it opens."""

    def ask(copy: CopyDialog) -> bool:
        """Check the layers and press a button."""
        assert not copy._copy.get_sensitive()
        for row in rows:
            copy._toggle(row)
        assert copy._copy.get_sensitive() is bool(rows)
        copy._all.set_active(whole_layer)
        return confirm

    monkeypatch.setattr(CopyDialog, "ask", ask)


def test_duplicate_is_placed_below_and_selected(dialog: ui.UIManager) -> None:
    """The copy is independent from its source."""
    jobs = dialog.layers[0].jobs
    before = list(jobs)
    dialog._job_tv.get_selection().select_path(1)
    dialog_tools.press(dialog.window, "Duplicate")
    assert [*jobs[:2], *jobs[3:]] == before
    source, copy = jobs[1:3]
    assert replace(copy, id=source.id) == source
    assert copy.id != source.id
    assert dialog._current_job() is copy
    dialog._param_widgets["speed"].set_value(1234)
    copy.params["merge_lines"] = True
    assert source.speed != 1234
    assert source.params["merge_lines"] is False


def test_copy_one_job_to_layers(
    two_more: ui.UIManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copies go after the existing jobs, and the material does not change."""
    _answer(monkeypatch, [0, 1])
    source, cork, empty = two_more.layers
    first = cork.jobs[0]
    dialog_tools.press(two_more.window, "Copy to layers…")
    assert cork.jobs[0] is first
    assert [job.type for job in cork.jobs] == [JobType.FILL, source.jobs[1].type]
    assert [job.type for job in empty.jobs] == [source.jobs[1].type]
    copies = [source.jobs[1], cork.jobs[1], empty.jobs[0]]
    assert len({job.id for job in copies}) == 3
    assert len({id(job.params) for job in copies}) == 3
    assert (cork.material, empty.material) == ("Cork", "")
    assert len(source.jobs) == len(JobType)
    assert "2 jobs" in two_more._layer_store[1][2]


def test_copy_every_job_to_a_checked_layer(
    two_more: ui.UIManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The order is kept, and the other layers are not touched."""
    _answer(monkeypatch, [1], whole_layer=True)
    two_more._copy_to_layers()
    source, cork, empty = two_more.layers
    assert [job.type for job in empty.jobs] == [job.type for job in source.jobs]
    assert len(cork.jobs) == 1


def test_cancelled_copy_changes_nothing(
    two_more: ui.UIManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even when layers were checked."""
    _answer(monkeypatch, [0, 1], confirm=False)
    two_more._copy_to_layers()
    assert [len(layer.jobs) for layer in two_more.layers] == [len(JobType), 1, 0]


def test_copy_needs_a_job_and_another_layer(
    dialog: ui.UIManager, two_more: ui.UIManager
) -> None:
    """The button is grey when it would do nothing."""
    assert two_more._copy_button.get_sensitive()
    two_more._layer_tv.get_selection().select_path(2)
    assert not two_more._copy_button.get_sensitive()
    del two_more.layers[1:]
    two_more._layer_tv.get_selection().select_path(0)
    assert not two_more._copy_button.get_sensitive()


def _open_powers(power_max: float, maximum: int, power_min: float = 0.0) -> ui.UIManager:
    """Open the dialog on a fill job of a machine with this maximum."""
    layer = Layer("a", "Layer A")
    job = layer.add_job(JobType.FILL)
    job.power_max, job.power_min = power_max, power_min
    manager = ui.UIManager(
        [layer],
        {},
        MachineSettings(max_power=maximum),
        DocumentSettings(Origin.PAGE_CORNER, False),
    )
    manager._layer_tv.get_selection().select_path(0)
    return manager


def _s_value(manager: ui.UIManager, name: str) -> str:
    """Read the S value shown beside a power."""
    return manager._param_widgets[name].get_parent().get_children()[-1].get_text()


@pytest.mark.parametrize("maximum", [1000, 255, 65535])
@pytest.mark.parametrize("power", [90.0, 333.0, 1.0, 90.4])
def test_leaving_the_fields_changes_nothing(maximum: int, power: float) -> None:
    """GTK reads the text again, which is rounded."""
    manager = _open_powers(power, maximum, power_min=power / 3)
    job = manager.layers[0].jobs[0]
    before = job.to_json()
    for widget in manager._param_widgets.values():
        if isinstance(widget, ui.Gtk.SpinButton):
            widget.set_text(widget.get_text())
            widget.update()
    assert job.to_json() == before


def test_power_is_typed_in_percent() -> None:
    """The job gets a whole S value, shown beside the field."""
    manager = _open_powers(90, 255)
    job = manager.layers[0].jobs[0]
    field = manager._param_widgets["power_max"]
    assert field.get_text().replace(",", ".") == "35.3"
    assert _s_value(manager, "power_max") == "= S90"
    field.set_text("50")
    field.update()
    assert job.power_max == 128
    assert _s_value(manager, "power_max") == "= S128"
    manager._param_widgets["power_min"].set_value(10)
    assert job.power_min == 26
    assert job.power_max == 128


def test_power_above_the_limit_is_shown() -> None:
    """It is not reduced silently, but no other one can be typed."""
    manager = _open_powers(1200, 1000)
    job = manager.layers[0].jobs[0]
    assert manager._param_widgets["power_max"].get_value() == 120
    assert job.power_max == 1200
    assert "above the machine limit" in manager._warning.get_text()
    manager._param_widgets["power_max"].set_value(80)
    assert job.power_max == 800
    assert manager._warning.get_text() == ""
    manager._param_widgets["power_min"].set_value(150)
    assert job.power_min == 1000


def test_window_in_french(
    dialog: ui.UIManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window is translated, and gives the same jobs as in English."""

    def edit(manager: ui.UIManager) -> List[str]:
        """Change every kind of field, then list the jobs to save."""
        manager._layer_tv.get_selection().select_path(0)
        manager._job_tv.get_selection().select_path(3)
        manager._param_widgets["power_max"].set_value(50)
        manager._param_widgets["dither"].set_active(1)
        manager._param_widgets["direction"].set_active_id("vertical")
        return [job.to_json() for job in manager.layers[0].jobs]

    jobs = [job.copy() for job in dialog.layers[0].jobs]
    copies = [replace(job, params=dict(job.params)) for job in jobs]
    dialog.layers[0].jobs = jobs
    english = edit(dialog)
    use_french(monkeypatch)
    french = ui.UIManager(
        [Layer("a", "Layer A", jobs=copies, material="Plywood")],
        {},
        dialog._settings,
        dialog.document,
    )
    assert edit(french) == english
    assert french.window.get_title().endswith("Configuration des calques et des jobs")
    assert french._detail_frame.get_label() == "Paramètres du job\u00a0: Image"
    assert french._param_widgets["dither"].get_active_text().startswith("Tramage")
    dialog_tools.press(french.window, "+ Remplissage")
    assert french.layers[0].jobs[-1].type is JobType.FILL
    area = ui.Gdk.Display.get_default().get_monitor(0).get_workarea()
    for position in range(len(JobType)):
        french._job_tv.get_selection().select_path(position)
        dialog_tools.show(french.window)
        if area.height > 900 and area.width > 1500:
            assert dialog_tools.hidden_height(french.window) == 0


def test_two_choices_are_radio_buttons(dialog: ui.UIManager) -> None:
    """Both stay in view, start from the job and change it once."""
    dialog.layers[0].jobs[2].params["sweep"] = "layer"
    dialog._job_tv.get_selection().select_path(2)
    sweep = dialog._param_widgets["sweep"]
    assert isinstance(sweep, ui.ChoiceButtons)
    assert sweep.get_active_id() == "layer"
    changes: List[str] = []
    sweep.connect("changed", lambda widget: changes.append(widget.get_active_id()))
    sweep.get_children()[0].clicked()
    assert changes == ["shape"]
    assert dialog.layers[0].jobs[2].params["sweep"] == "shape"
    modes = next(
        w
        for w in dialog_tools.walk(dialog._detail_grid)
        if isinstance(w, ui.ChoiceButtons) and w is not sweep
    )
    modes.set_active_id("M3")
    assert dialog.layers[0].jobs[2].laser_mode.value == "M3"


def test_rejected_jobs_are_listed_above_the_layers() -> None:
    """The bar is only there when a saved job was left out."""

    def texts(widget: ui.Gtk.Widget) -> List[str]:
        """Texts of all the labels of a widget."""
        if isinstance(widget, ui.Gtk.Label):
            return [widget.get_text()]
        children = widget.get_children() if isinstance(widget, ui.Gtk.Container) else []
        return [text for child in children for text in texts(child)]

    for jobs, values in ([], ()), (["wrong job"], ()), ([], ("wrong origin",)):
        manager = ui.UIManager(
            [Layer("a", "A", rejected=jobs)],
            {},
            MachineSettings(),
            DocumentSettings(Origin.PAGE_CENTER, False, values),
        )
        shown = "\n".join(texts(manager.window))
        assert ("wrong job" in shown) is bool(jobs)
        assert ("wrong origin" in shown) is bool(values)
        assert ("Removed when you save" in shown) is bool(jobs or values)
        manager.window.destroy()
