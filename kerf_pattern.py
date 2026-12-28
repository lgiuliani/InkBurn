"""Inkscape extension entry point — kerf test.

Adds a rectangle cut into strips, to measure the width of the cut.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

from typing import Tuple

from config_core.calibration_ui import KerfWindow
from pattern_command import MaterialTest
from models.calibration import KerfPlan
from models.library import Library
from models.machine import MachineSettings
from svg_calibration import draw_kerf_test


class KerfTest(MaterialTest[KerfPlan]):
    """Inkscape effect that draws the kerf test."""

    def open_window(self, settings: MachineSettings, library: Library) -> KerfWindow:
        """Build the window of the test."""
        return KerfWindow(settings, library)

    def draw(self, plan: KerfPlan) -> Tuple[float, float]:
        """Add the test to the document and measure it."""
        return draw_kerf_test(self.svg, plan)


if __name__ == "__main__":
    KerfTest().run()
