"""GTK window that prepares a power / speed test grid."""

from typing import Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from models.grid import (
    GRID_JOB_TYPES,
    GRID_SETTINGS,
    Axis,
    GridPlan,
    GridSetting,
    default_axis,
)
from models.job import Job, JobType, LaserMode
from models.library import EntryKey, Library, MachineId, Values, with_material_values
from models.machine import MachineSettings

_LABEL_POWER = 0.3
"""Power of the labels, as a part of the maximum, on an unknown material."""

_LABEL_SPEED = 1000.0


def _spin(
    minimum: float, maximum: float, step: float, digits: int, value: float
) -> Gtk.SpinButton:
    """Create a number field.

    Args:
        minimum: Lowest value.
        maximum: Highest value.
        step: Increment.
        digits: Number of decimals.
        value: First value.

    Returns:
        New spin button.
    """
    spin = Gtk.SpinButton.new_with_range(minimum, maximum, step)
    spin.set_digits(digits)
    spin.set_width_chars(8)
    spin.set_value(value)
    return spin


def _setting_spin(
    setting: GridSetting, machine: MachineSettings, value: float
) -> Gtk.SpinButton:
    """Create a field for a job setting, within the limits of the machine."""
    return _spin(
        setting.minimum, setting.highest(machine), setting.step, setting.digits, value
    )


def _number(spin: Gtk.SpinButton) -> float:
    """Read a field, including a text that was just typed."""
    spin.update()
    return round(spin.get_value(), spin.get_digits())


class _AxisFields:
    """Lowest value, highest value and number of values of one axis."""

    def __init__(self, axis: Axis, machine: MachineSettings) -> None:
        """Create the fields.

        Args:
            axis: First values.
            machine: Machine in use.
        """
        self._name = axis.name
        setting = GRID_SETTINGS[axis.name]
        self.lowest = _setting_spin(setting, machine, axis.lowest)
        self.highest = _setting_spin(setting, machine, axis.highest)
        self.steps = _spin(1, 20, 1, 0, axis.steps)

    def show(self, axis: Axis) -> None:
        """Show other values of the same setting."""
        self.lowest.set_value(axis.lowest)
        self.highest.set_value(axis.highest)
        self.steps.set_value(axis.steps)

    def read(self) -> Axis:
        """Read the fields."""
        return Axis(
            self._name,
            _number(self.lowest),
            _number(self.highest),
            int(_number(self.steps)),
        )


class GridWindow:
    """Window that chooses a material and the values to test.

    Attributes:
        window: GTK window.
        plan: Grid to draw, None until the user confirms.
    """

    def __init__(self, settings: MachineSettings, library: Library) -> None:
        """Build the window.

        Args:
            settings: Machine in use.
            library: Material library.
        """
        self._settings = settings
        self._library = library
        self._machine = MachineId(settings.manufacturer, settings.model)
        self.plan: Optional[GridPlan] = None
        self.window = Gtk.Window(title="Ink/Burn : Power / Speed Test Grid")

        self._create_fields()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12)
        for part in (
            self._build_choices(),
            self._build_axes(),
            self._build_settings(),
        ):
            box.pack_start(part, False, False, 0)
        self._message = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)
        box.pack_start(self._message, False, False, 0)
        box.pack_end(self._build_buttons(), False, False, 0)
        self.window.add(box)
        for combo in (self._material, self._job_type):
            combo.connect("changed", lambda _: self._load_material())
        self._refresh()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _create_fields(self) -> None:
        """Create the widgets that hold the values."""
        machine = self._settings
        self._material = Gtk.ComboBoxText.new_with_entry()
        self._material.get_child().set_placeholder_text(
            "Choose a material, or type a new name"
        )
        for name in self._library.materials(self._machine):
            self._material.append_text(name)
        self._job_type = Gtk.ComboBoxText()
        for job_type, label in GRID_JOB_TYPES:
            self._job_type.append(job_type.value, label)
        self._job_type.set_active(0)

        self._columns = _AxisFields(default_axis("power_max", machine), machine)
        self._rows = _AxisFields(default_axis("speed", machine), machine)
        self._fixed = {
            name: _setting_spin(GRID_SETTINGS[name], machine, value)
            for name, value in (("passes", 1), ("spacing", 0.1))
        }
        self._mode = Gtk.ComboBoxText()
        for mode, label in (
            (LaserMode.M4, "M4 (Dynamic Power)"),
            (LaserMode.M3, "M3 (Constant Power)"),
        ):
            self._mode.append(mode.value, label)
        self._mode.set_active(0)
        self._air = Gtk.CheckButton(label="Air assist", active=True)
        self._cell = _spin(1, 100, 1, 1, 8)
        self._gap = _spin(0, 100, 1, 1, 3)
        self._label_power = _setting_spin(
            GRID_SETTINGS["power_max"], machine, _LABEL_POWER * machine.max_power
        )
        self._label_speed = _setting_spin(
            GRID_SETTINGS["speed"], machine, _LABEL_SPEED
        )

    def _build_choices(self) -> Gtk.Grid:
        """Build the choice of the material and of the test."""
        return _form(
            (f"Material ({self._machine.label})", self._material),
            ("Test", self._job_type),
        )

    def _build_axes(self) -> Gtk.Grid:
        """Build the table of the values to test."""
        grid = Gtk.Grid(row_spacing=6, column_spacing=12)
        for column, title in enumerate(("Lowest", "Highest", "Number"), start=1):
            grid.attach(Gtk.Label(label=title), column, 0, 1, 1)
        for row, (title, name, axis) in enumerate(
            (
                ("Columns", "power_max", self._columns),
                ("Rows", "speed", self._rows),
            ),
            start=1,
        ):
            label = Gtk.Label(
                label=f"{title}: {GRID_SETTINGS[name].label}", xalign=0
            )
            grid.attach(label, 0, row, 1, 1)
            for column, spin in enumerate(
                (axis.lowest, axis.highest, axis.steps), start=1
            ):
                spin.set_hexpand(True)
                grid.attach(spin, column, row, 1, 1)
        return grid

    def _build_settings(self) -> Gtk.Box:
        """Build the settings shared by the squares, beside the drawing options."""
        box = Gtk.Box(spacing=36, homogeneous=True)
        shared = _form(
            *((GRID_SETTINGS[name].label, spin) for name, spin in self._fixed.items()),
            ("Laser mode", self._mode),
            ("", self._air),
        )
        drawing = _form(
            ("Square size (mm)", self._cell),
            ("Gap between squares (mm)", self._gap),
            ("Label power (S)", self._label_power),
            ("Label speed (mm/min)", self._label_speed),
        )
        box.pack_start(shared, True, True, 0)
        box.pack_start(drawing, True, True, 0)
        return box

    def _build_buttons(self) -> Gtk.Box:
        """Build the buttons at the bottom."""
        bar = Gtk.Box(spacing=8)
        cancel = Gtk.Button(label="Cancel")
        add = Gtk.Button(label="Add Grid")
        cancel.connect("clicked", lambda _: self.window.destroy())
        add.connect("clicked", lambda _: self._confirm())
        bar.pack_end(cancel, False, False, 0)
        bar.pack_end(add, False, False, 0)
        return bar

    # ------------------------------------------------------------------
    # Material
    # ------------------------------------------------------------------

    def _chosen_type(self) -> JobType:
        """Job type to test."""
        return JobType(self._job_type.get_active_id())

    def _material_name(self) -> str:
        """Material picked or typed by the user."""
        return (self._material.get_active_text() or "").strip()

    def _known(self, job_type: JobType) -> Values:
        """Values saved for the material, empty when there are none."""
        key = EntryKey(self._machine, self._material_name(), job_type)
        return self._library.entries.get(key, {})

    def _load_material(self) -> None:
        """Show the values known for the material and the test.

        Unknown ones do not change, so a new name can be typed freely.
        """
        known = self._known(self._chosen_type())
        for name, axis in (("power_max", self._columns), ("speed", self._rows)):
            if name in known:
                axis.show(default_axis(name, self._settings, known[name]))
        for name, spin in self._fixed.items():
            if name in known:
                spin.set_value(known[name])
        if "laser_mode" in known:
            self._mode.set_active_id(known["laser_mode"])
        if "air_assist" in known:
            self._air.set_active(known["air_assist"])
        marking = self._known(JobType.CONTOUR)
        if "power_max" in marking:
            self._label_power.set_value(marking["power_max"])
        if "speed" in marking:
            self._label_speed.set_value(marking["speed"])
        self._refresh()

    def _refresh(self) -> None:
        """Update the unused fields and the message."""
        job_type, material = self._chosen_type(), self._material_name()
        self._fixed["spacing"].set_sensitive(job_type is JobType.FILL)
        unknown = material and not self._known(job_type)
        self._message.set_text(
            f"'{material}' has no {job_type.value} settings for "
            f"{self._machine.label}: check the values above."
            if unknown
            else ""
        )

    # ------------------------------------------------------------------
    # Result
    # ------------------------------------------------------------------

    def _confirm(self) -> None:
        """Keep the grid and close, unless a range is reversed."""
        columns, rows = self._columns.read(), self._rows.read()
        if columns.lowest > columns.highest or rows.lowest > rows.highest:
            self._message.set_text("The lowest value is above the highest one.")
            return
        self.plan = GridPlan(
            material=self._material_name(),
            job=self._square_job(),
            columns=columns,
            rows=rows,
            cell=_number(self._cell),
            gap=_number(self._gap),
            label_job=self._label_job(),
        )
        self.window.destroy()

    def _square_job(self) -> Job:
        """Build the job shared by the squares.

        Values of the material that are not in the window are kept, so that a
        square can be saved in the library without losing them.
        """
        job_type = self._chosen_type()
        job = with_material_values(
            Job.create_default(job_type), self._known(job_type)
        )
        return with_material_values(
            job,
            {
                **{name: _number(spin) for name, spin in self._fixed.items()},
                "laser_mode": self._mode.get_active_id(),
                "air_assist": self._air.get_active(),
            },
        )

    def _label_job(self) -> Job:
        """Build the job that marks the labels."""
        job = with_material_values(
            Job.create_default(JobType.CONTOUR), self._known(JobType.CONTOUR)
        )
        return with_material_values(
            job,
            {
                "power_max": _number(self._label_power),
                "speed": _number(self._label_speed),
            },
        )


def _form(*rows: tuple[str, Gtk.Widget]) -> Gtk.Grid:
    """Align fields under each other.

    Args:
        rows: Label and widget of each field.

    Returns:
        Grid with the fields.
    """
    grid = Gtk.Grid(row_spacing=6, column_spacing=12)
    for row, (text, widget) in enumerate(rows):
        widget.set_hexpand(True)
        grid.attach(Gtk.Label(label=text, xalign=0), 0, row, 1, 1)
        grid.attach(widget, 1, row, 1, 1)
    return grid
