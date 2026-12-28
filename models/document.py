"""Settings that belong to the drawing rather than to the machine."""

from dataclasses import dataclass, replace

from models.machine import MachineSettings, Origin


@dataclass(frozen=True, slots=True)
class DocumentSettings:
    """Settings kept in the SVG, for all its layers.

    Attributes:
        origin: Point placed at the machine zero.
        cut_last: Run every other job before the first cut.
    """

    origin: Origin
    cut_last: bool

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
