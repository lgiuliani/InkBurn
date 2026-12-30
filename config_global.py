"""Inkscape extension entry point — Settings.

Opens a GTK 3.24 dialog for editing machine-level parameters that
are persisted in ``inkburn.ini`` and act as defaults / upper bounds
for per-job values. Those that describe the machine are also saved in the
material library, under its manufacturer and model.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple, Type

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

import inkex

from constants import VERSION
from models.library import (
    Library,
    MachineId,
    machine_values,
    with_machine_values,
)
from models.machine import (
    AirCommand,
    DebugLevel,
    MachineSettings,
    format_scan_offsets,
    parse_scan_offsets,
)
from persistence.materials import load_library, save_library
from persistence.preferences import load_machine_settings, save_machine_settings
from translation import N_, _


@dataclass(frozen=True, slots=True)
class _Number:
    """Numeric field: range, step and decimals."""

    name: str
    label: str
    minimum: float
    maximum: float
    step: float
    digits: int = 0


@dataclass(frozen=True, slots=True)
class _Check:
    """Yes or no field."""

    name: str
    label: str


@dataclass(frozen=True, slots=True)
class _Choice:
    """Field picked in a list of ``(value, label)`` pairs."""

    name: str
    label: str
    kind: Type[Enum]
    options: Tuple[Tuple[Enum, str], ...]


@dataclass(frozen=True, slots=True)
class _Text:
    """Scan offsets, or a block of G-code when *multiline* is set."""

    name: str
    label: str
    multiline: bool = False


_Field = _Number | _Check | _Choice | _Text

_MACHINE_LEFT: Tuple[_Field, ...] = (
    _Number("module_power", N_("Laser module: optical power (W, 0 = unknown)"), 0, 1000, 0.5, 1),
    _Number("max_power", N_("Max laser power (S, $30)"), 1, 65535, 100),
    _Number("max_speed", N_("Max feed rate (mm/min)"), 1, 50000, 100),
    _Number("travel_speed", N_("Travel speed (mm/min, $110)"), 100, 50000, 100),
    _Number(
        "acceleration", N_("Acceleration (mm/s², lowest of $120/$121, 0 = unknown)"),
        0, 50000, 10, 1,
    ),
    _Number("work_width", N_("Work area width (mm, 0 = unknown)"), 0, 5000, 10, 1),
    _Number("work_height", N_("Work area height (mm, 0 = unknown)"), 0, 5000, 10, 1),
)
_MACHINE_RIGHT: Tuple[_Field, ...] = (
    _Check("laser_mode", N_("Laser mode ($32=1)")),
    _Check("arcs", N_("Write curves as arcs (G2/G3)")),
    _Number("kerf_width", N_("Default kerf: full width of the cut (mm)"), 0, 5, 0.01, 2),
    _Choice(
        "air_command", N_("Air assist command"), AirCommand,
        (
            (AirCommand.M7, "M7"),
            (AirCommand.M8, "M8"),
            (AirCommand.NONE, N_("None")),
        ),
    ),
    _Text("scan_offsets", N_("Scan offsets (mm/min:mm; …)")),
    _Text("start_gcode", N_("Start G-code (not checked)"), multiline=True),
    _Text("end_gcode", N_("End G-code (not checked)"), multiline=True),
)
_PREFERENCES_LEFT: Tuple[_Field, ...] = (
    _Number("resolution", N_("Gradient step (mm)"), 0.001, 1, 0.01, 3),
    _Number("rapid_gap", N_("Skip gaps longer than (mm, 0 = never)"), 0, 1000, 1, 1),
    _Choice(
        "debug_level", N_("Messages shown"), DebugLevel,
        (
            (DebugLevel.CRITICAL, N_("Critical")),
            (DebugLevel.WARNING, N_("Warning")),
            (DebugLevel.INFO, N_("Info")),
        ),
    ),
)
_PREFERENCES_RIGHT: Tuple[_Field, ...] = (
    _Check("path_optimization", N_("Enable path order optimization")),
    _Check("direction_optimization", N_("Enable path direction optimization")),
    _Check("autolaunch", N_("Auto-open file after export")),
)

_TOOLTIPS = {
    "module_power": N_(
        "Optical power, not the electrical one. Only used to compare "
        "machines in watts in the material library."
    ),
    "max_power": N_("S value of full power ($30). Higher powers are reduced to it."),
    "max_speed": N_("Higher speeds are reduced to it. Use the lowest of $110 and $111."),
    "travel_speed": N_(
        "Speed of moves with the beam off. Only used to estimate the "
        "duration."
    ),
    "acceleration": N_(
        "Sets the length of the overscan and the estimated duration. "
        "Overscan is off when it is unknown."
    ),
    "work_width": N_("Warns when the head would leave the work area along X."),
    "work_height": N_("Warns when the head would leave the work area along Y."),
    "laser_mode": N_(
        "Must match $32 on the machine. When on, GRBL turns the beam off "
        "during rapid moves."
    ),
    "arcs": N_("Smoother curves and smaller files for cut and contour jobs."),
    "kerf_width": N_(
        "Width of material burnt by the beam. Used by cut jobs that have "
        "no kerf of their own."
    ),
    "air_command": N_("Command that starts the air for jobs with air assist. M9 stops it."),
    "scan_offsets": N_(
        "Realigns lines engraved in opposite directions. For each speed, "
        "gap measured between their edges, e.g. 3000:0.05; 6000:0.1. Empty it during the "
        "Scan Offset Test, which measures these gaps."
    ),
    "start_gcode": N_("Your own lines, run before the first job. They are not checked."),
    "end_gcode": N_(
        "Your own lines, run after the return to the start point. They are "
        "not checked."
    ),
    "resolution": N_(
        "Gradient fills only: shortest distance between two power changes. "
        "Smaller is smoother but makes larger files."
    ),
    "rapid_gap": N_(
        "Empty parts of an engraved line longer than this are crossed at "
        "full speed with the beam off. Needs $32=1."
    ),
    "debug_level": N_("Critical shows the least, Info the most."),
    "path_optimization": N_("Reorders the shapes to shorten the moves between them."),
    "direction_optimization": N_(
        "Shortens these moves further: open paths "
        "can run backwards and closed shapes start at the nearest point."
    ),
    "autolaunch": N_("Opens the G-code with the program associated with .nc files."),
}
"""Short explanation of each field."""


_MACHINE_TAB = 0


class SettingsWindow:
    """Window that edits the settings: a tab for the machine, one for the rest.

    Attributes:
        window: GTK window.
    """

    def __init__(self, settings: MachineSettings, library: Library) -> None:
        """Build the window.

        Args:
            settings: Settings to show.
            library: Material library, for the known machines.
        """
        self._library = library
        self._fields: Dict[str, _Field] = {}
        self._widgets: Dict[str, Gtk.Widget] = {}
        self.window = Gtk.Window(title=_("Ink/Burn : Settings"))

        self._tabs = Gtk.Notebook(margin=12)
        self._add_tab(
            _("Machine"),
            _(
                "Saved in the material library under the manufacturer and the model. "
                "Picking a known machine loads its values."
            ),
            self._build_machine_choice(settings),
            (_MACHINE_LEFT, _MACHINE_RIGHT),
        )
        self._add_tab(
            _("Preferences"),
            _("Kept on this computer only, whatever the machine."),
            None,
            (_PREFERENCES_LEFT, _PREFERENCES_RIGHT),
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(self._tabs, True, True, 0)
        box.pack_start(self._build_buttons(), False, False, 0)
        self.window.add(box)
        self._show(settings, self._fields)
        self._list_models()
        self._maker.connect("changed", lambda _widget: self._list_models())
        for combo in (self._maker, self._model):
            combo.connect("changed", lambda _widget: self._load_machine())
        self._fit_window(box)

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _fit_window(self, box: Gtk.Box) -> None:
        """Open at the size of the content, or of the screen if smaller."""
        box.show_all()
        _minimum, natural = box.get_preferred_size()
        area = Gdk.Display.get_default().get_monitor(0).get_workarea()
        self.window.set_default_size(
            min(natural.width, area.width - 40), min(natural.height, area.height - 80)
        )

    def _build_machine_choice(self, settings: MachineSettings) -> Gtk.Box:
        """Build the manufacturer and model lists."""
        self._maker = Gtk.ComboBoxText.new_with_entry()
        self._model = Gtk.ComboBoxText.new_with_entry()
        for maker in sorted({m.manufacturer for m in self._library.machines} - {""}):
            self._maker.append_text(maker)
        bar = Gtk.Box(spacing=8, margin_bottom=6)
        for label, combo, text in (
            (_("Manufacturer"), self._maker, settings.manufacturer),
            (_("Model"), self._model, settings.model),
        ):
            combo.get_child().set_text(text)
            combo.get_child().set_placeholder_text(
                _("Choose, or type a new name")
            )
            bar.pack_start(Gtk.Label(label=label), False, False, 0)
            bar.pack_start(combo, True, True, 0)
        return bar

    def _add_tab(
        self,
        title: str,
        note: str,
        header: Optional[Gtk.Widget],
        columns: Sequence[Sequence[_Field]],
    ) -> None:
        """Add a tab of fields.

        Args:
            title: Name of the tab.
            note: Where the values are kept.
            header: Widget shown above the fields.
            columns: Fields of each column.
        """
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        explanation = Gtk.Label(xalign=0)
        explanation.set_markup(f"<i>{note}</i>")
        box.pack_start(explanation, False, False, 0)
        if header is not None:
            box.pack_start(header, False, False, 0)
        sides = Gtk.Box(spacing=36, homogeneous=True)
        for column in columns:
            grid = Gtk.Grid(row_spacing=6, column_spacing=12)
            for row, item in enumerate(column):
                self._attach(grid, row, item)
            sides.pack_start(grid, True, True, 0)
        box.pack_start(sides, True, True, 0)
        scroll = Gtk.ScrolledWindow(
            propagate_natural_height=True, propagate_natural_width=True
        )
        scroll.add(box)
        self._tabs.append_page(scroll, Gtk.Label(label=title))

    def _attach(self, grid: Gtk.Grid, row: int, item: _Field) -> None:
        """Add the label and the widget of a field to a grid."""
        self._fields[item.name] = item
        if isinstance(item, _Check):
            widget = Gtk.CheckButton(label=_(item.label))
            widget.set_tooltip_text(_(_TOOLTIPS[item.name]))
            self._widgets[item.name] = widget
            grid.attach(widget, 0, row, 2, 1)
            return
        shown: Gtk.Widget
        match item:
            case _Number():
                widget = shown = Gtk.SpinButton.new_with_range(
                    item.minimum, item.maximum, item.step
                )
                widget.set_digits(item.digits)
                widget.set_width_chars(8)
            case _Choice():
                widget = shown = Gtk.ComboBoxText()
                for value, text in item.options:
                    widget.append(value.value, _(text))
            case _Text(multiline=True):
                widget = Gtk.TextView(monospace=True)
                shown = Gtk.ScrolledWindow(
                    shadow_type=Gtk.ShadowType.IN, min_content_height=60, vexpand=True
                )
                shown.add(widget)
            case _Text():
                widget = shown = Gtk.Entry(placeholder_text=_("speed:gap; speed:gap"))
        shown.set_hexpand(True)
        self._widgets[item.name] = widget
        label = Gtk.Label(label=_(item.label), xalign=0)
        for target in (label, shown):
            target.set_tooltip_text(_(_TOOLTIPS[item.name]))
        grid.attach(label, 0, row, 1, 1)
        grid.attach(shown, 1, row, 1, 1)

    def _build_buttons(self) -> Gtk.Box:
        """Build the bottom bar: reset, version of Ink/Burn, then the other buttons."""
        bar = Gtk.Box(spacing=8, margin=12, margin_top=0)
        reset = Gtk.Button(
            label=_("Reset Defaults"),
            tooltip_text=_("Resets both tabs. Press Save to keep it."),
        )
        cancel = Gtk.Button(label=_("Cancel"))
        save = Gtk.Button(label=_("Save"))
        reset.connect("clicked", lambda _widget: self._show(MachineSettings(), self._fields))
        cancel.connect("clicked", lambda _widget: self.window.destroy())
        save.connect("clicked", lambda _widget: self._save())
        version = Gtk.Label(label=_("Ink/Burn {version}").format(version=VERSION))
        version.get_style_context().add_class("dim-label")
        bar.pack_start(reset, False, False, 0)
        bar.pack_start(version, False, False, 0)
        bar.pack_end(cancel, False, False, 0)
        bar.pack_end(save, False, False, 0)
        return bar

    # ------------------------------------------------------------------
    # Values
    # ------------------------------------------------------------------

    def _show(self, settings: MachineSettings, names: Sequence[str]) -> None:
        """Show the values of some fields.

        Args:
            settings: Source of the values.
            names: Fields to update.
        """
        for name in names:
            widget, value = self._widgets[name], getattr(settings, name)
            match self._fields[name]:
                case _Number():
                    widget.set_value(value)
                case _Check():
                    widget.set_active(value)
                case _Choice():
                    widget.set_active_id(value.value)
                case _Text(multiline=True):
                    widget.get_buffer().set_text(value)
                case _Text():
                    widget.set_text(format_scan_offsets(value))

    def _read(self, name: str) -> Any:
        """Read a field.

        Args:
            name: Field name.

        Returns:
            Value for :class:`MachineSettings`.

        Raises:
            ValueError: If the scan offsets are malformed.
        """
        widget = self._widgets[name]
        match self._fields[name]:
            case _Number(digits=0):
                return int(widget.get_value())
            case _Number():
                return widget.get_value()
            case _Check():
                return widget.get_active()
            case _Choice(kind=kind):
                return kind(widget.get_active_id())
            case _Text(multiline=True):
                buffer = widget.get_buffer()
                return buffer.get_text(*buffer.get_bounds(), False)
            case _:
                return parse_scan_offsets(widget.get_text())

    # ------------------------------------------------------------------
    # Machine
    # ------------------------------------------------------------------

    def _chosen_machine(self) -> MachineId:
        """Machine typed or picked by the user."""
        return self._library.find_machine(
            self._maker.get_active_text() or "", self._model.get_active_text() or ""
        )

    def _list_models(self) -> None:
        """Offer the known models of the chosen manufacturer."""
        maker = self._chosen_machine().manufacturer.casefold()
        self._model.remove_all()
        for machine in sorted(self._library.machines):
            if machine.model and machine.manufacturer.casefold() == maker:
                self._model.append_text(machine.model)

    def _load_machine(self) -> None:
        """Show the characteristics of a machine found in the library."""
        values = self._library.machines.get(self._chosen_machine())
        if values:
            names: List[str] = [f.name for f in (*_MACHINE_LEFT, *_MACHINE_RIGHT)]
            self._show(with_machine_values(MachineSettings(), values), names)

    def _save(self) -> None:
        """Save the settings, and the machine in the library, then close."""
        try:
            values = {name: self._read(name) for name in self._fields}
        except ValueError as exc:
            self._tabs.set_current_page(_MACHINE_TAB)
            entry, icon = self._widgets["scan_offsets"], Gtk.EntryIconPosition.SECONDARY
            entry.set_icon_from_icon_name(icon, "dialog-error")
            entry.set_icon_tooltip_text(icon, str(exc))
            entry.grab_focus()
            return
        machine = self._chosen_machine()
        # Read again to keep what this window does not show.
        settings = replace(
            load_machine_settings(),
            manufacturer=machine.manufacturer,
            model=machine.model,
            **values,
        )
        save_machine_settings(settings)
        if machine != MachineId():
            self._library.set_machine(machine, machine_values(settings))
            save_library(self._library)
        self.window.destroy()


class GlobalOptionsDialog(inkex.EffectExtension):
    """Inkscape effect extension for the settings."""

    def effect(self) -> None:
        """Run the effect: load settings, show dialog, save on confirm."""
        settings = SettingsWindow(load_machine_settings(), load_library())
        settings.window.connect("destroy", Gtk.main_quit)
        settings.window.show_all()
        Gtk.main()


if __name__ == "__main__":
    GlobalOptionsDialog().run()
