"""Reading and writing of the material library.

The JSON file sits next to the extension and can be edited by hand or copied
to another computer.
"""

import json
from pathlib import Path
from typing import Any, Dict, Optional

from models.job import JobType
from models.library import (
    MACHINE_SPECS,
    MATERIAL_SPECS,
    EntryKey,
    Library,
    MachineId,
    Values,
)

_LIBRARY_PATH = Path(__file__).resolve().parent.parent / "materials.json"
_VERSION = 2


def _known(job_type: JobType, values: Values) -> Values:
    """Keep the values that depend on the material."""
    names = [spec.name for spec in MATERIAL_SPECS[job_type]]
    return {name: values[name] for name in names if name in values}


def _read_first_version(data: Dict[str, Any]) -> Library:
    """Read a library that had no machine.

    Args:
        data: Content of the file.

    Returns:
        Library whose materials wait for a machine.
    """
    library = Library()
    for entry in data["materials"]:
        job_type, settings = JobType(entry["type"]), entry["settings"]
        library.put(
            EntryKey(MachineId(), entry["name"], job_type),
            _known(job_type, {**settings, **settings.get("params", {})}),
        )
    return library


def load_library(path: Optional[Path] = None) -> Library:
    """Read the library.

    Args:
        path: Optional file path (useful for tests).

    Returns:
        Library, empty when the file does not exist.
    """
    path = path or _LIBRARY_PATH
    if not path.exists():
        return Library()
    data = json.loads(path.read_text(encoding="utf-8"))
    if "machines" not in data:
        return _read_first_version(data)
    library = Library()
    names = [spec.name for spec in MACHINE_SPECS]
    for record in data["machines"]:
        machine = MachineId(record["manufacturer"], record["model"])
        values = record["characteristics"]
        library.machines[machine] = {n: values[n] for n in names if n in values}
        for material in record["materials"]:
            for name, settings in material["jobs"].items():
                job_type = JobType(name)
                library.put(
                    EntryKey(machine, material["name"], job_type),
                    _known(job_type, settings),
                )
            library.set_comment(machine, material["name"], material.get("comment", ""))
    return library


def save_library(library: Library, path: Optional[Path] = None) -> None:
    """Write the library.

    Args:
        library: Library to save.
        path: Optional file path.
    """
    machines = [
        {
            "manufacturer": machine.manufacturer,
            "model": machine.model,
            "characteristics": values,
            "materials": [
                {
                    "name": material,
                    **({"comment": comment} if comment else {}),
                    "jobs": {
                        job_type.value: library.entries[key]
                        for job_type in JobType
                        if (key := EntryKey(machine, material, job_type))
                        in library.entries
                    },
                }
                for material in library.materials(machine)
                for comment in (library.comment(machine, material),)
            ],
        }
        for machine, values in sorted(library.machines.items())
    ]
    text = json.dumps(
        {"version": _VERSION, "machines": machines}, indent=2, ensure_ascii=False
    )
    (path or _LIBRARY_PATH).write_text(text + "\n", encoding="utf-8")
