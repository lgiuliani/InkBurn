"""GTK UI manager for layer/job configuration dialog.

Provides a left panel with an ordered layer list and a right panel
with job management controls (add/copy/remove/reorder/edit).
"""

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango
from typing import Dict, List, Optional

from config_core.copy_dialog import CopyDialog
from config_core.helpers import (
    ChoiceButtons,
    decimals,
    make_labeled_check,
    make_labeled_choice,
    make_labeled_spin,
)
from config_core.job_help import job_help
from models.document import DocumentSettings
from models.job import (
    JOB_PARAM_SPECS,
    Job,
    JobParamSpec,
    JobType,
    LaserMode,
    job_type_label,
)
from models.layer import Layer
from models.limits import job_warnings
from models.library import MachineId
from models.machine import MachineSettings, Origin
from persistence.materials import load_library, save_library
from persistence.preferences import save_document_defaults
from translation import N_, _

_ORIGINS = (
    (Origin.PAGE_CORNER, N_("Page, bottom-left corner")),
    (Origin.PAGE_CENTER, N_("Page, center")),
    (Origin.DRAWING_CORNER, N_("Drawing, bottom-left corner")),
    (Origin.DRAWING_CENTER, N_("Drawing, center")),
)

_POWERS = ("power_max", "power_min")
"""Fields shown in percent, but stored as S values."""

_WINDOW_SIZE = (1440, 700)
"""Size in pixels that shows every parameter of every job type."""


class UIManager:
    """Manage the GTK UI, wiring widgets to the Layer/Job models.

    The material library is read once, then again before each change so that
    nothing saved by another window is lost.
    """

    def __init__(
        self,
        layers: List[Layer],
        elements: Dict[str, object],
        settings: MachineSettings,
        document: DocumentSettings,
    ) -> None:
        """Initialize the UI manager and build the GTK window.

        Args:
            layers: Ordered list of layers from SVG.
            elements: Mapping of layer_id → SVG element.
            settings: Machine in use.
            document: Settings of the drawing.
        """
        self.document = document
        self._settings = settings
        self._machine = MachineId(settings.manufacturer, settings.model)
        self._library = load_library()
        self.layers = layers
        self.elements = elements
        self._current_layer_idx: Optional[int] = None
        self._current_job_idx: Optional[int] = None
        self._param_widgets: Dict[str, object] = {}

        self._build_window()
        self._populate_layer_list()

    # ------------------------------------------------------------------
    # Window construction
    # ------------------------------------------------------------------

    def _build_window(self) -> None:
        """Build the main GTK window with layer and job panels."""
        self.window = Gtk.Window(title=_("Ink/Burn : Layer & Job Configuration"))
        area = Gdk.Display.get_default().get_monitor(0).get_workarea()
        self.window.set_default_size(
            min(_WINDOW_SIZE[0], area.width - 40),
            min(_WINDOW_SIZE[1], area.height - 80),
        )

        panes = Gtk.Paned(
            orientation=Gtk.Orientation.HORIZONTAL, wide_handle=True, margin=8
        )
        panes.set_position(360)

        # Left: layer list
        left_frame = Gtk.Frame(label=_("Layers"))
        left_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        self._layer_store = Gtk.ListStore(str, str, str, bool)
        self._layer_tv = Gtk.TreeView(model=self._layer_store)
        self._setup_layer_columns()
        scroll_layers = Gtk.ScrolledWindow()
        scroll_layers.set_min_content_width(120)
        scroll_layers.add(self._layer_tv)
        left_box.pack_start(scroll_layers, True, True, 0)
        left_frame.add(left_box)
        left_side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left_side.pack_start(left_frame, True, True, 0)
        left_side.pack_start(self._build_document_group(), False, False, 0)
        panes.pack1(left_side, resize=False, shrink=False)

        # Right: jobs + detail
        right_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=8
        )

        # Job list
        job_frame = Gtk.Frame(label=_("Jobs"))
        job_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        job_box.pack_start(self._build_material_bar(), False, False, 0)
        self._job_store = Gtk.ListStore(str, str, bool)
        self._job_tv = Gtk.TreeView(model=self._job_store)
        self._setup_job_columns()
        scroll_jobs = Gtk.ScrolledWindow()
        scroll_jobs.set_min_content_height(150)
        scroll_jobs.add(self._job_tv)
        job_box.pack_start(scroll_jobs, True, True, 0)

        btn_bar = self._build_job_buttons()
        job_box.pack_start(btn_bar, False, False, 0)
        job_frame.add(job_box)
        right_box.pack_start(job_frame, False, True, 0)

        # Job detail area
        self._detail_frame = detail_frame = Gtk.Frame(label=_("Job Parameters"))
        self._detail_grid = Gtk.Grid(
            column_spacing=32, row_spacing=6, margin=8
        )
        # Without a horizontal scrollbar, the window is never too narrow.
        detail_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        detail_scroll.add(self._detail_grid)
        detail_frame.add(detail_scroll)
        right_box.pack_start(detail_frame, True, True, 0)

        # Bottom buttons
        bottom_bar = Gtk.Box(spacing=8, margin=4)
        btn_save = Gtk.Button(label=_("Save & Close"))
        btn_close = Gtk.Button(label=_("Cancel"))
        btn_save.connect("clicked", self._on_save)
        btn_close.connect("clicked", self._on_close)
        self._warning = Gtk.Label(
            xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END
        )
        bottom_bar.pack_start(self._warning, True, True, 0)
        bottom_bar.pack_end(btn_close, False, False, 0)
        bottom_bar.pack_end(btn_save, False, False, 0)
        right_box.pack_start(bottom_bar, False, False, 0)

        panes.pack2(right_box, resize=True, shrink=False)
        rejected = [message for layer in self.layers for message in layer.rejected]
        if rejected:
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            content.pack_start(self._build_rejected_bar(rejected), False, False, 0)
            content.pack_start(panes, True, True, 0)
            self.window.add(content)
        else:
            self.window.add(panes)

        # Connect selection signals
        self._layer_tv.get_selection().connect("changed", self._on_layer_selected)
        self._job_tv.get_selection().connect("changed", self._on_job_selected)

        self.saved = False

    def _build_rejected_bar(self, messages: List[str]) -> Gtk.InfoBar:
        """Tell which saved jobs are missing from the window.

        Args:
            messages: One message per job.

        Returns:
            Bar shown above the layers.
        """
        lines = [_("Jobs with an impossible value, removed when you save:"), *messages]
        label = Gtk.Label(
            label="\n".join(lines), xalign=0, wrap=True, lines=6,
            ellipsize=Pango.EllipsizeMode.END, tooltip_text="\n".join(lines),
        )
        bar = Gtk.InfoBar(message_type=Gtk.MessageType.WARNING)
        bar.get_content_area().pack_start(label, True, True, 0)
        return bar

    def _build_document_group(self) -> Gtk.Frame:
        """Build the settings of the whole drawing.

        Returns:
            Frame shown under the layers.
        """
        self._origin = Gtk.ComboBoxText(
            tooltip_text=_(
                "Point of the page or of the drawing placed where the head "
                "is when the job starts."
            )
        )
        for origin, text in _ORIGINS:
            self._origin.append(origin.value, _(text))
        self._origin.set_active_id(self.document.origin.value)
        self._cut_last = Gtk.CheckButton(
            label=_("Engrave all layers before cutting"),
            active=self.document.cut_last,
            tooltip_text=_(
                "Runs all contour, fill and raster jobs before the cuts, so "
                "that parts do not move while they are engraved."
            ),
        )
        default = Gtk.Button(
            label=_("Set as default"),
            halign=Gtk.Align.END,
            tooltip_text=_(
                "Use these two values for the drawings that have none. Saved "
                "at once, even if you cancel afterwards."
            ),
        )
        self._origin.connect("changed", lambda _: self._read_document())
        self._cut_last.connect("toggled", lambda _: self._read_document())
        default.connect("clicked", lambda _: save_document_defaults(self.document))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        for widget in (
            Gtk.Label(label=_("Start point (where the head is)"), xalign=0),
            self._origin,
            self._cut_last,
            default,
        ):
            box.pack_start(widget, False, False, 0)
        frame = Gtk.Frame(label=_("Document"))
        frame.add(box)
        return frame

    def _read_document(self) -> None:
        """Remember the settings of the drawing shown in the window."""
        self.document = DocumentSettings(
            Origin(self._origin.get_active_id()), self._cut_last.get_active()
        )

    def _build_job_buttons(self) -> Gtk.Box:
        """Build the buttons under the job list, in separate groups.

        Returns:
            Row with the buttons that add, copy, move and remove jobs.
        """
        bar = Gtk.Box(spacing=36, margin_top=4)
        add_group = Gtk.Box(spacing=4)
        for job_type in JobType:
            button = Gtk.Button(label=f"+ {job_type_label(job_type)}")
            button.connect("clicked", lambda _w, t=job_type: self._add_job(t))
            add_group.pack_start(button, False, False, 0)

        copy_group = Gtk.Box(spacing=4)
        duplicate = Gtk.Button(
            label=_("Duplicate"), tooltip_text=_("Copy the selected job just below it")
        )
        self._copy_button = Gtk.Button(
            label=_("Copy to layers…"),
            tooltip_text=_(
                "Add copies of the selected job, or of all the jobs of the "
                "layer, to other layers"
            ),
        )
        duplicate.connect("clicked", lambda _: self._duplicate_job())
        self._copy_button.connect("clicked", lambda _: self._copy_to_layers())
        copy_group.pack_start(duplicate, False, False, 0)
        copy_group.pack_start(self._copy_button, False, False, 0)

        move_group = Gtk.Box(spacing=4)
        up, down = Gtk.Button(label=_("↑ Up")), Gtk.Button(label=_("↓ Down"))
        up.connect("clicked", lambda _: self._move_job(-1))
        down.connect("clicked", lambda _: self._move_job(1))
        move_group.pack_start(up, False, False, 0)
        move_group.pack_start(down, False, False, 0)

        remove = Gtk.Button(label=_("— Remove"))
        remove.connect("clicked", lambda _: self._remove_job())
        self._job_buttons = (duplicate, up, down, remove)
        for button in (*self._job_buttons, self._copy_button):
            button.set_sensitive(False)
        bar.pack_start(add_group, False, False, 0)
        bar.pack_start(copy_group, False, False, 0)
        bar.pack_end(remove, False, False, 0)
        bar.pack_end(move_group, False, False, 0)
        return bar

    def _select_job(self, index: int) -> None:
        """Select a job so that its parameters are shown.

        Args:
            index: Position in the list; the nearest one is used.
        """
        count = len(self._job_store)
        if count:
            path = Gtk.TreePath(max(0, min(index, count - 1)))
            self._job_tv.get_selection().select_path(path)
            self._job_tv.scroll_to_cell(path, None, False, 0, 0)

    # ------------------------------------------------------------------
    # Layer columns & population
    # ------------------------------------------------------------------

    def _setup_layer_columns(self) -> None:
        """Set up columns for the layer treeview."""
        rend_name = Gtk.CellRendererText()
        col_name = Gtk.TreeViewColumn(_("Layer"), rend_name, text=1)
        col_name.set_resizable(True)
        self._layer_tv.append_column(col_name)

        rend_summary = Gtk.CellRendererText()
        col_summary = Gtk.TreeViewColumn(_("Info"), rend_summary, text=2)
        self._layer_tv.append_column(col_summary)

    def _populate_layer_list(self) -> None:
        """Fill layer store from model data."""
        self._layer_store.clear()
        for layer in self.layers:
            vis_marker = "" if layer.visible else _("  (hidden)")
            self._layer_store.append([
                layer.layer_id,
                layer.label + vis_marker,
                layer.get_summary(),
                layer.visible,
            ])

    # ------------------------------------------------------------------
    # Job columns & population
    # ------------------------------------------------------------------

    def _setup_job_columns(self) -> None:
        """Set up columns for the job treeview."""
        rend_toggle = Gtk.CellRendererToggle()
        rend_toggle.set_property("activatable", True)
        rend_toggle.connect("toggled", self._on_job_toggle_active)
        col_active = Gtk.TreeViewColumn(_("On"), rend_toggle, active=2)
        self._job_tv.append_column(col_active)

        rend_type = Gtk.CellRendererText()
        col_type = Gtk.TreeViewColumn(_("Type"), rend_type, text=0)
        self._job_tv.append_column(col_type)

        rend_summary = Gtk.CellRendererText()
        col_summary = Gtk.TreeViewColumn(_("Summary"), rend_summary, text=1)
        col_summary.set_expand(True)
        self._job_tv.append_column(col_summary)

    def _populate_job_list(self) -> None:
        """Fill job store from the currently selected layer."""
        self._job_store.clear()
        self._current_job_idx = None
        self._clear_detail()

        layer = self._current_layer()
        if layer is None:
            return

        for job in layer.jobs:
            self._job_store.append([
                job_type_label(job.type),
                job.get_summary(),
                job.active,
            ])

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def _on_layer_selected(self, selection: Gtk.TreeSelection) -> None:
        """Handle layer selection change."""
        model, it = selection.get_selected()
        if not it:
            return
        path = model.get_path(it)
        self._current_layer_idx = path.get_indices()[0]
        self._refresh_material_bar()
        self._populate_job_list()
        self._select_job(0)
        self._refresh_warning()

    def _on_job_selected(self, selection: Gtk.TreeSelection) -> None:
        """Handle job selection change."""
        model, it = selection.get_selected()
        if not it:
            return
        path = model.get_path(it)
        self._current_job_idx = path.get_indices()[0]
        self._build_detail_form()

    def _on_job_toggle_active(self, renderer: object, path: str) -> None:
        """Toggle a job's active state."""
        row = self._job_store[path]
        row[2] = not row[2]
        layer = self._current_layer()
        if layer is None:
            return
        idx = int(path)
        if 0 <= idx < len(layer.jobs):
            layer.jobs[idx].active = row[2]
            row[1] = layer.jobs[idx].get_summary()
            self._update_layer_summary()

    def _on_save(self, _button: object) -> None:
        """Save and close the dialog."""
        self.saved = True
        self.window.destroy()

    def _on_close(self, _button: object) -> None:
        """Close without saving."""
        self.window.destroy()

    # ------------------------------------------------------------------
    # Job management
    # ------------------------------------------------------------------

    def _add_job(self, job_type: JobType) -> None:
        """Add a new job to the current layer."""
        layer = self._current_layer()
        if layer is None:
            return
        job = layer.add_job(job_type)
        layer.jobs[-1:] = self._library.apply(self._machine, layer.material, [job])
        self._populate_job_list()
        self._select_job(len(layer.jobs) - 1)
        self._update_layer_summary()

    def _duplicate_job(self) -> None:
        """Copy the selected job just below it, and select the copy."""
        layer, job = self._current_layer(), self._current_job()
        if layer is None or job is None:
            return
        index = self._current_job_idx + 1
        layer.jobs.insert(index, job.copy())
        self._populate_job_list()
        self._select_job(index)
        self._update_layer_summary()

    def _copy_to_layers(self) -> None:
        """Ask for layers, and add copies of jobs after those they have.

        The material of these layers does not change, nor is it applied.
        """
        layer, job = self._current_layer(), self._current_job()
        if layer is None or job is None:
            return
        rows = [
            (other, row)
            for other, row in zip(self.layers, self._layer_store)
            if other is not layer
        ]
        dialog = CopyDialog(self.window, [row[1] for _, row in rows])
        if dialog.ask():
            jobs = layer.jobs if dialog.whole_layer() else [job]
            for index in dialog.checked():
                other, row = rows[index]
                other.jobs.extend(source.copy() for source in jobs)
                row[2] = other.get_summary()
        dialog.dialog.destroy()

    def _remove_job(self) -> None:
        """Remove the selected job."""
        layer = self._current_layer()
        if layer is None or self._current_job_idx is None:
            return
        index = self._current_job_idx
        layer.remove_job(index)
        self._populate_job_list()
        self._select_job(index)
        self._update_layer_summary()

    def _move_job(self, direction: int) -> None:
        """Move the selected job up (-1) or down (+1)."""
        layer = self._current_layer()
        if layer is None or self._current_job_idx is None:
            return
        idx = self._current_job_idx
        if direction < 0:
            moved = layer.move_job_up(idx)
            new_idx = idx - 1 if moved else idx
        else:
            moved = layer.move_job_down(idx)
            new_idx = idx + 1 if moved else idx

        self._populate_job_list()
        self._select_job(new_idx)

    # ------------------------------------------------------------------
    # Job detail form
    # ------------------------------------------------------------------

    def _clear_detail(self) -> None:
        """Remove all widgets from the detail panel."""
        for child in self._detail_grid.get_children():
            self._detail_grid.remove(child)
        self._param_widgets.clear()
        self._detail_frame.set_label(_("Job Parameters"))
        for button in self._job_buttons:
            button.set_sensitive(self._current_job() is not None)
        self._copy_button.set_sensitive(
            self._current_job() is not None and len(self.layers) > 1
        )

    def _build_detail_form(self) -> None:
        """Build the parameter form for the selected job."""
        self._clear_detail()

        job = self._current_job()
        if job is None:
            return

        self._detail_frame.set_label(
            _("Job Parameters: {type}").format(type=job_type_label(job.type))
        )
        rows: List[Gtk.Box] = []

        # Laser mode
        box_lm, choice_lm = make_labeled_choice(_("Laser mode"), [
            ("M3", _("M3 (Constant Power)")),
            ("M4", _("M4 (Dynamic Power)")),
        ])
        choice_lm.set_active_id(job.laser_mode.value)
        choice_lm.connect("changed", self._on_laser_mode_changed)
        box_lm.set_tooltip_text(job_help(job.type, "laser_mode"))
        rows.append(box_lm)

        # Air assist checkbox
        box_air, chk_air = make_labeled_check(_("Air assist"))
        chk_air.set_active(job.air_assist)
        chk_air.connect("toggled", lambda w: self._update_job_field("air_assist", w.get_active()))
        box_air.set_tooltip_text(job_help(job.type, "air_assist"))
        rows.append(box_air)

        # Type-specific parameters
        for spec in JOB_PARAM_SPECS[job.type]:
            name, label, ptype = spec.name, _(spec.label), spec.value_type
            if ptype is bool:
                box, widget = make_labeled_check(label)
                val = job.params.get(name, False)
                widget.set_active(bool(val))
                widget.connect("toggled", lambda w, n=name: self._on_param_changed_bool(w, n))
                self._param_widgets[name] = widget
            elif ptype is str:
                box, widget = make_labeled_choice(
                    label, [(value, _(text)) for value, text in spec.options]
                )
                widget.set_active_id(str(job.params.get(name, spec.default)))
                widget.connect("changed", lambda w, n=name: self._on_param_changed_choice(w, n))
                self._param_widgets[name] = widget
            elif name in _POWERS:
                box = self._build_power_field(spec, job)
            else:
                box, widget = make_labeled_spin(
                    label, spec.min_v, spec.max_v, spec.step
                )
                val = self._get_job_value(job, name)
                # GTK reads the text back, so hidden decimals would be lost.
                widget.set_digits(
                    0 if ptype is int else max(spec.digits, decimals(spec.step, val))
                )
                widget.set_value(float(val))
                widget.connect("value-changed", lambda w, n=name, t=ptype: self._on_param_changed(w, n, t))
                self._param_widgets[name] = widget
            box.set_tooltip_text(job_help(job.type, name))
            rows.append(box)

        # Two columns, read from top to bottom, keep everything in view.
        height = (len(rows) + 1) // 2
        for idx, row in enumerate(rows):
            row.set_hexpand(True)
            self._detail_grid.attach(row, idx // height, idx % height, 1, 1)
        self._detail_grid.show_all()

    def _build_power_field(self, spec: JobParamSpec, job: Job) -> Gtk.Box:
        """Build a power in percent of the machine maximum, with its S value.

        The job changes only when the user changes the field. GTK reads the
        text back when the field is left, so the field starts from the rounded
        percentage that it shows, not from the exact one.

        Args:
            spec: Power field of the job.
            job: Job to edit.

        Returns:
            Row with the field.
        """
        maximum = self._settings.max_power
        power = self._get_job_value(job, spec.name)
        percent = round(100.0 * power / maximum, 1)
        title = _(spec.label).partition(" (")[0]
        box, spin = make_labeled_spin(f"{title} (%)", 0, max(100.0, percent), 1)
        spin.set_digits(1)
        spin.set_value(percent)
        s_value = Gtk.Label(label=f"= S{power:g}", xalign=0, width_chars=8)
        box.pack_start(s_value, False, False, 0)

        def store(field: Gtk.SpinButton) -> None:
            """Convert the new percentage, to a whole S value as in the G-code."""
            value = float(round(field.get_value() * maximum / 100.0))
            s_value.set_text(f"= S{value:g}")
            self._update_job_field(spec.name, value)

        spin.connect("value-changed", store)
        self._param_widgets[spec.name] = spin
        return box

    # ------------------------------------------------------------------
    # Material of the layer
    # ------------------------------------------------------------------

    def _build_material_bar(self) -> Gtk.Box:
        """Build the material selector of the selected layer.

        Returns:
            Row with the material name and its buttons, above its comment.
        """
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._material_combo = Gtk.ComboBoxText.new_with_entry()
        entry = self._material_combo.get_child()
        entry.set_placeholder_text(_("Choose a material, or type a new name"))
        self._material_handler = self._material_combo.connect(
            "changed", self._on_material_changed
        )
        entry.connect("activate", lambda _: self._apply_material())
        title = _("Layer material ({machine})").format(machine=self._machine.label)
        bar.pack_start(Gtk.Label(label=title, xalign=0), False, False, 0)
        bar.pack_start(self._material_combo, True, True, 0)
        for label, tooltip, action in (
            (_("Apply"), _("Reset the jobs to the material"), self._apply_material),
            (_("Save"), _("Save the jobs and the comment as this material"), self._save_material),
            (_("Delete"), _("Remove from the library"), self._delete_material),
        ):
            button = Gtk.Button(label=label, tooltip_text=tooltip)
            button.connect("clicked", lambda _w, run=action: run())
            bar.pack_start(button, False, False, 0)
        self._comment = Gtk.Entry(
            placeholder_text=_("Supplier, result, precautions…"),
            tooltip_text=_(
                "Note about this material, kept in the library. Press Save "
                "to keep a change; it also saves the jobs."
            ),
        )
        comment_bar = Gtk.Box(spacing=4)
        comment_bar.pack_start(Gtk.Label(label=_("Comment")), False, False, 0)
        comment_bar.pack_start(self._comment, True, True, 0)
        self._material_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, sensitive=False
        )
        self._material_box.pack_start(bar, False, False, 0)
        self._material_box.pack_start(comment_bar, False, False, 0)
        return self._material_box

    def _show_comment(self) -> None:
        """Show the comment of the material of the selected layer."""
        layer = self._current_layer()
        name = layer.material if layer else ""
        self._comment.set_text(self._library.comment(self._machine, name))

    def _refresh_material_bar(self) -> None:
        """Show the library and the material of the selected layer."""
        layer = self._current_layer()
        combo = self._material_combo
        self._material_box.set_sensitive(layer is not None)
        combo.handler_block(self._material_handler)
        combo.remove_all()
        for name in self._library.materials(self._machine):
            combo.append_text(name)
        combo.get_child().set_text(layer.material if layer else "")
        combo.handler_unblock(self._material_handler)
        self._show_comment()

    def _refresh_warning(self) -> None:
        """Tell what does not suit the machine in the selected layer."""
        layer = self._current_layer()
        messages = job_warnings(layer.jobs, self._settings) if layer else []
        if layer and layer.material:
            known = self._library.materials(self._machine)
            if layer.material not in known:
                messages.insert(
                    0,
                    _("'{material}' has no settings saved for {machine}").format(
                        material=layer.material, machine=self._machine.label
                    ),
                )
        text = "\n".join(messages)
        self._warning.set_tooltip_text(text or None)
        self._warning.set_markup(
            f'<span foreground="#c01c28">{GLib.markup_escape_text("; ".join(messages))}'
            "</span>"
        )

    def _on_material_changed(self, combo: Gtk.ComboBoxText) -> None:
        """Remember the material, and apply it when picked from the list."""
        layer = self._current_layer()
        if layer is None:
            return
        layer.material = (combo.get_active_text() or "").strip()
        self._show_comment()
        if combo.get_active() >= 0:
            self._apply_material()
        self._update_layer_summary()

    def _apply_material(self) -> None:
        """Give every job of the layer the settings of its material."""
        layer = self._current_layer()
        if layer is None:
            return
        layer.jobs = self._library.apply(self._machine, layer.material, layer.jobs)
        for row, job in zip(self._job_store, layer.jobs):
            row[1] = job.get_summary()
        self._build_detail_form()
        self._refresh_warning()

    def _save_material(self) -> None:
        """Save the jobs of the layer and the comment in the library.

        When several jobs have the same type, the selected one is used.
        """
        layer = self._current_layer()
        if layer is None or not layer.material:
            return
        selected = self._current_job()
        jobs = [selected, *layer.jobs] if selected else layer.jobs
        self._library = load_library()
        self._library.store_jobs(self._machine, layer.material, jobs)
        self._library.set_comment(
            self._machine, layer.material, self._comment.get_text()
        )
        save_library(self._library)
        self._refresh_material_bar()
        self._refresh_warning()

    def _delete_material(self) -> None:
        """Remove the material from the library; the jobs do not change."""
        layer = self._current_layer()
        if layer is None:
            return
        self._library = load_library()
        self._library.remove_material(self._machine, layer.material)
        save_library(self._library)
        layer.material = ""
        self._refresh_material_bar()
        self._update_layer_summary()

    # ------------------------------------------------------------------
    # Parameter callbacks
    # ------------------------------------------------------------------

    def _get_job_value(self, job: Job, name: str) -> float:
        """Get a numeric value from a job, checking top-level attrs first.

        Args:
            job: Job to read from.
            name: Parameter name.

        Returns:
            Value as float.
        """
        if hasattr(job, name):
            return float(getattr(job, name))
        return float(job.params.get(name, 0))

    def _on_laser_mode_changed(self, choice: ChoiceButtons) -> None:
        """Handle laser mode change."""
        job = self._current_job()
        if job is None:
            return
        val = choice.get_active_id()
        if val:
            job.laser_mode = LaserMode(val)
            self._refresh_job_row()

    def _on_param_changed(self, widget: Gtk.SpinButton, name: str, ptype: type) -> None:
        """Handle spin button value change."""
        job = self._current_job()
        if job is None:
            return
        val = int(widget.get_value()) if ptype is int else widget.get_value()
        self._update_job_field(name, val)

    def _on_param_changed_bool(self, widget: Gtk.CheckButton, name: str) -> None:
        """Handle check button toggle."""
        job = self._current_job()
        if job is None:
            return
        self._update_job_field(name, widget.get_active())

    def _on_param_changed_choice(self, widget: Gtk.ComboBoxText | ChoiceButtons, name: str) -> None:
        """Handle a new choice."""
        job = self._current_job()
        if job is None:
            return
        val = widget.get_active_id()
        if val:
            self._update_job_field(name, val)

    def _update_job_field(self, name: str, value: object) -> None:
        """Update a field on the current job.

        Args:
            name: Field or param key name.
            value: New value.
        """
        job = self._current_job()
        if job is None:
            return
        if hasattr(job, name) and name not in ("params", "type", "id"):
            setattr(job, name, value)
        else:
            job.params[name] = value
        self._refresh_job_row()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _current_layer(self) -> Optional[Layer]:
        """Return the currently selected layer or None."""
        if self._current_layer_idx is None:
            return None
        if 0 <= self._current_layer_idx < len(self.layers):
            return self.layers[self._current_layer_idx]
        return None

    def _current_job(self) -> Optional[Job]:
        """Return the currently selected job or None."""
        layer = self._current_layer()
        if layer is None or self._current_job_idx is None:
            return None
        if 0 <= self._current_job_idx < len(layer.jobs):
            return layer.jobs[self._current_job_idx]
        return None

    def _refresh_job_row(self) -> None:
        """Update the summary text of the current job row."""
        job = self._current_job()
        if job is None or self._current_job_idx is None:
            return
        row = self._job_store[self._current_job_idx]
        row[1] = job.get_summary()
        self._update_layer_summary()

    def _update_layer_summary(self) -> None:
        """Refresh the layer summary in the layer list."""
        if self._current_layer_idx is None:
            return
        layer = self._current_layer()
        if layer is None:
            return
        row = self._layer_store[self._current_layer_idx]
        row[2] = layer.get_summary()
        self._refresh_warning()
