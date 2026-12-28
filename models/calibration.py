"""Patterns that measure the kerf and the gap between scan directions."""

from dataclasses import dataclass, replace
from typing import List, Optional

from models.grid import Axis, describe_job
from models.job import Job
from models.library import with_material_values

LINE_SPACING = 1.0
"""Distance between the lines of a scan offset block, in mm."""


@dataclass(frozen=True, slots=True)
class KerfPlan:
    """Rectangle cut into equal strips, to measure the kerf.

    With ``n`` strips there are ``n + 1`` cuts across the width. The opening
    is one kerf wider than the drawing and each strip one kerf narrower, so
    the strips pushed to one side leave ``(n + 1)`` kerfs.

    Attributes:
        material: Name of the tested material, empty if none.
        job: Cut job.
        strips: Number of strips.
        strip_width: Drawn width of a strip in mm.
        height: Length of the strips in mm.
        label_job: Job that marks the text, None for no text.
    """

    material: str
    job: Job
    strips: int
    strip_width: float
    height: float
    label_job: Optional[Job]

    def cut_job(self) -> Job:
        """Build the job that cuts exactly on the lines."""
        job = self.job.copy()
        job.params["kerf"] = False
        return job

    def title(self) -> List[str]:
        """Describe the pattern and how to read it."""
        return [
            *filter(None, [self.material]),
            describe_job(self.job),
            f"kerf = gap / {self.strips + 1}",
        ]


@dataclass(frozen=True, slots=True)
class ScanOffsetPlan:
    """Blocks of spaced lines, one per speed, engraved back and forth.

    Attributes:
        material: Name of the tested material, empty if none.
        job: Fill job.
        speeds: Speed of each block.
        lines: Number of lines of a block.
        length: Length of the lines in mm.
        label_job: Job that marks the text, None for no text.
    """

    material: str
    job: Job
    speeds: Axis
    lines: int
    length: float
    label_job: Optional[Job]

    def block_job(self, speed: float) -> Job:
        """Build the job of one block.

        Args:
            speed: Feed rate in mm/min.

        Returns:
            Job whose lines are far enough apart to be compared.
        """
        job = with_material_values(
            replace(self.job, passes=1), {"speed": speed, "spacing": LINE_SPACING}
        ).copy()
        job.params.update({"angle": 0.0, "alternate": True, "overscan": True})
        return job

    def title(self) -> List[str]:
        """Describe the settings that the blocks share."""
        job = describe_job(self.job, ("speed", "passes", "spacing"))
        return [*filter(None, [self.material]), f"Scan offset: {job}"]
