"""Test grid: one square per pair of values of two job settings."""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from models.job import Job, JobType
from models.library import MATERIAL_SPECS, material_values, with_material_values
from models.machine import MachineSettings
from translation import N_

GRID_JOB_TYPES: Tuple[Tuple[JobType, str], ...] = (
    (JobType.FILL, N_("Engraving (filled squares)")),
    (JobType.CUT, N_("Cutting (outlined squares)")),
    (JobType.CONTOUR, N_("Marking (outlined squares)")),
)
"""Job types that a grid can test, with their description."""

_SPREAD = 0.4
"""Part of a known value explored on each side of it."""

_STEPS = 5


@dataclass(frozen=True, slots=True)
class GridSetting:
    """Job setting that a grid can vary.

    Attributes:
        name: Job field.
        label: Name shown to the user.
        minimum: Lowest value.
        maximum: Highest value, whatever the machine.
        step: Increment of the spin buttons.
        digits: Number of decimals.
        symbol: Text written before the value on the material.
        burns_more: Whether a higher value burns more.
        limit: Machine setting that bounds the value, empty if none.
        unit: Text written after the value where there is enough room.
    """

    name: str
    label: str
    minimum: float
    maximum: float
    step: float
    digits: int
    symbol: str
    burns_more: bool
    limit: str = ""
    unit: str = ""

    def highest(self, machine: MachineSettings) -> float:
        """Highest value that a machine accepts."""
        return float(getattr(machine, self.limit)) if self.limit else self.maximum

    def text(self, value: float) -> str:
        """Write a value in the little room above a column."""
        return f"{self.symbol}{value:g}"

    def full_text(self, value: float) -> str:
        """Write a value with its unit."""
        return self.text(value) + self.unit


GRID_SETTINGS: Dict[str, GridSetting] = {
    setting.name: setting
    for setting in (
        GridSetting(
            "power_max", N_("Power (S)"), 1, 65535, 10, 0, "S", True, "max_power"
        ),
        GridSetting(
            "speed", N_("Speed (mm/min)"), 10, 50000, 100, 0, "F", False, "max_speed"
        ),
        GridSetting("passes", N_("Passes"), 1, 100, 1, 0, "x", True),
        GridSetting(
            "spacing", N_("Line spacing (mm)"), 0.01, 10, 0.01, 3, "", False, unit=" mm"
        ),
    )
}


def grid_settings(job_type: JobType) -> List[GridSetting]:
    """List the settings that a grid can vary for a job type.

    Args:
        job_type: Job type to test.

    Returns:
        Settings used by this type.
    """
    names = {spec.name for spec in MATERIAL_SPECS[job_type]}
    return [setting for setting in GRID_SETTINGS.values() if setting.name in names]


@dataclass(frozen=True, slots=True)
class Axis:
    """Values given to one setting along the columns or the rows.

    Attributes:
        name: Setting, one of ``GRID_SETTINGS``.
        lowest: First value.
        highest: Last value.
        steps: Number of values.
    """

    name: str
    lowest: float
    highest: float
    steps: int

    def values(self) -> List[float]:
        """Share the values evenly between the bounds, both included.

        Returns:
            Rounded values in rising order, without repetition. The highest
            one is used when there is a single step.
        """
        if self.steps == 1:
            return [self.highest]
        digits = GRID_SETTINGS[self.name].digits
        width = self.highest - self.lowest
        return list(
            dict.fromkeys(
                round(self.lowest + width * idx / (self.steps - 1), digits)
                for idx in range(self.steps)
            )
        )


def default_axis(
    name: str, machine: MachineSettings, known: Optional[float] = None
) -> Axis:
    """Choose the values to test.

    Args:
        name: Setting to vary.
        machine: Machine in use; its limits are respected.
        known: Value that already works on the material, if any.

    Returns:
        Range around the known value, or else a wide one.
    """
    setting = GRID_SETTINGS[name]
    top = setting.highest(machine)
    if known is None:
        lowest, highest = {
            "power_max": (0.2 * top, top),
            "speed": (1000.0, 5000.0),
            "passes": (1.0, 5.0),
            "spacing": (0.05, 0.25),
        }[name]
    else:
        known = min(known, top)
        lowest, highest = known * (1 - _SPREAD), known * (1 + _SPREAD)
        if name == "passes":
            highest = max(highest, known + 2)
    lowest, highest = (
        min(max(round(value, setting.digits), setting.minimum), top)
        for value in (lowest, highest)
    )
    steps = _STEPS
    if name == "passes":
        steps = min(steps, int(highest - lowest) + 1)
    return Axis(name, lowest, highest, steps)


@dataclass(frozen=True, slots=True)
class GridPlan:
    """Everything needed to draw a test grid.

    Attributes:
        material: Name of the tested material, empty if none.
        job: Settings shared by all the squares.
        columns: Setting that varies along X.
        rows: Setting that varies along Y.
        cell: Size of a square in mm.
        gap: Distance between two squares in mm.
        label_job: Job that marks the title and the labels, None for no text.
    """

    material: str
    job: Job
    columns: Axis
    rows: Axis
    cell: float
    gap: float
    label_job: Optional[Job]

    def job_at(self, column: float, row: float) -> Job:
        """Build the job of one square.

        Args:
            column: Value of the setting of the columns.
            row: Value of the setting of the rows.

        Returns:
            New job with its own identity.
        """
        job = with_material_values(
            self.job, {self.columns.name: column, self.rows.name: row}
        )
        if job.type is JobType.FILL:
            job.params["angle"] = 0.0
        elif job.type is JobType.CUT:
            job.params["kerf"] = False
        return job.copy()

    def title(self) -> List[str]:
        """Describe what the rows and the columns do not tell.

        Returns:
            Material, if any, then the settings shared by all the squares.
        """
        axes = (self.columns.name, self.rows.name)
        return [*filter(None, [self.material]), describe_job(self.job, axes)]


def describe_job(job: Job, varied: Collection[str] = ()) -> str:
    """Write the settings of a test on one line.

    The text goes into the drawing, so it stays in English.

    Args:
        job: Job of the test.
        varied: Settings that change within the test, left out.

    Returns:
        Text short enough to be engraved.
    """
    values = material_values(job)
    words = [
        job.type.value.capitalize(),
        *(
            setting.full_text(values[setting.name])
            for setting in grid_settings(job.type)
            if setting.name not in varied
        ),
        job.laser_mode.value,
    ]
    if job.air_assist:
        words.append("air")
    return " ".join(words)
