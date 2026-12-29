"""Common part of the commands that add a test pattern to the document."""

from typing import Generic, Tuple, TypeVar

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

import inkex

from config_core.material_test_ui import MaterialTestWindow
from models.library import Library
from models.machine import MachineSettings
from persistence.materials import load_library
from persistence.preferences import load_machine_settings
from persistence.svg_io import has_jobs, save_version
from translation import _

PlanT = TypeVar("PlanT")


class MaterialTest(inkex.EffectExtension, Generic[PlanT]):
    """Inkscape effect that shows a window, then draws its pattern."""

    def open_window(
        self, settings: MachineSettings, library: Library
    ) -> MaterialTestWindow[PlanT]:
        """Build the window of the test.

        Args:
            settings: Machine in use.
            library: Material library.
        """
        raise NotImplementedError

    def draw(self, plan: PlanT) -> Tuple[float, float]:
        """Add the pattern to the document.

        Args:
            plan: Pattern confirmed by the user.

        Returns:
            Width and height needed from the corner of the page, in mm.
        """
        raise NotImplementedError

    def effect(self) -> None:
        """Run the effect: show the window, then draw on confirm."""
        dialog = self.open_window(load_machine_settings(), load_library())
        dialog.window.connect("destroy", Gtk.main_quit)
        dialog.window.show_all()
        Gtk.main()
        if dialog.plan is None:
            return
        if not has_jobs(self.svg):
            # Older jobs stay as they are, and so does their version.
            save_version(self.svg)
        width, height = self.draw(dialog.plan)
        page_width = self.svg.to_dimensional(self.svg.viewport_width, "mm")
        page_height = self.svg.to_dimensional(self.svg.viewport_height, "mm")
        if width > page_width or height > page_height:
            inkex.errormsg(
                _("The test needs {width} x {height} mm and leaves the page.").format(
                    width=f"{width:.0f}", height=f"{height:.0f}"
                )
            )
