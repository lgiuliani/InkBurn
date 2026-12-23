"""Material library: named job settings kept in a JSON file.

The file sits next to the extension and can be edited by hand or copied to
another computer.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from models.job import Job, JobType

_LIBRARY_PATH = Path(__file__).resolve().parent.parent / "materials.json"
_IDENTITY_KEYS = ("id", "active", "type")


@dataclass(frozen=True, slots=True)
class Material:
    """Settings of one job type for one material.

    Attributes:
        name: Name chosen by the user, such as the material and its thickness.
        job_type: Job type the settings are meant for.
        settings: Job fields, without its identity.
    """

    name: str
    job_type: JobType
    settings: Dict[str, Any]

    @classmethod
    def from_job(cls, name: str, job: Job) -> "Material":
        """Copy the settings of a job.

        Args:
            name: Name of the material.
            job: Source job.

        Returns:
            New library entry.
        """
        settings = job.to_dict()
        for key in _IDENTITY_KEYS:
            del settings[key]
        return cls(name, job.type, settings)

    def apply(self, job: Job) -> Job:
        """Build a copy of a job with the settings of the material.

        Args:
            job: Job of the same type.

        Returns:
            Job with the same id and active state. Options missing from the
            entry keep the value they have in the job.
        """
        merged = {**job.to_dict(), **self.settings}
        merged["params"] = {**job.params, **self.settings.get("params", {})}
        for key in _IDENTITY_KEYS:
            merged[key] = job.to_dict()[key]
        return Job.from_dict(merged)


def load_materials(path: Optional[Path] = None) -> List[Material]:
    """Read the library.

    Args:
        path: Optional file path (useful for tests).

    Returns:
        Entries sorted by name; empty when the file does not exist.
    """
    path = path or _LIBRARY_PATH
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    materials = [
        Material(entry["name"], JobType(entry["type"]), entry["settings"])
        for entry in data["materials"]
    ]
    return sorted(materials, key=lambda material: material.name.casefold())


def save_materials(materials: List[Material], path: Optional[Path] = None) -> None:
    """Write the library.

    Args:
        materials: Entries to save.
        path: Optional file path.
    """
    data = {
        "materials": [
            {"name": m.name, "type": m.job_type.value, "settings": m.settings}
            for m in materials
        ]
    }
    text = json.dumps(data, indent=2, ensure_ascii=False)
    (path or _LIBRARY_PATH).write_text(text + "\n", encoding="utf-8")


def store_material(materials: List[Material], new: Material) -> List[Material]:
    """Add an entry, replacing the one with the same name and job type.

    Args:
        materials: Current entries.
        new: Entry to add.

    Returns:
        New list.
    """
    return [*remove_material(materials, new.name, new.job_type), new]


def remove_material(
    materials: List[Material], name: str, job_type: JobType
) -> List[Material]:
    """Remove an entry.

    Args:
        materials: Current entries.
        name: Name of the entry.
        job_type: Job type of the entry.

    Returns:
        New list.
    """
    return [m for m in materials if (m.name, m.job_type) != (name, job_type)]
