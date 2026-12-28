"""GTK windows that prepare the kerf and scan offset tests."""

from typing import List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from config_core.material_test_ui import (
    AxisFields,
    MaterialTestWindow,
    form,
    number,
    spin,
)
from models.calibration import KerfPlan, ScanOffsetPlan
from models.grid import Axis
from models.job import JobType
from models.library import Library
from models.machine import MachineSettings
from translation import _


def _side_by_side(*parts: Gtk.Widget) -> Gtk.Box:
    """Place groups of fields in columns of the same width."""
    box = Gtk.Box(spacing=36, homogeneous=True)
    for part in parts:
        box.pack_start(part, True, True, 0)
    return box


class KerfWindow(MaterialTestWindow[KerfPlan]):
    """Window that prepares the kerf test."""

    def __init__(self, settings: MachineSettings, library: Library) -> None:
        """Build the window.

        Args:
            settings: Machine in use.
            library: Material library.
        """
        super().__init__(_("Kerf Test"), settings, library)
        self._add_settings(
            power_max=settings.max_power, speed=min(300, settings.max_speed), passes=1
        )
        self._strips = spin(2, 50, 1, 0, 10)
        self._strip_width = spin(1, 50, 1, 1, 5)
        self._height = spin(5, 200, 1, 1, 25)
        explanation = Gtk.Label(
            label=_(
                "Push the strips to one side of the opening and measure the gap. The "
                "kerf is the gap divided by the number of strips plus one."
            ),
            xalign=0,
            wrap=True,
            max_width_chars=60,
        )
        self._assemble(
            (
                explanation,
                form(self._material_row()),
                _side_by_side(
                    form(*self._setting_rows()),
                    form(
                        (_("Number of strips"), self._strips),
                        (_("Strip width (mm)"), self._strip_width),
                        (_("Strip length (mm)"), self._height),
                        *self._label_rows(),
                    ),
                ),
            )
        )

    def _chosen_type(self) -> JobType:
        """The strips are cut."""
        return JobType.CUT

    def _make_plan(self) -> KerfPlan:
        """Read the test shown in the window."""
        return KerfPlan(
            material=self._material_name(),
            job=self._test_job(),
            strips=int(number(self._strips)),
            strip_width=number(self._strip_width),
            height=number(self._height),
            label_job=self._label_job(),
        )


class ScanOffsetWindow(MaterialTestWindow[ScanOffsetPlan]):
    """Window that prepares the scan offset test."""

    def __init__(self, settings: MachineSettings, library: Library) -> None:
        """Build the window.

        Args:
            settings: Machine in use.
            library: Material library.
        """
        super().__init__(_("Scan Offset Test"), settings, library)
        self._add_settings(power_max=0.5 * settings.max_power)
        lowest = min(1000.0, float(settings.max_speed))
        self._speeds = AxisFields(
            Axis("speed", lowest, float(settings.max_speed), 5), settings
        )
        self._lines = spin(4, 50, 1, 0, 10)
        self._length = spin(5, 200, 1, 1, 20)
        explanation = Gtk.Label(
            label=_(
                "For each speed, measure the gap between the ends of the forward and "
                "backward lines."
            ),
            xalign=0,
            wrap=True,
            max_width_chars=60,
        )
        self._assemble(
            (
                explanation,
                form(self._material_row()),
                _side_by_side(
                    form(
                        (_("Lowest speed (mm/min)"), self._speeds.lowest),
                        (_("Highest speed (mm/min)"), self._speeds.highest),
                        (_("Number of speeds"), self._speeds.steps),
                        *self._setting_rows(),
                    ),
                    form(
                        (_("Lines per speed"), self._lines),
                        (_("Line length (mm)"), self._length),
                        *self._label_rows(),
                    ),
                ),
            )
        )
        self.window.set_tooltip_text(
            _(
                "Empty the 'Scan offsets' of Settings, Machine tab, during this test: "
                "they are applied by the export and would hide the gap. Note them first."
            )
        )

    def _chosen_type(self) -> JobType:
        """The lines are those of a fill."""
        return JobType.FILL

    def _notes(self) -> List[str]:
        """Add what would make the measure wrong."""
        notes = super()._notes()
        if self._settings.scan_offsets:
            notes.append(
                _(
                    "Settings contain scan offsets: empty them before exporting this "
                    "test, or only the remaining gap is shown."
                )
            )
        if self._settings.acceleration <= 0:
            notes.append(
                _(
                    "The acceleration is unknown in Settings: without overscan, the ends "
                    "of the lines are engraved too slowly to be measured."
                )
            )
        return notes

    def _make_plan(self) -> ScanOffsetPlan:
        """Read the test shown in the window."""
        return ScanOffsetPlan(
            material=self._material_name(),
            job=self._test_job(),
            speeds=self._speeds.read(),
            lines=int(number(self._lines)),
            length=number(self._length),
            label_job=self._label_job(),
        )
