"""Machine settings model for InkBurn extension.

Machine settings are persisted in an INI file and act as defaults and
upper bounds for per-job values.
"""

from dataclasses import dataclass
from enum import Enum


class DebugLevel(str, Enum):
    """Verbosity level for extension debug output."""

    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class AirCommand(str, Enum):
    """G-code word that switches the air assist on (``M9`` switches it off)."""

    M7 = "M7"
    M8 = "M8"
    NONE = "none"


@dataclass(slots=True)
class MachineSettings:
    """Machine-level configuration.

    These values are stored outside the SVG (in Inkscape preferences or
    INI file) and act as defaults / maxima for job parameters.

    Attributes:
        max_power: Maximum S value the controller supports.
        max_speed: Maximum feed rate in mm/min.
        travel_speed: Rapid travel speed in mm/min.
        resolution: Minimum positioning resolution in mm.
        kerf_width: Laser kerf width in mm (for offset compensation).
        laser_mode: Whether $32=1 laser mode is enabled.
        air_command: Air-assist command, or ``NONE`` to never emit one.
        debug_level: Logging verbosity.
        path_optimization: Enable nearest-neighbor path reordering.
        direction_optimization: Enable path direction reversal.
        autolaunch: Auto-open generated file after export.
    """

    max_power: int = 1000
    max_speed: int = 6000
    travel_speed: int = 4000
    resolution: float = 0.1
    kerf_width: float = 0.0
    laser_mode: bool = True
    air_command: AirCommand = AirCommand.M7
    debug_level: DebugLevel = DebugLevel.WARNING
    path_optimization: bool = True
    direction_optimization: bool = True
    autolaunch: bool = False

    def clamp_power(self, value: float) -> int:
        """Clamp a power value to [0, max_power].

        Args:
            value: Raw power value.

        Returns:
            Clamped integer power value.
        """
        return round(max(0.0, min(value, float(self.max_power))))

    def clamp_speed(self, value: float) -> int:
        """Clamp a speed value to [1, max_speed].

        Args:
            value: Raw speed value in mm/min.

        Returns:
            Clamped integer speed value.
        """
        return round(max(1.0, min(value, float(self.max_speed))))
