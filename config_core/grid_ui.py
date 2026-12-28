"""GTK window that prepares a power / speed test grid."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from config_core.material_test_ui import (
    AxisFields,
    MaterialTestWindow,
    form,
    number,
    spin,
)
from models.grid import (
    GRID_JOB_TYPES,
    Axis,
    GridPlan,
    default_axis,
    grid_settings,
)
from models.job import JobType
from models.library import Library
from models.machine import MachineSettings
from translation import _


class GridWindow(MaterialTestWindow[GridPlan]):
    """Window that chooses a material and the values to test."""

    def __init__(self, settings: MachineSettings, library: Library) -> None:
        """Build the window.

        Args:
            settings: Machine in use.
            library: Material library.
        """
        super().__init__(_("Power / Speed Test Grid"), settings, library)
        self._create_fields()
        self._assemble(
            (self._build_choices(), self._build_axes(), self._build_settings())
        )
        self._job_type.connect("changed", lambda _: self._load_material())
        for axis, other in (
            (self._columns, self._rows), (self._rows, self._columns)
        ):
            axis.choice.connect(
                "changed", lambda _, a=axis, o=other: self._on_axis_changed(a, o)
            )

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _create_fields(self) -> None:
        """Create the widgets that hold the values."""
        machine = self._settings
        self._job_type = Gtk.ComboBoxText()
        for job_type, label in GRID_JOB_TYPES:
            self._job_type.append(job_type.value, _(label))
        self._job_type.set_active(0)

        self._columns = AxisFields(default_axis("power_max", machine), machine)
        self._rows = AxisFields(default_axis("speed", machine), machine)
        self._add_settings(
            power_max=0.5 * machine.max_power,
            speed=0.5 * machine.max_speed,
            passes=1,
            spacing=0.1,
        )
        self._cell = spin(1, 100, 1, 1, 8)
        self._gap = spin(0, 100, 1, 1, 3)

    def _build_choices(self) -> Gtk.Grid:
        """Build the choice of the material and of the test."""
        return form(
            self._material_row(),
            (_("Test"), self._job_type),
        )

    def _build_axes(self) -> Gtk.Grid:
        """Build the table of the values to test."""
        grid = Gtk.Grid(row_spacing=6, column_spacing=12)
        for column, title in enumerate((_("Lowest"), _("Highest"), _("Number")), start=2):
            grid.attach(Gtk.Label(label=title), column, 0, 1, 1)
        for row, (title, axis) in enumerate(
            ((_("Columns"), self._columns), (_("Rows"), self._rows)), start=1
        ):
            axis.offer(grid_settings(self._chosen_type()))
            grid.attach(Gtk.Label(label=title, xalign=0), 0, row, 1, 1)
            for column, widget in enumerate(
                (axis.choice, axis.lowest, axis.highest, axis.steps), start=1
            ):
                widget.set_hexpand(True)
                grid.attach(widget, column, row, 1, 1)
        return grid

    def _build_settings(self) -> Gtk.Box:
        """Build the settings shared by the squares, beside the drawing options."""
        box = Gtk.Box(spacing=36, homogeneous=True)
        shared = form(*self._setting_rows())
        drawing = form(
            (_("Square size (mm)"), self._cell),
            (_("Gap between squares (mm)"), self._gap),
            *self._label_rows(),
        )
        box.pack_start(shared, True, True, 0)
        box.pack_start(drawing, True, True, 0)
        return box

    # ------------------------------------------------------------------
    # Material
    # ------------------------------------------------------------------

    def _chosen_type(self) -> JobType:
        """Job type to test."""
        return JobType(self._job_type.get_active_id())

    def _default_axis(self, name: str) -> Axis:
        """Values to try for a setting, around the known one if any."""
        known = self._known(self._chosen_type())
        return default_axis(name, self._settings, known.get(name))

    def _on_axis_changed(self, axis: AxisFields, other: AxisFields) -> None:
        """Show the values of the setting chosen for an axis.

        A setting already used by the other axis is exchanged with it.
        """
        name, previous = axis.choice.get_active_id(), axis.name
        if name is None or name == previous:
            return
        axis.show(self._default_axis(name))
        if other.name == name:
            other.show(self._default_axis(previous))
        self._refresh()

    def _offer_settings(self) -> None:
        """Offer the settings of the test, and replace those it does not have."""
        settings = grid_settings(self._chosen_type())
        names = [setting.name for setting in settings]
        for axis, other in (
            (self._columns, self._rows), (self._rows, self._columns)
        ):
            if axis.name not in names:
                free = next(name for name in names if name != other.name)
                axis.show(self._default_axis(free))
            axis.offer(settings)

    def _load_material(self) -> None:
        """Show the values known for the material and the test.

        Unknown ones do not change, so a new name can be typed freely.
        """
        self._offer_settings()
        known = self._known(self._chosen_type())
        for axis in (self._columns, self._rows):
            if axis.name in known:
                axis.show(self._default_axis(axis.name))
        super()._load_material()

    def _refresh(self) -> None:
        """Grey out the settings that the squares do not share."""
        used = {setting.name for setting in grid_settings(self._chosen_type())}
        for name, field in self._fixed.items():
            field.set_sensitive(name in used - {self._columns.name, self._rows.name})
        super()._refresh()

    def _make_plan(self) -> GridPlan:
        """Read the grid shown in the window."""
        return GridPlan(
            material=self._material_name(),
            job=self._test_job(),
            columns=self._columns.read(),
            rows=self._rows.read(),
            cell=number(self._cell),
            gap=number(self._gap),
            label_job=self._label_job(),
        )
