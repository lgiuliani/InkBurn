"""Inkscape extension entry point — Material Library.

Opens a window to consult, compare and edit the settings of every machine,
whichever one is chosen in Machine Settings. The document is not modified.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

from dataclasses import replace

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

import inkex

from config_core.library_ui import LibraryWindow
from models.library import MachineId
from persistence.materials import load_library, save_library
from persistence.preferences import load_machine_settings, save_machine_settings


class LibraryDialog(inkex.EffectExtension):
    """Inkscape effect extension opening the library editor."""

    def effect(self) -> None:
        """Run the effect: load the library, show the window, save back."""
        editor = LibraryWindow(load_library())
        editor.window.connect("destroy", Gtk.main_quit)
        editor.window.show_all()
        Gtk.main()
        if not editor.saved:
            return
        save_library(editor.library)
        settings = load_machine_settings()
        new = editor.renamed.get(MachineId(settings.manufacturer, settings.model))
        if new is not None:
            save_machine_settings(
                replace(settings, manufacturer=new.manufacturer, model=new.model)
            )


if __name__ == "__main__":
    LibraryDialog().run()
