"""GTK helper widgets and parameter schema for job configuration."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GObject, Gtk
from typing import Dict, List, Tuple


def decimals(*values: float) -> int:
    """Count the decimals needed to write every value in full.

    Args:
        values: Numbers to write.

    Returns:
        Number of decimals, four at most.
    """
    return max(
        len(f"{value:.4f}".rstrip("0").partition(".")[2]) for value in values
    )


def make_labeled_spin(
    label_text: str, min_val: float, max_val: float, step: float
) -> Tuple[Gtk.Box, Gtk.SpinButton]:
    """Create a horizontal box with a label and a spin button.

    Args:
        label_text: Label to display.
        min_val: Minimum spin value.
        max_val: Maximum spin value.
        step: Step increment.

    Returns:
        Tuple of (container box, spin button widget).
    """
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    lbl = Gtk.Label(label=label_text, xalign=0)
    lbl.set_width_chars(22)
    spin = Gtk.SpinButton.new_with_range(min_val, max_val, step)
    spin.set_width_chars(8)
    spin.set_valign(Gtk.Align.CENTER)
    box.pack_start(lbl, False, False, 0)
    box.pack_start(spin, True, True, 0)
    return box, spin


def make_labeled_check(label_text: str) -> Tuple[Gtk.Box, Gtk.CheckButton]:
    """Create a horizontal box with a check button.

    Args:
        label_text: Label to display.

    Returns:
        Tuple of (container box, check button widget).
    """
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    chk = Gtk.CheckButton(label=label_text)
    box.pack_start(chk, True, True, 0)
    return box, chk


class ChoiceButtons(Gtk.Box):
    """Radio buttons under each other, used like a ``Gtk.ComboBoxText``.

    The list of a combo box opens over a few pixels when it has two lines, and
    on Linux its scroll arrows can then cover them.
    """

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, options: List[Tuple[str, str]]) -> None:
        """Create the buttons; the first one is active.

        Args:
            options: List of (id, display_text) tuples.
        """
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._buttons: Dict[str, Gtk.RadioButton] = {}
        group = None
        for option, text in options:
            button = Gtk.RadioButton(label=text, group=group)
            group = group or button
            button.connect("toggled", self._on_toggled)
            self._buttons[option] = button
            self.pack_start(button, False, False, 0)

    def _on_toggled(self, button: Gtk.RadioButton) -> None:
        """Tell once that the choice changed: two buttons are toggled."""
        if button.get_active():
            self.emit("changed")

    def get_active_id(self) -> str:
        """Identifier of the active button."""
        return next(key for key, b in self._buttons.items() if b.get_active())

    def set_active_id(self, option: str) -> None:
        """Activate the button with this identifier."""
        self._buttons[option].set_active(True)


def make_labeled_choice(
    label_text: str, options: List[Tuple[str, str]]
) -> Tuple[Gtk.Box, Gtk.ComboBoxText | ChoiceButtons]:
    """Create a horizontal box with a label and a choice.

    Args:
        label_text: Label to display.
        options: List of (id, display_text) tuples.

    Returns:
        Tuple of (container box, radio buttons for two options or else a combo
        box). Both have ``get_active_id``, ``set_active_id`` and ``changed``.
    """
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    lbl = Gtk.Label(label=label_text, xalign=0)
    lbl.set_width_chars(22)
    choice: Gtk.ComboBoxText | ChoiceButtons
    if len(options) == 2:
        choice = ChoiceButtons(options)
    else:
        choice = Gtk.ComboBoxText()
        for opt_id, opt_label in options:
            choice.append(opt_id, opt_label)
    box.pack_start(lbl, False, False, 0)
    box.pack_start(choice, True, True, 0)
    return box, choice
