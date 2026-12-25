"""Helpers for the tests that open real GTK windows."""

from typing import Iterator

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk


def walk(widget: Gtk.Widget) -> Iterator[Gtk.Widget]:
    """Yield a widget and everything it contains."""
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from walk(child)


def press(window: Gtk.Window, label: str) -> None:
    """Click the first button with this label."""
    buttons = (w for w in walk(window) if type(w) is Gtk.Button)
    next(b for b in buttons if b.get_label() == label).clicked()


def show(window: Gtk.Window) -> None:
    """Show a window and let GTK lay it out."""
    window.show_all()
    while Gtk.events_pending():
        Gtk.main_iteration()


def hidden_height(window: Gtk.Window) -> float:
    """Height in pixels that can only be seen by scrolling."""
    adjustments = [
        w.get_vadjustment() for w in walk(window) if isinstance(w, Gtk.ScrolledWindow)
    ]
    return max(a.get_upper() - a.get_page_size() for a in adjustments)
