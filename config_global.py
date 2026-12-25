"""Inkscape extension entry point — General Machine Settings.

Opens a GTK 3.24 dialog for editing machine-level parameters that
are persisted in ``inkburn.ini`` and act as defaults / upper bounds
for per-job values.
"""

from typing import Dict, Tuple

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

import inkex

from models.machine import (
    AirCommand,
    DebugLevel,
    MachineSettings,
    Origin,
    format_scan_offsets,
    parse_scan_offsets,
)
from models.library import MachineId, machine_values, with_machine_values
from persistence.materials import load_library, save_library
from persistence.preferences import load_machine_settings, save_machine_settings

_AIR_LABELS = {
    AirCommand.M7: "M7",
    AirCommand.M8: "M8",
    AirCommand.NONE: "None",
}
_ORIGIN_LABELS = {
    Origin.PAGE_CORNER: "Page, bottom-left corner",
    Origin.PAGE_CENTER: "Page, center",
    Origin.DRAWING_CORNER: "Drawing, bottom-left corner",
    Origin.DRAWING_CENTER: "Drawing, center",
}
_MOTION_ROWS = (
    ("module_power", "Laser module: optical power (W, 0 = unknown)", 1000, 0.5),
    ("acceleration", "Acceleration (mm/s², lowest of $120/$121, 0 = unknown)", 50000, 10),
    ("work_width", "Work area width (mm, 0 = unknown)", 5000, 10),
    ("work_height", "Work area height (mm, 0 = unknown)", 5000, 10),
    ("rapid_gap", "Cross blanks with G0 above (mm, 0 = never)", 1000, 1),
)


def _gcode_editor(text: str) -> Tuple[Gtk.ScrolledWindow, Gtk.TextBuffer]:
    """Build a small editor for lines of G-code.

    Args:
        text: Initial content.

    Returns:
        Widget to place in the window, and its text.
    """
    view = Gtk.TextView(monospace=True)
    view.get_buffer().set_text(text)
    frame = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
    frame.set_min_content_height(60)
    frame.add(view)
    return frame, view.get_buffer()


def _buffer_text(buffer: Gtk.TextBuffer) -> str:
    """Read the whole content of a text buffer."""
    return buffer.get_text(*buffer.get_bounds(), False)


class GlobalOptionsDialog(inkex.EffectExtension):
    """Inkscape effect extension for machine settings."""

    def effect(self) -> None:
        """Run the effect: load settings, show dialog, save on confirm."""
        settings = load_machine_settings()

        window = Gtk.Window(title="Ink/Burn : Machine Settings")
        window.connect("delete-event", Gtk.main_quit)
        window.set_default_size(620, 760)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        grid = Gtk.Grid(row_spacing=6, column_spacing=12, margin=6)
        # Scrolling keeps the buttons visible on small screens.
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(grid)
        vbox.pack_start(scroll, True, True, 0)

        row = 0

        # Machine
        library = load_library()
        combo_maker = Gtk.ComboBoxText.new_with_entry()
        combo_model = Gtk.ComboBoxText.new_with_entry()
        for label, combo, text in (
            ("Manufacturer", combo_maker, settings.manufacturer),
            ("Model", combo_model, settings.model),
        ):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            combo.get_child().set_text(text)
            combo.get_child().set_placeholder_text("Choose, or type a new name")
            grid.attach(combo, 1, row, 1, 1)
            row += 1
        for maker in sorted({m.manufacturer for m in library.machines} - {""}):
            combo_maker.append_text(maker)

        # Max power
        grid.attach(Gtk.Label(label="Max laser power (S max)", xalign=0), 0, row, 1, 1)
        spin_max_power = Gtk.SpinButton.new_with_range(1, 65535, 100)
        spin_max_power.set_value(settings.max_power)
        grid.attach(spin_max_power, 1, row, 1, 1)
        row += 1

        # Max speed
        grid.attach(Gtk.Label(label="Max feed rate (mm/min)", xalign=0), 0, row, 1, 1)
        spin_max_speed = Gtk.SpinButton.new_with_range(1, 50000, 100)
        spin_max_speed.set_value(settings.max_speed)
        grid.attach(spin_max_speed, 1, row, 1, 1)
        row += 1

        # Travel speed
        grid.attach(Gtk.Label(label="Travel speed (mm/min, $110)", xalign=0), 0, row, 1, 1)
        spin_travel_speed = Gtk.SpinButton.new_with_range(100, 50000, 100)
        spin_travel_speed.set_value(settings.travel_speed)
        grid.attach(spin_travel_speed, 1, row, 1, 1)
        row += 1

        # Resolution
        grid.attach(Gtk.Label(label="Resolution (mm)", xalign=0), 0, row, 1, 1)
        spin_resolution = Gtk.SpinButton.new_with_range(0.001, 1.0, 0.01)
        spin_resolution.set_digits(3)
        spin_resolution.set_value(settings.resolution)
        grid.attach(spin_resolution, 1, row, 1, 1)
        row += 1

        # Kerf width
        grid.attach(Gtk.Label(label="Default kerf: full width of the cut (mm)", xalign=0), 0, row, 1, 1)
        spin_kerf = Gtk.SpinButton.new_with_range(0.0, 5.0, 0.01)
        spin_kerf.set_digits(2)
        spin_kerf.set_value(settings.kerf_width)
        grid.attach(spin_kerf, 1, row, 1, 1)
        row += 1

        # Laser mode ($32=1)
        chk_laser_mode = Gtk.CheckButton(label="Laser mode ($32=1)")
        chk_laser_mode.set_active(settings.laser_mode)
        grid.attach(chk_laser_mode, 0, row, 2, 1)
        row += 1

        # Air-assist command
        grid.attach(Gtk.Label(label="Air assist command", xalign=0), 0, row, 1, 1)
        combo_air = Gtk.ComboBoxText()
        for command, label in _AIR_LABELS.items():
            combo_air.append(command.value, label)
        combo_air.set_active_id(settings.air_command.value)
        grid.attach(combo_air, 1, row, 1, 1)
        row += 1

        # Fast engraving
        motion_spins: Dict[str, Gtk.SpinButton] = {}
        for name, label, maximum, step in _MOTION_ROWS:
            grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            spin = Gtk.SpinButton.new_with_range(0, maximum, step)
            spin.set_digits(1)
            spin.set_value(getattr(settings, name))
            grid.attach(spin, 1, row, 1, 1)
            motion_spins[name] = spin
            row += 1

        grid.attach(
            Gtk.Label(label="Scan offsets (mm/min:mm; …)", xalign=0), 0, row, 1, 1
        )
        entry_offsets = Gtk.Entry(text=format_scan_offsets(settings.scan_offsets))
        entry_offsets.set_placeholder_text("speed:gap; speed:gap")
        grid.attach(entry_offsets, 1, row, 1, 1)
        row += 1

        # Placement and order
        grid.attach(Gtk.Label(label="Machine zero", xalign=0), 0, row, 1, 1)
        combo_origin = Gtk.ComboBoxText()
        for origin, label in _ORIGIN_LABELS.items():
            combo_origin.append(origin.value, label)
        combo_origin.set_active_id(settings.origin.value)
        grid.attach(combo_origin, 1, row, 1, 1)
        row += 1

        chk_cut_last = Gtk.CheckButton(label="Engrave all layers before cutting")
        chk_cut_last.set_active(settings.cut_last)
        grid.attach(chk_cut_last, 0, row, 2, 1)
        row += 1

        # Path optimization
        chk_path_opt = Gtk.CheckButton(label="Enable path order optimization")
        chk_path_opt.set_active(settings.path_optimization)
        grid.attach(chk_path_opt, 0, row, 2, 1)
        row += 1

        # Direction optimization
        chk_dir_opt = Gtk.CheckButton(label="Enable path direction optimization")
        chk_dir_opt.set_active(settings.direction_optimization)
        grid.attach(chk_dir_opt, 0, row, 2, 1)
        row += 1

        # Arcs
        chk_arcs = Gtk.CheckButton(label="Write curves as arcs (G2/G3)")
        chk_arcs.set_active(settings.arcs)
        grid.attach(chk_arcs, 0, row, 2, 1)
        row += 1

        # Autolaunch
        chk_autolaunch = Gtk.CheckButton(label="Auto-open file after export")
        chk_autolaunch.set_active(settings.autolaunch)
        grid.attach(chk_autolaunch, 0, row, 2, 1)
        row += 1

        # Debug level
        grid.attach(Gtk.Label(label="Debug level", xalign=0), 0, row, 1, 1)
        combo_debug = Gtk.ComboBoxText()
        for level in DebugLevel:
            combo_debug.append(level.value, level.value.capitalize())
        combo_debug.set_active_id(settings.debug_level.value)
        grid.attach(combo_debug, 1, row, 1, 1)
        row += 1

        # Custom G-code
        frame_start, start_gcode = _gcode_editor(settings.start_gcode)
        frame_end, end_gcode = _gcode_editor(settings.end_gcode)
        for label, frame in (
            ("Start G-code (not checked)", frame_start),
            ("End G-code (not checked)", frame_end),
        ):
            grid.attach(Gtk.Label(label=label, xalign=0, yalign=0), 0, row, 1, 1)
            grid.attach(frame, 1, row, 1, 1)
            row += 1

        # Buttons
        btns = Gtk.ButtonBox(spacing=10)
        btn_save = Gtk.Button(label="Save")
        btn_reset = Gtk.Button(label="Reset Defaults")
        btn_cancel = Gtk.Button(label="Cancel")
        btns.pack_start(btn_save, False, False, 0)
        btns.pack_start(btn_reset, False, False, 0)
        btns.pack_start(btn_cancel, False, False, 0)
        vbox.pack_start(btns, False, False, 0)

        def chosen_machine() -> MachineId:
            return library.find_machine(
                combo_maker.get_active_text() or "", combo_model.get_active_text() or ""
            )

        def list_models(_: object) -> None:
            maker = chosen_machine().manufacturer.casefold()
            combo_model.remove_all()
            for machine in sorted(library.machines):
                if machine.model and machine.manufacturer.casefold() == maker:
                    combo_model.append_text(machine.model)

        def on_machine_changed(_: object) -> None:
            values = library.machines.get(chosen_machine())
            if values:
                show_machine(with_machine_values(MachineSettings(), values))

        def show_machine(machine: MachineSettings) -> None:
            spin_max_power.set_value(machine.max_power)
            spin_max_speed.set_value(machine.max_speed)
            spin_travel_speed.set_value(machine.travel_speed)
            spin_kerf.set_value(machine.kerf_width)
            chk_laser_mode.set_active(machine.laser_mode)
            combo_air.set_active_id(machine.air_command.value)
            entry_offsets.set_text(format_scan_offsets(machine.scan_offsets))
            chk_arcs.set_active(machine.arcs)
            start_gcode.set_text(machine.start_gcode)
            end_gcode.set_text(machine.end_gcode)
            for name in ("module_power", "acceleration", "work_width", "work_height"):
                motion_spins[name].set_value(getattr(machine, name))

        list_models(None)
        combo_maker.connect("changed", list_models)
        combo_maker.connect("changed", on_machine_changed)
        combo_model.connect("changed", on_machine_changed)

        def on_save(_: object) -> None:
            try:
                scan_offsets = parse_scan_offsets(entry_offsets.get_text())
            except ValueError as exc:
                entry_offsets.set_icon_from_icon_name(
                    Gtk.EntryIconPosition.SECONDARY, "dialog-error"
                )
                entry_offsets.set_icon_tooltip_text(
                    Gtk.EntryIconPosition.SECONDARY, str(exc)
                )
                entry_offsets.grab_focus()
                return
            machine = chosen_machine()
            new_settings = MachineSettings(
                manufacturer=machine.manufacturer,
                model=machine.model,
                max_power=int(spin_max_power.get_value()),
                max_speed=int(spin_max_speed.get_value()),
                travel_speed=int(spin_travel_speed.get_value()),
                resolution=spin_resolution.get_value(),
                kerf_width=spin_kerf.get_value(),
                laser_mode=chk_laser_mode.get_active(),
                air_command=AirCommand(combo_air.get_active_id()),
                scan_offsets=scan_offsets,
                origin=Origin(combo_origin.get_active_id()),
                cut_last=chk_cut_last.get_active(),
                **{name: spin.get_value() for name, spin in motion_spins.items()},
                debug_level=DebugLevel(combo_debug.get_active_id() or DebugLevel.WARNING.value),
                path_optimization=chk_path_opt.get_active(),
                direction_optimization=chk_dir_opt.get_active(),
                autolaunch=chk_autolaunch.get_active(),
                arcs=chk_arcs.get_active(),
                start_gcode=_buffer_text(start_gcode),
                end_gcode=_buffer_text(end_gcode),
            )
            save_machine_settings(new_settings)
            if machine != MachineId():
                library.set_machine(machine, machine_values(new_settings))
                save_library(library)
            Gtk.main_quit()

        def on_reset(_: object) -> None:
            defaults = MachineSettings()
            show_machine(defaults)
            spin_resolution.set_value(defaults.resolution)
            motion_spins["rapid_gap"].set_value(defaults.rapid_gap)
            combo_origin.set_active_id(defaults.origin.value)
            chk_cut_last.set_active(defaults.cut_last)
            chk_path_opt.set_active(defaults.path_optimization)
            chk_dir_opt.set_active(defaults.direction_optimization)
            chk_autolaunch.set_active(defaults.autolaunch)
            combo_debug.set_active_id(defaults.debug_level.value)

        btn_save.connect("clicked", on_save)
        btn_cancel.connect("clicked", lambda _: Gtk.main_quit())
        btn_reset.connect("clicked", on_reset)

        window.add(vbox)
        window.show_all()
        Gtk.main()


if __name__ == "__main__":
    GlobalOptionsDialog().run()
