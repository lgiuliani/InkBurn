"""Parts shared by the windows of the material tests."""

from typing import Dict, Generic, List, Optional, Sequence, TypeVar

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from models.grid import GRID_SETTINGS, Axis, GridSetting
from models.job import Job, JobType, LaserMode, job_type_label
from models.library import EntryKey, Library, MachineId, Values, with_material_values
from models.machine import MachineSettings
from translation import _

PlanT = TypeVar("PlanT")

_LABEL_POWER = 0.3
"""Power of the labels, as a part of the maximum, on an unknown material."""

_LABEL_SPEED = 1000.0


def spin(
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


def setting_spin(
    setting: GridSetting, machine: MachineSettings, value: float
) -> Gtk.SpinButton:
    """Create a field for a job setting, within the limits of the machine."""
    return spin(
        setting.minimum, setting.highest(machine), setting.step, setting.digits, value
    )


def number(spin: Gtk.SpinButton) -> float:
    """Read a field, including a text that was just typed."""
    spin.update()
    return round(spin.get_value(), spin.get_digits())


class AxisFields:
    """Setting of one axis, its lowest and highest values, and their number.

    Attributes:
        name: Setting shown.
        choice: List of the settings.
        lowest: Lowest value.
        highest: Highest value.
        steps: Number of values.
    """

    def __init__(self, axis: Axis, machine: MachineSettings) -> None:
        """Create the fields.

        Args:
            axis: First values.
            machine: Machine in use.
        """
        self._machine = machine
        self.name = axis.name
        self.choice = Gtk.ComboBoxText()
        setting = GRID_SETTINGS[axis.name]
        self.lowest = setting_spin(setting, machine, axis.lowest)
        self.highest = setting_spin(setting, machine, axis.highest)
        self.steps = spin(1, 20, 1, 0, axis.steps)

    def offer(self, settings: List[GridSetting]) -> None:
        """Replace the settings that can be chosen, keeping the current one."""
        self.choice.remove_all()
        for setting in settings:
            self.choice.append(setting.name, _(setting.label))
        self.choice.set_active_id(self.name)

    def show(self, axis: Axis) -> None:
        """Show other values, of the same setting or not."""
        setting = GRID_SETTINGS[axis.name]
        self.name = axis.name
        self.choice.set_active_id(axis.name)
        for spin in (self.lowest, self.highest):
            spin.set_digits(setting.digits)
            spin.set_increments(setting.step, 10 * setting.step)
            spin.set_range(setting.minimum, setting.highest(self._machine))
        self.lowest.set_value(axis.lowest)
        self.highest.set_value(axis.highest)
        self.steps.set_value(axis.steps)

    def read(self) -> Axis:
        """Read the fields.

        Raises:
            ValueError: If the range is reversed.
        """
        lowest, highest = number(self.lowest), number(self.highest)
        if lowest > highest:
            raise ValueError(_("The lowest value is above the highest one."))
        return Axis(self.name, lowest, highest, int(number(self.steps)))


def mode_combo() -> Gtk.ComboBoxText:
    """Create the choice of the laser mode."""
    combo = Gtk.ComboBoxText()
    for mode, label in (
        (LaserMode.M4, _("M4 (Dynamic Power)")),
        (LaserMode.M3, _("M3 (Constant Power)")),
    ):
        combo.append(mode.value, label)
    combo.set_active(0)
    return combo


def form(*rows: tuple[str, Gtk.Widget]) -> Gtk.Grid:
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


class MaterialTestWindow(Generic[PlanT]):
    """Window that prepares a test pattern, starting from a material.

    Subclasses create their fields, call :meth:`_assemble`, and tell which job
    type they test and which plan they give.

    Attributes:
        window: GTK window.
        plan: Pattern to draw, None until the user confirms.
    """

    def __init__(self, title: str, settings: MachineSettings, library: Library) -> None:
        """Create the fields that every test has.

        Args:
            title: Translated name of the test.
            settings: Machine in use.
            library: Material library.
        """
        self._settings = settings
        self._library = library
        self._machine = MachineId(settings.manufacturer, settings.model)
        self.plan: Optional[PlanT] = None
        self.window = Gtk.Window(title=_("Ink/Burn : {title}").format(title=title))
        self._material = Gtk.ComboBoxText.new_with_entry()
        self._material.get_child().set_placeholder_text(
            _("Choose a material, or type a new name")
        )
        for name in library.materials(self._machine):
            self._material.append_text(name)
        self._fixed: Dict[str, Gtk.SpinButton] = {}
        self._mode = mode_combo()
        self._air = Gtk.CheckButton(label=_("Air assist"), active=True)
        self._labels = Gtk.CheckButton(label=_("Title and labels"), active=True)
        self._label_power = setting_spin(
            GRID_SETTINGS["power_max"], settings, _LABEL_POWER * settings.max_power
        )
        self._label_speed = setting_spin(
            GRID_SETTINGS["speed"], settings, _LABEL_SPEED
        )
        self._message = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _assemble(self, parts: Sequence[Gtk.Widget]) -> None:
        """Fill the window, with the message and the buttons at the bottom.

        Args:
            parts: Groups of fields, from top to bottom.
        """
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12)
        for part in (*parts, self._message):
            box.pack_start(part, False, False, 0)
        box.pack_end(self._build_buttons(), False, False, 0)
        self.window.add(box)
        self._material.connect("changed", lambda _: self._load_material())
        self._labels.connect("toggled", lambda _: self._refresh())
        self._refresh()

    def _add_settings(self, **values: float) -> None:
        """Create the fields of the job settings that the pattern shares.

        Args:
            **values: Value of each setting on an unknown material.
        """
        for name, value in values.items():
            self._fixed[name] = setting_spin(
                GRID_SETTINGS[name], self._settings, value
            )

    def _setting_rows(self) -> List[tuple[str, Gtk.Widget]]:
        """Labels and fields of the job settings."""
        return [
            *(
                (_(GRID_SETTINGS[name].label), field)
                for name, field in self._fixed.items()
            ),
            (_("Laser mode"), self._mode),
            ("", self._air),
        ]

    def _material_row(self) -> tuple[str, Gtk.Widget]:
        """Label and field of the material."""
        title = _("Material ({machine})").format(machine=self._machine.label)
        return title, self._material

    def _label_rows(self) -> List[tuple[str, Gtk.Widget]]:
        """Labels and fields of the text marked beside the pattern."""
        return [
            ("", self._labels),
            (_("Label power (S)"), self._label_power),
            (_("Label speed (mm/min)"), self._label_speed),
        ]

    def _build_buttons(self) -> Gtk.Box:
        """Build the buttons at the bottom."""
        bar = Gtk.Box(spacing=8)
        cancel = Gtk.Button(label=_("Cancel"))
        add = Gtk.Button(label=_("Add to the drawing"))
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
        raise NotImplementedError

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
        for name, field in self._fixed.items():
            if name in known:
                field.set_value(known[name])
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

    def _notes(self) -> List[str]:
        """List what the user must know before adding the pattern."""
        job_type, material = self._chosen_type(), self._material_name()
        if not material or self._known(job_type):
            return []
        return [
            _(
                "'{material}' has no '{type}' settings for {machine}: check the "
                "values above."
            ).format(
                material=material,
                type=job_type_label(job_type),
                machine=self._machine.label,
            )
        ]

    def _refresh(self) -> None:
        """Update the unused fields and the message."""
        for field in (self._label_power, self._label_speed):
            field.set_sensitive(self._labels.get_active())
        self._message.set_text("\n".join(self._notes()))

    # ------------------------------------------------------------------
    # Result
    # ------------------------------------------------------------------

    def _make_plan(self) -> PlanT:
        """Read the fields.

        Raises:
            ValueError: If they do not make a pattern, with the reason.
        """
        raise NotImplementedError

    def _confirm(self) -> None:
        """Keep the pattern and close, unless a value is refused."""
        try:
            self.plan = self._make_plan()
        except ValueError as exc:
            self._message.set_text(str(exc))
            return
        self.window.destroy()

    def _test_job(self) -> Job:
        """Build the job of the pattern from the fields."""
        return self._material_job(
            self._chosen_type(),
            {
                **{name: number(field) for name, field in self._fixed.items()},
                "laser_mode": self._mode.get_active_id(),
                "air_assist": self._air.get_active(),
            },
        )

    def _material_job(self, job_type: JobType, values: Values) -> Job:
        """Build a job from the material, then from the window.

        Values of the material that are not in the window are kept, so that
        the job can be saved in the library without losing them.

        Args:
            job_type: Type of the job.
            values: Values shown in the window.

        Returns:
            New job.
        """
        job = with_material_values(Job.create_default(job_type), self._known(job_type))
        return with_material_values(job, values)

    def _label_job(self) -> Optional[Job]:
        """Build the job that marks the title and the labels, if any."""
        if not self._labels.get_active():
            return None
        return self._material_job(
            JobType.CONTOUR,
            {
                "power_max": number(self._label_power),
                "speed": number(self._label_speed),
            },
        )
