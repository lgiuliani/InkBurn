"""Inkscape extension entry point — scan offset test.

Adds blocks of lines engraved back and forth, to measure the gap between both
directions at several speeds.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

from typing import Tuple

from config_core.calibration_ui import ScanOffsetWindow
from pattern_command import MaterialTest
from models.calibration import ScanOffsetPlan
from models.library import Library
from models.machine import MachineSettings
from svg_calibration import draw_scan_offset_test


class ScanOffsetTest(MaterialTest[ScanOffsetPlan]):
    """Inkscape effect that draws the scan offset test."""

    def open_window(self, settings: MachineSettings, library: Library) -> ScanOffsetWindow:
        """Build the window of the test."""
        return ScanOffsetWindow(settings, library)

    def draw(self, plan: ScanOffsetPlan) -> Tuple[float, float]:
        """Add the test to the document and measure it."""
        return draw_scan_offset_test(self.svg, plan)


if __name__ == "__main__":
    ScanOffsetTest().run()
