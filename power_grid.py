"""Inkscape extension entry point — power / speed test grid.

Opens a GTK 3.24 window that prepares a grid of test squares, starting from the
material library when the material is known, then adds it to the document.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

from typing import Tuple

from config_core.grid_ui import GridWindow
from pattern_command import MaterialTest
from models.grid import GridPlan
from models.library import Library
from models.machine import MachineSettings
from svg_grid import draw_grid, grid_size


class PowerSpeedGrid(MaterialTest[GridPlan]):
    """Inkscape effect that draws the power / speed test grid."""

    def open_window(self, settings: MachineSettings, library: Library) -> GridWindow:
        """Build the window of the test."""
        return GridWindow(settings, library)

    def draw(self, plan: GridPlan) -> Tuple[float, float]:
        """Add the test to the document and measure it."""
        draw_grid(self.svg, plan)
        return grid_size(plan)


if __name__ == "__main__":
    PowerSpeedGrid().run()
