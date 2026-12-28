"""Window to consult, compare and edit the whole material library."""

from typing import Any, Dict, Iterable, List, Optional

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from config_core.value_table import Row, Title, ValueTable
from models.job import JobParamSpec, JobType, job_type_label
from models.library import MACHINE_SPECS, MATERIAL_SPECS, EntryKey, Library, MachineId
from models.limits import exceeded_limits
from translation import _, ngettext

_ANY_TYPE = "any"
"""Identifier of the choice that shows every job type."""

_SIZE = (1760, 760)
_COMMENT_COLUMN = 3


def _field_columns() -> List[JobParamSpec]:
    """List each material field once, whatever the job types that use it."""
    fields: Dict[str, JobParamSpec] = {}
    # Fills come first because they use both powers, shown side by side.
    for job_type in (JobType.FILL, JobType.CUT, JobType.RASTER, JobType.CONTOUR):
        for spec in MATERIAL_SPECS[job_type]:
            fields.setdefault(spec.name, spec)
    return list(fields.values())


def _bar(*widgets: Gtk.Widget) -> Gtk.Box:
    """Place widgets side by side."""
    bar = Gtk.Box(spacing=8)
    for widget in widgets:
        bar.pack_start(widget, False, False, 0)
    return bar


def _button(label: str, action: Any) -> Gtk.Button:
    """Build a button that calls a function without argument."""
    button = Gtk.Button(label=label)
    button.connect("clicked", lambda _: action())
    return button


class LibraryWindow:
    """Editor of a library that does not depend on the machine in use.

    Attributes:
        library: Library being edited.
        renamed: New name of each machine renamed since the opening.
        saved: Whether the user asked to keep the changes.
        window: GTK window.
    """

    def __init__(self, library: Library) -> None:
        """Build the window.

        Args:
            library: Library to edit in place.
        """
        self.library = library
        self.renamed: Dict[MachineId, MachineId] = {}
        self.saved = False
        self.window = Gtk.Window(title=_("Ink/Burn : Material Library"))
        area = Gdk.Display.get_default().get_monitor(0).get_workarea()
        self.window.set_default_size(
            min(_SIZE[0], area.width - 40), min(_SIZE[1], area.height - 80)
        )
        self._materials: ValueTable[EntryKey] = ValueTable(
            (
                Title(_("Material"), editable=True),
                Title(_("Action")),
                Title(_("Machine")),
                Title(_("Comment"), editable=True, width=28),
            ),
            _field_columns(),
            self._set_value,
            self._edit_title,
            self._tell,
        )
        self._machines: ValueTable[MachineId] = ValueTable(
            (Title(_("Manufacturer"), editable=True), Title(_("Model"), editable=True)),
            MACHINE_SPECS,
            self._set_characteristic,
            self._rename_machine,
            self._tell,
        )
        tabs = Gtk.Notebook()
        tabs.append_page(self._build_materials_tab(), Gtk.Label(label=_("Materials")))
        tabs.append_page(self._build_machines_tab(), Gtk.Label(label=_("Machines")))
        self._message = Gtk.Label(xalign=0, wrap=True)
        bottom = Gtk.Box(spacing=8)
        bottom.pack_start(self._message, True, True, 0)
        bottom.pack_end(_button(_("Cancel"), self.window.destroy), False, False, 0)
        bottom.pack_end(_button(_("Save & Close"), self._save), False, False, 0)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        box.pack_start(tabs, True, True, 0)
        box.pack_start(bottom, False, False, 0)
        self.window.add(box)
        self._refresh()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _build_materials_tab(self) -> Gtk.Box:
        """Build the comparison table, its filters and its buttons."""
        self._machine_filter = Gtk.ComboBoxText()
        self._type_filter = Gtk.ComboBoxText()
        self._name_filter = Gtk.SearchEntry(placeholder_text=_("Material contains…"))
        self._type_filter.append(_ANY_TYPE, _("All"))
        for job_type in JobType:
            self._type_filter.append(job_type.value, job_type_label(job_type))
        self._type_filter.set_active(0)
        self._machine_filter.connect("changed", lambda _: self._show_materials())
        self._type_filter.connect("changed", lambda _: self._show_materials())
        self._name_filter.connect("changed", lambda _: self._show_materials())

        self._new_machine = Gtk.ComboBoxText()
        self._new_name = Gtk.Entry(placeholder_text=_("Material name"))
        self._new_type = Gtk.ComboBoxText()
        for job_type in JobType:
            self._new_type.append_text(job_type_label(job_type))
        self._new_type.set_active(0)
        self._copy_target = Gtk.ComboBoxText()

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        box.pack_start(
            _bar(
                Gtk.Label(label=_("Show")),
                self._name_filter,
                Gtk.Label(label=_("Action")),
                self._type_filter,
                Gtk.Label(label=_("Machine")),
                self._machine_filter,
            ),
            False, False, 0,
        )
        box.pack_start(self._materials.widget, True, True, 0)
        box.pack_start(
            _bar(
                Gtk.Label(label=_("New")),
                self._new_name,
                self._new_type,
                self._new_machine,
                _button(_("+ Add"), self._add_entry),
            ),
            False, False, 0,
        )
        selection = _bar(
            Gtk.Label(label=_("Selected material: copy to")),
            self._copy_target,
            _button(_("Copy"), self._copy_material),
        )
        selection.pack_end(
            _button(_("— Remove this action"), self._remove_entry), False, False, 0
        )
        box.pack_start(selection, False, False, 0)
        return box

    def _build_machines_tab(self) -> Gtk.Box:
        """Build the table of machines and its buttons."""
        self._new_maker = Gtk.Entry(placeholder_text=_("Manufacturer"))
        self._new_model = Gtk.Entry(placeholder_text=_("Model"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        box.pack_start(self._machines.widget, True, True, 0)
        bar = _bar(
            Gtk.Label(label=_("New")),
            self._new_maker,
            self._new_model,
            _button(_("+ Add"), self._add_machine),
        )
        bar.pack_end(
            _button(_("— Remove machine and its materials"), self._remove_machine),
            False, False, 0,
        )
        box.pack_start(bar, False, False, 0)
        return box

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------

    def _tell(self, message: str) -> None:
        """Show a message at the bottom of the window."""
        self._message.set_markup(
            f'<span foreground="#c01c28">{GLib.markup_escape_text(message)}</span>'
        )

    def _tell_unusable(self, machine: MachineId) -> None:
        """Explain why a machine name is refused."""
        self._tell(
            _("{machine} is empty or already in the library").format(
                machine=machine.label
            )
        )

    def _refresh(
        self,
        entry: Optional[EntryKey] = None,
        machine: Optional[MachineId] = None,
    ) -> None:
        """Show the library again after a change.

        Args:
            entry: Configuration to select.
            machine: Machine to select.
        """
        self._tell("")
        self._sorted = sorted(self.library.machines, key=lambda m: m.label.casefold())
        labels = [m.label for m in self._sorted]
        self._fill(self._machine_filter, (_("All"), *labels))
        self._fill(self._new_machine, labels)
        self._fill(self._copy_target, labels)
        self._show_materials(entry)
        self._machines.show(
            [
                Row(
                    key,
                    key if any(key) else (key.label, ""),
                    {spec.name: spec for spec in MACHINE_SPECS},
                    self.library.machines[key],
                )
                for key in self._sorted
            ],
            machine,
        )

    @staticmethod
    def _fill(combo: Gtk.ComboBoxText, labels: Iterable[str]) -> None:
        """Replace the choices of a list, keeping the current one if possible."""
        labels, current = list(labels), combo.get_active_text()
        combo.remove_all()
        for label in labels:
            combo.append_text(label)
        if labels:
            combo.set_active(labels.index(current) if current in labels else 0)

    def _show_materials(self, selected: Optional[EntryKey] = None) -> None:
        """List the configurations that match the filters.

        The same action on the same material is grouped, so that machines are
        next to each other.

        Args:
            selected: Configuration to select.
        """
        wanted = self._name_filter.get_text().strip().casefold()
        # The first line shows every machine; none is active while it is filled.
        position = self._machine_filter.get_active() - 1
        machine = self._sorted[position] if position >= 0 else None
        action = self._type_filter.get_active_id()
        order = list(JobType)
        keys = sorted(
            (
                key
                for key in self.library.entries
                if wanted in key.material.casefold()
                and machine in (None, key.machine)
                and action in (_ANY_TYPE, key.job_type.value)
            ),
            key=lambda k: (
                k.material.casefold(), order.index(k.job_type), k.machine.label.casefold()
            ),
        )
        self._materials.show([self._material_row(key) for key in keys], selected)

    def _material_row(self, key: EntryKey) -> Row[EntryKey]:
        """Describe a configuration, with powers also in percent and in watts.

        Args:
            key: Configuration.

        Returns:
            Row of the table.
        """
        values = self.library.entries[key]
        machine = self.library.machines[key.machine]
        maximum = machine.get("max_power")
        module = machine.get("module_power")
        notes = {}
        for name in ("power_max", "power_min"):
            if maximum and name in values:
                share = values[name] / maximum
                watts = f", {share * module:.1f} W" if module else ""
                notes[name] = f" ({share:.0%}{watts})".replace("%", " %")
        return Row(
            key,
            (
                key.material,
                job_type_label(key.job_type),
                key.machine.label,
                self.library.comment(key.machine, key.material),
            ),
            {spec.name: spec for spec in MATERIAL_SPECS[key.job_type]},
            values,
            exceeded_limits(values, machine),
            notes,
        )

    # ------------------------------------------------------------------
    # Changes
    # ------------------------------------------------------------------

    def _set_value(self, key: EntryKey, name: str, value: Any) -> None:
        """Change or forget one value of a configuration."""
        values = self.library.entries[key]
        values.pop(name, None)
        if value is not None:
            values[name] = value
        self._refresh(entry=key)
        warning = exceeded_limits(values, self.library.machines[key.machine]).get(name)
        if warning:
            self._tell(
                _("{machine}: {message}").format(
                    machine=key.machine.label, message=warning
                )
            )

    def _set_characteristic(self, key: MachineId, name: str, value: Any) -> None:
        """Change or forget one characteristic of a machine."""
        self.library.machines[key].pop(name, None)
        if value is not None:
            self.library.machines[key][name] = value
        self._refresh(machine=key)

    def _edit_title(self, key: EntryKey, column: int, text: str) -> None:
        """Change the comment or the name of a material on its machine."""
        if column == _COMMENT_COLUMN:
            self.library.set_comment(key.machine, key.material, text)
            self._refresh(entry=key)
        else:
            self._rename_material(key, text)

    def _rename_material(self, key: EntryKey, name: str) -> None:
        """Rename a material for all the actions of its machine."""
        if name == key.material:
            return
        if self.library.rename_material(key.machine, key.material, name):
            self._refresh(entry=key._replace(material=name))
        else:
            self._tell(
                _("'{name}' is empty or already used on {machine}").format(
                    name=name, machine=key.machine.label
                )
            )

    def _rename_machine(self, key: MachineId, column: int, name: str) -> None:
        """Change the manufacturer or the model of a machine."""
        parts = list(key)
        parts[column] = name
        new = MachineId(*parts)
        if new == key:
            return
        if not self.library.rename_machine(key, new):
            self._tell_unusable(new)
            return
        first = next((o for o, name in self.renamed.items() if name == key), key)
        self.renamed[first] = new
        self._refresh(machine=new)

    def _add_entry(self) -> None:
        """Add a configuration without values: they must come from a test."""
        name = self._new_name.get_text().strip()
        index = self._new_machine.get_active()
        if not name or index < 0:
            self._tell(_("Type a material name and choose a machine first"))
            return
        key = EntryKey(
            self._sorted[index], name, list(JobType)[self._new_type.get_active()]
        )
        if key in self.library.entries:
            self._tell(
                _("'{name}' already has this action on {machine}").format(
                    name=name, machine=key.machine.label
                )
            )
            return
        self.library.put(key, {})
        self._refresh(entry=key)

    def _remove_entry(self) -> None:
        """Remove the selected configuration."""
        key = self._materials.selected
        if key is not None:
            self.library.remove_entry(key)
            self._refresh()

    def _copy_material(self) -> None:
        """Copy the selected material to the chosen machine."""
        key, index = self._materials.selected, self._copy_target.get_active()
        if key is None or index < 0:
            self._tell(_("Select a line of the table first"))
            return
        target = self._sorted[index]
        count = self.library.copy_material(key.machine, key.material, target)
        self._refresh(entry=key._replace(machine=target))
        message = _("Nothing to copy: {machine} already has these actions")
        if count:
            message = ngettext(
                "{count} action copied to {machine}: test it before use",
                "{count} actions copied to {machine}: test them before use",
                count,
            )
        self._tell(message.format(count=count, machine=target.label))

    def _add_machine(self) -> None:
        """Add a machine whose characteristics are still unknown."""
        machine = self.library.find_machine(
            self._new_maker.get_text(), self._new_model.get_text()
        )
        if machine == MachineId() or machine in self.library.machines:
            self._tell_unusable(machine)
            return
        self.library.machines[machine] = {}
        self._refresh(machine=machine)

    def _remove_machine(self) -> None:
        """Remove the selected machine and its materials."""
        machine = self._machines.selected
        if machine is not None:
            self.library.remove_machine(machine)
            self._refresh()

    def _save(self) -> None:
        """Keep the changes and close."""
        self.saved = True
        self.window.destroy()
