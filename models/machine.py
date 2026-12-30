"""Machine settings model for InkBurn extension.

Machine settings are persisted in an INI file and act as defaults and
upper bounds for per-job values.
"""

import math
from dataclasses import dataclass
from enum import Enum
from typing import Tuple

from translation import _

ScanOffsets = Tuple[Tuple[float, float], ...]
"""``(feed rate in mm/min, gap in mm)`` pairs, by rising feed rate."""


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


class Origin(str, Enum):
    """Point of the page or of the drawing placed at the machine zero."""

    PAGE_CORNER = "page_corner"
    PAGE_CENTER = "page_center"
    DRAWING_CORNER = "drawing_corner"
    DRAWING_CENTER = "drawing_center"


def parse_scan_offsets(text: str) -> ScanOffsets:
    """Read a scan offset table such as ``"3000:0.05; 6000:0.1"``.

    Decimal commas are accepted.

    Args:
        text: ``speed:offset`` entries separated by semicolons.

    Returns:
        Table sorted by feed rate (empty for blank text).

    Raises:
        ValueError: If an entry is malformed or not finite (``nan``, ``inf``),
            a feed rate is not positive or the same feed rate is given twice.
    """
    table = []
    for entry in map(str.strip, filter(str.strip, text.replace(",", ".").split(";"))):
        speed, separator, offset = entry.partition(":")
        if not separator:
            raise ValueError(
                _("Expected speed:offset, got '{entry}'").format(entry=entry)
            )
        try:
            pair = (float(speed), float(offset))
            if not all(map(math.isfinite, pair)):
                raise ValueError("not finite")
            table.append(pair)
        except ValueError as exc:
            raise ValueError(
                _("Expected two numbers, got '{entry}'").format(entry=entry)
            ) from exc
    speeds = {speed for speed, _gap in table}
    if len(speeds) != len(table) or any(speed <= 0 for speed in speeds):
        raise ValueError(_("Feed rates must be positive and all different"))
    return tuple(sorted(table))


def format_scan_offsets(table: ScanOffsets) -> str:
    """Write a scan offset table in the form read by the parser.

    Args:
        table: Scan offset table.

    Returns:
        ``speed:offset`` entries separated by semicolons.
    """
    return "; ".join(f"{speed:g}:{offset:g}" for speed, offset in table)


_ABOVE_ZERO = ("max_power", "max_speed")
_ZERO_OR_MORE = (
    "travel_speed",
    "resolution",
    "kerf_width",
    "acceleration",
    "work_width",
    "work_height",
    "rapid_gap",
    "module_power",
)


@dataclass(slots=True)
class MachineSettings:
    """Machine-level configuration.

    These values are stored outside the SVG (in Inkscape preferences or
    INI file) and act as defaults / maxima for job parameters.

    Attributes:
        max_power: Maximum S value the controller supports.
        max_speed: Maximum feed rate in mm/min.
        travel_speed: Rate of G0 moves (``$110``) in mm/min, for the estimate.
        resolution: Minimum positioning resolution in mm.
        kerf_width: Full width of the cut in mm, for jobs without their own.
        laser_mode: Whether $32=1 laser mode is enabled.
        air_command: Air-assist command, or ``NONE`` to never emit one.
        acceleration: Lowest of ``$120`` and ``$121`` in mm/s², 0 if unknown.
        work_width: Usable X travel in mm, 0 if unknown.
        work_height: Usable Y travel in mm, 0 if unknown.
        rapid_gap: Blank length in mm above which a scan line is crossed
            with G0, 0 to never do so.
        scan_offsets: Gap between forward and backward lines per feed rate.
        origin: Point placed at the machine zero.
        cut_last: Run every fill and raster job before the first cut.
        debug_level: Logging verbosity.
        path_optimization: Enable nearest-neighbor path reordering.
        direction_optimization: Enable path direction reversal.
        module_power: Optical power of the laser module in W, 0 if unknown.
        manufacturer: Maker of the machine, to find it in the material library.
        model: Model of the machine.
        autolaunch: Auto-open generated file after export.
        arcs: Write curves with G2 and G3 instead of short straight moves.
        start_gcode: Lines of G-code run before the first job.
        end_gcode: Lines of G-code run after the return to the machine zero.
    """

    max_power: int = 1000
    max_speed: int = 6000
    travel_speed: int = 4000
    resolution: float = 0.1
    kerf_width: float = 0.0
    laser_mode: bool = True
    air_command: AirCommand = AirCommand.M7
    acceleration: float = 0.0
    work_width: float = 0.0
    work_height: float = 0.0
    rapid_gap: float = 5.0
    scan_offsets: ScanOffsets = ()
    origin: Origin = Origin.PAGE_CORNER
    cut_last: bool = False
    debug_level: DebugLevel = DebugLevel.WARNING
    path_optimization: bool = True
    direction_optimization: bool = True
    module_power: float = 0.0
    manufacturer: str = ""
    model: str = ""
    autolaunch: bool = False
    arcs: bool = False
    start_gcode: str = ""
    end_gcode: str = ""

    def __post_init__(self) -> None:
        """Refuse the numbers that no machine can have.

        The ranges of the windows are narrower. Values out of them are
        accepted, since they may come from a file edited by hand.

        Raises:
            ValueError: If a number is not finite or has the wrong sign.
        """
        for name in (*_ABOVE_ZERO, *_ZERO_OR_MORE):
            value = getattr(self, name)
            if math.isfinite(value) and (value > 0 or value == 0 and name in _ZERO_OR_MORE):
                continue
            message = (
                _("'{name}' must be a number above 0, not {value}")
                if name in _ABOVE_ZERO
                else _("'{name}' must be a number, 0 or more, not {value}")
            )
            raise ValueError(message.format(name=name, value=value))
        for speed, gap in self.scan_offsets:
            if not (math.isfinite(speed) and math.isfinite(gap)) or speed <= 0:
                raise ValueError(f"Scan offsets must be finite: {self.scan_offsets}")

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
