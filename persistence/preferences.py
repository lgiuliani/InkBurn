"""Machine settings persistence via INI file.

Reads and writes ``MachineSettings`` to ``inkburn.ini`` located alongside
the extension scripts.
"""

import configparser
import json
import logging
import os
from typing import Optional

import inkex

from models.document import DocumentSettings
from models.machine import (
    AirCommand,
    DebugLevel,
    MachineSettings,
    Origin,
    format_scan_offsets,
    parse_scan_offsets,
)
from translation import _

logger = logging.getLogger(__name__)

_CONFIG_SECTION = "InkBurn"

_INI_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "inkburn.ini",
)


def _config_path() -> str:
    """Return the absolute path to the INI file."""
    return _INI_PATH


def load_machine_settings(path: Optional[str] = None) -> MachineSettings:
    """Load machine settings from the INI file.

    Missing keys receive their dataclass defaults.

    Args:
        path: Optional override for the INI file path (useful for tests).

    Returns:
        Populated MachineSettings instance.

    Raises:
        inkex.AbortExtension: If the file cannot be used. Default values would
            hide a wrong kerf or power.
    """
    path = path or _config_path()
    try:
        return _read_settings(path)
    except (ValueError, configparser.Error) as exc:
        raise inkex.AbortExtension(
            _(
                "The settings file cannot be used: {reason}.\n"
                "Correct it, or delete it to start again with the default "
                "settings:\n{path}"
            ).format(reason=exc, path=path)
        ) from exc


def _read_settings(path: str) -> MachineSettings:
    """Read the INI file.

    Args:
        path: File to read. It may be missing.

    Returns:
        Settings of the file, or the default ones.

    Raises:
        ValueError: If a value cannot be used.
        configparser.Error: If the file is not an INI file.
    """
    cp = configparser.ConfigParser(interpolation=None)
    if os.path.exists(path):
        cp.read(path, encoding="utf-8")

    if not cp.has_section(_CONFIG_SECTION):
        return MachineSettings()

    cfg = cp[_CONFIG_SECTION]
    return MachineSettings(
        max_power=cfg.getint("max_power", fallback=1000),
        max_speed=cfg.getint("max_speed", fallback=6000),
        travel_speed=cfg.getint("travel_speed", fallback=4000),
        resolution=cfg.getfloat("resolution", fallback=0.1),
        kerf_width=cfg.getfloat("kerf_width", fallback=0.0),
        laser_mode=cfg.getboolean("laser_mode", fallback=True),
        air_command=AirCommand(cfg.get("air_command", fallback="M7")),
        acceleration=cfg.getfloat("acceleration", fallback=0.0),
        work_width=cfg.getfloat("work_width", fallback=0.0),
        work_height=cfg.getfloat("work_height", fallback=0.0),
        rapid_gap=cfg.getfloat("rapid_gap", fallback=5.0),
        scan_offsets=parse_scan_offsets(cfg.get("scan_offsets", fallback="")),
        origin=Origin(cfg.get("origin", fallback="page_corner")),
        cut_last=cfg.getboolean("cut_last", fallback=False),
        debug_level=DebugLevel(cfg.get("debug_level", fallback="warning")),
        path_optimization=cfg.getboolean("path_optimization", fallback=True),
        direction_optimization=cfg.getboolean("direction_optimization", fallback=True),
        module_power=cfg.getfloat("module_power", fallback=0.0),
        manufacturer=cfg.get("manufacturer", fallback=""),
        model=cfg.get("model", fallback=""),
        autolaunch=cfg.getboolean("autolaunch", fallback=False),
        arcs=cfg.getboolean("arcs", fallback=False),
        # JSON keeps line breaks and lines starting with ";" in a single value.
        start_gcode=json.loads(cfg.get("start_gcode", fallback='""')),
        end_gcode=json.loads(cfg.get("end_gcode", fallback='""')),
    )


def save_machine_settings(
    settings: MachineSettings, path: Optional[str] = None
) -> None:
    """Save machine settings to the INI file.

    Args:
        settings: Settings to persist.
        path: Optional override for the INI file path.
    """
    path = path or _config_path()
    cp = configparser.ConfigParser(interpolation=None)
    cp[_CONFIG_SECTION] = {
        "max_power": str(settings.max_power),
        "max_speed": str(settings.max_speed),
        "travel_speed": str(settings.travel_speed),
        "resolution": str(settings.resolution),
        "kerf_width": str(settings.kerf_width),
        "laser_mode": str(settings.laser_mode).lower(),
        "air_command": settings.air_command.value,
        "acceleration": str(settings.acceleration),
        "work_width": str(settings.work_width),
        "work_height": str(settings.work_height),
        "rapid_gap": str(settings.rapid_gap),
        "scan_offsets": format_scan_offsets(settings.scan_offsets),
        "origin": settings.origin.value,
        "cut_last": str(settings.cut_last).lower(),
        "debug_level": settings.debug_level.value,
        "path_optimization": str(settings.path_optimization).lower(),
        "direction_optimization": str(settings.direction_optimization).lower(),
        "module_power": str(settings.module_power),
        "manufacturer": settings.manufacturer,
        "model": settings.model,
        "autolaunch": str(settings.autolaunch).lower(),
        "arcs": str(settings.arcs).lower(),
        "start_gcode": json.dumps(settings.start_gcode),
        "end_gcode": json.dumps(settings.end_gcode),
    }
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
        
    with open(path, "w", encoding="utf-8") as f:
        cp.write(f)
    logger.debug("Machine settings saved to %s", path)


def save_document_defaults(
    defaults: DocumentSettings, path: Optional[str] = None
) -> None:
    """Change the values used by the drawings that have none.

    The other keys of the INI file are kept as they are.

    Args:
        defaults: New default values.
        path: Optional override for the INI file path.
    """
    path = path or _config_path()
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    if not cp.has_section(_CONFIG_SECTION):
        cp.add_section(_CONFIG_SECTION)
    cp[_CONFIG_SECTION]["origin"] = defaults.origin.value
    cp[_CONFIG_SECTION]["cut_last"] = str(defaults.cut_last).lower()
    with open(path, "w", encoding="utf-8") as f:
        cp.write(f)
