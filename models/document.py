"""Settings that belong to the drawing rather than to the machine."""

from dataclasses import dataclass, field, replace
from typing import Tuple

from models.machine import MachineSettings, Origin
from translation import N_

ORIGIN_LABELS = {
    Origin.PAGE_CORNER: N_("Page, bottom-left corner"),
    Origin.PAGE_CENTER: N_("Page, center"),
    Origin.DRAWING_CORNER: N_("Drawing, bottom-left corner"),
    Origin.DRAWING_CENTER: N_("Drawing, center"),
}
"""Name of each start point. Translate it when it is shown."""


@dataclass(frozen=True, slots=True)
class DocumentSettings:
    """Settings kept in the SVG, for all its layers.

    Attributes:
        origin: Point placed at the machine zero.
        cut_last: Run every other job before the first cut.
        rejected: One message per saved value replaced by its default because
            it is unknown.
    """

    origin: Origin
    cut_last: bool
    rejected: Tuple[str, ...] = field(default=(), compare=False)

    @classmethod
    def defaults(cls, settings: MachineSettings) -> "DocumentSettings":
        """Values of a drawing that has none.

        Args:
            settings: Settings saved on the computer.

        Returns:
            Document settings.
        """
        return cls(settings.origin, settings.cut_last)

    def applied_to(self, settings: MachineSettings) -> MachineSettings:
        """Use these values in place of those saved on the computer.

        Args:
            settings: Settings saved on the computer.

        Returns:
            New settings.
        """
        return replace(settings, origin=self.origin, cut_last=self.cut_last)
