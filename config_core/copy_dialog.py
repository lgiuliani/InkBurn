"""Window that chooses the layers that receive copies of jobs."""

from typing import List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from translation import _

_CHECKED = 0
_NAME = 1


class CopyDialog:
    """Choice of the jobs to copy and of the layers that receive them.

    Attributes:
        dialog: GTK dialog.
    """

    def __init__(self, parent: Gtk.Window, names: List[str]) -> None:
        """Build the dialog.

        Args:
            parent: Window that opens the dialog.
            names: Layers that can receive the copies.
        """
        self.dialog = Gtk.Dialog(
            title=_("Copy to layers"), transient_for=parent, modal=True
        )
        self.dialog.set_default_size(360, 420)
        self.dialog.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        self._copy = self.dialog.add_button(_("Copy"), Gtk.ResponseType.OK)
        self._copy.set_sensitive(False)

        self._one = Gtk.RadioButton(label=_("The selected job"))
        self._all = Gtk.RadioButton(
            label=_("All the jobs of the layer"), group=self._one
        )
        self._layers = Gtk.ListStore(bool, str)
        for name in names:
            self._layers.append([False, name])
        view = Gtk.TreeView(model=self._layers, headers_visible=False)
        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", lambda _, path: self._toggle(int(path)))
        view.append_column(Gtk.TreeViewColumn("", toggle, active=_CHECKED))
        view.append_column(
            Gtk.TreeViewColumn("", Gtk.CellRendererText(), text=_NAME)
        )
        view.connect("row-activated", lambda _, path, _c: self._toggle(path[0]))
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        scroll.add(view)

        box = self.dialog.get_content_area()
        box.set_spacing(6)
        box.set_property("margin", 8)
        for widget in (
            self._one,
            self._all,
            Gtk.Label(label=_("Added after the jobs of these layers:"), xalign=0),
        ):
            box.pack_start(widget, False, False, 0)
        box.pack_start(scroll, True, True, 0)
        box.show_all()

    def _toggle(self, index: int) -> None:
        """Check or uncheck a layer."""
        row = self._layers[index]
        row[_CHECKED] = not row[_CHECKED]
        self._copy.set_sensitive(bool(self.checked()))

    def checked(self) -> List[int]:
        """List the checked layers, by position."""
        return [idx for idx, row in enumerate(self._layers) if row[_CHECKED]]

    def whole_layer(self) -> bool:
        """Tell whether every job of the layer is copied."""
        return self._all.get_active()

    def ask(self) -> bool:
        """Show the dialog until the user answers.

        Returns:
            True when the copy is confirmed.
        """
        confirmed = self.dialog.run() == Gtk.ResponseType.OK
        self.dialog.hide()
        return confirmed
