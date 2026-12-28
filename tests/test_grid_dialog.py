"""Tests for the test grid window. They need GTK: run them with Inkscape's Python."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

pytest.importorskip("gi")

from config_core.grid_ui import GridWindow
from dialog_tools import press, show
from models.grid import Axis, GridPlan
from models.job import JobType, LaserMode
from models.library import EntryKey, Library, MachineId, material_values
from models.machine import MachineSettings

_MACHINE = MachineId("Maker", "A")
_SETTINGS = MachineSettings(manufacturer="Maker", model="A")


def _open() -> GridWindow:
    """Open the window with one known material."""
    library = Library()
    library.put(
        EntryKey(_MACHINE, "Acrylic", JobType.CUT),
        {
            "speed": 150.0, "power_max": 1000.0, "passes": 4, "kerf_width": 0.2,
            "laser_mode": "M3", "air_assist": False,
        },
    )
    library.put(
        EntryKey(_MACHINE, "Acrylic", JobType.CONTOUR),
        {"speed": 1200.0, "power_max": 150.0, "air_assist": False},
    )
    return GridWindow(_SETTINGS, library)


def _confirm(window: GridWindow) -> GridPlan:
    """Press the button and return the grid."""
    show(window.window)
    press(window.window, "Add to the drawing")
    assert window.plan is not None
    return window.plan


def test_default_grid_has_no_material() -> None:
    """Without a material the grid is wide and engraved."""
    plan = _confirm(_open())
    assert plan.material == ""
    assert plan.job.type is JobType.FILL
    assert plan.columns == Axis("power_max", 200, 1000, 5)
    assert plan.rows == Axis("speed", 1000, 5000, 5)
    assert (plan.label_job.power_max, plan.label_job.speed) == (300, 1000)


def test_material_fills_every_field() -> None:
    """Ranges, mode, passes, air and labels come from the library."""
    window = _open()
    window._job_type.set_active_id("cut")
    window._material.set_active(0)
    plan = _confirm(window)
    assert plan.material == "Acrylic"
    assert plan.columns == Axis("power_max", 600, 1000, 5)
    assert plan.rows == Axis("speed", 90, 210, 5)
    assert (plan.job.laser_mode, plan.job.passes) == (LaserMode.M3, 4)
    assert plan.job.air_assist is False
    label = plan.label_job
    assert (label.power_max, label.speed, label.air_assist) == (150, 1200, False)


def test_a_square_keeps_the_hidden_values_of_the_material() -> None:
    """Saving a square must not reset what the window does not show."""
    window = _open()
    window._job_type.set_active_id("cut")
    window._material.set_active(0)
    plan = _confirm(window)
    assert material_values(plan.job_at(800, 120))["kerf_width"] == 0.2


def test_changing_the_test_loads_its_settings() -> None:
    """The order of the two choices does not matter."""
    window = _open()
    window._material.set_active(0)
    window._job_type.set_active_id("cut")
    assert _confirm(window).rows == Axis("speed", 90, 210, 5)


def test_material_without_settings_keeps_the_values() -> None:
    """The user is told, and a new name is accepted."""
    window = _open()
    window._material.set_active(0)
    assert "no 'Fill' settings" in window._message.get_text()
    window._material.get_child().set_text("New wood")
    assert "New wood" in window._message.get_text()
    plan = _confirm(window)
    assert plan.material == "New wood"
    assert plan.rows == Axis("speed", 1000, 5000, 5)


def test_typing_a_known_name_loads_it() -> None:
    """Typing the whole name is the same as picking it."""
    window = _open()
    window._job_type.set_active_id("cut")
    window._material.get_child().set_text("Acrylic")
    assert _confirm(window).rows == Axis("speed", 90, 210, 5)


def test_values_stay_within_the_machine() -> None:
    """A value above the limit cannot be entered."""
    window = _open()
    window._columns.highest.set_value(5000)
    window._rows.highest.set_value(50000)
    plan = _confirm(window)
    assert (plan.columns.highest, plan.rows.highest) == (1000, 6000)


def test_reversed_range_is_refused() -> None:
    """The window stays open."""
    window = _open()
    window._columns.highest.set_value(100)
    show(window.window)
    press(window.window, "Add to the drawing")
    assert window.plan is None
    assert "above" in window._message.get_text()
    press(window.window, "Cancel")
    assert window.plan is None


def test_other_axes_use_the_known_values() -> None:
    """The settings that left the axes are shared by the squares."""
    window = _open()
    window._job_type.set_active_id("cut")
    window._material.set_active(0)
    window._columns.choice.set_active_id("passes")
    assert window._fixed["power_max"].get_sensitive()
    assert not window._fixed["passes"].get_sensitive()
    plan = _confirm(window)
    assert plan.columns == Axis("passes", 2, 6, 5)
    assert plan.job.power_max == 1000


def test_choosing_the_other_axis_exchanges_them() -> None:
    """Both axes never vary the same setting."""
    window = _open()
    window._columns.choice.set_active_id("speed")
    plan = _confirm(window)
    assert (plan.columns.name, plan.rows.name) == ("speed", "power_max")
    assert plan.columns.highest == 5000


def test_spacing_leaves_the_axis_of_a_cut() -> None:
    """A setting that the new test does not have is replaced."""
    window = _open()
    window._rows.choice.set_active_id("spacing")
    assert window._rows.read() == Axis("spacing", 0.05, 0.25, 5)
    window._job_type.set_active_id("cut")
    plan = _confirm(window)
    assert (plan.columns.name, plan.rows.name) == ("power_max", "speed")
    assert plan.rows == Axis("speed", 1000, 5000, 5)


def test_labels_can_be_left_out() -> None:
    """Their settings are then greyed out."""
    window = _open()
    window._labels.set_active(False)
    assert not window._label_power.get_sensitive()
    assert _confirm(window).label_job is None
