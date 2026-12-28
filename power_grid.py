"""Inkscape extension entry point — power / speed test grid.

Opens a GTK 3.24 window that prepares a grid of test squares, starting from the
material library when the material is known, then adds it to the document.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

import inkex

from config_core.grid_ui import GridWindow
from persistence.materials import load_library
from persistence.preferences import load_machine_settings
from svg_grid import draw_grid, grid_size


class PowerSpeedGrid(inkex.EffectExtension):
    """Inkscape effect that draws a material test grid."""

    def effect(self) -> None:
        """Run the effect: show the window, then add the grid on confirm."""
        dialog = GridWindow(load_machine_settings(), load_library())
        dialog.window.connect("destroy", Gtk.main_quit)
        dialog.window.show_all()
        Gtk.main()
        if dialog.plan is None:
            return
        draw_grid(self.svg, dialog.plan)
        width, height = grid_size(dialog.plan)
        page_width = self.svg.to_dimensional(self.svg.viewport_width, "mm")
        page_height = self.svg.to_dimensional(self.svg.viewport_height, "mm")
        if width > page_width or height > page_height:
            inkex.errormsg(
                f"The grid needs {width:.0f} x {height:.0f} mm and leaves the page."
            )


if __name__ == "__main__":
    PowerSpeedGrid().run()
