"""Material library: tested job settings per machine, material and job type."""

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Dict, List, NamedTuple, Tuple

from models.job import JOB_PARAM_SPECS, Job, JobParamSpec, JobType, LaserMode
from models.machine import (
    AirCommand,
    MachineSettings,
    format_scan_offsets,
    parse_scan_offsets,
)

Values = Dict[str, Any]
"""JSON-ready values by field name."""


class MachineId(NamedTuple):
    """Name of a machine; both parts are empty when none was chosen."""

    manufacturer: str = ""
    model: str = ""

    @property
    def label(self) -> str:
        """Name shown to the user."""
        return " ".join(filter(None, self)) or "(no machine)"


class EntryKey(NamedTuple):
    """Place of one configuration in the library."""

    machine: MachineId
    material: str
    job_type: JobType


_MODE_SPEC = JobParamSpec(
    "laser_mode", "Laser mode", str, 0, 0, 0,
    options=tuple((mode.value, mode.value) for mode in LaserMode),
)
_AIR_SPEC = JobParamSpec("air_assist", "Air assist", bool, 0, 1, 1)

_MATERIAL_FIELDS = {
    JobType.CUT: ("speed", "power_max", "passes", "kerf_width"),
    JobType.CONTOUR: ("speed", "power_max", "passes"),
    JobType.FILL: ("speed", "power_max", "power_min", "passes", "spacing"),
    JobType.RASTER: ("speed", "power_max", "power_min", "dpi", "dither", "gamma"),
}

MATERIAL_SPECS: Dict[JobType, Tuple[JobParamSpec, ...]] = {
    job_type: (
        *(spec for spec in JOB_PARAM_SPECS[job_type] if spec.name in names),
        _MODE_SPEC,
        _AIR_SPEC,
    )
    for job_type, names in _MATERIAL_FIELDS.items()
}
"""Job fields that depend on the material. The others belong to the drawing."""

MACHINE_SPECS: Tuple[JobParamSpec, ...] = (
    JobParamSpec("max_power", "Max power (S)", int, 1, 65535, 1),
    JobParamSpec("max_speed", "Max feed rate (mm/min)", int, 1, 50000, 1),
    JobParamSpec("travel_speed", "Travel speed (mm/min)", int, 100, 50000, 1),
    JobParamSpec("acceleration", "Acceleration (mm/s²)", float, 0, 50000, 1),
    JobParamSpec("work_width", "Width (mm)", float, 0, 5000, 1),
    JobParamSpec("work_height", "Height (mm)", float, 0, 5000, 1),
    JobParamSpec("kerf_width", "Default kerf (mm)", float, 0, 5, 0.01),
    JobParamSpec("laser_mode", "$32=1", bool, 0, 1, 1),
    JobParamSpec(
        "air_command", "Air command", str, 0, 0, 0,
        options=tuple((command.value, command.value) for command in AirCommand),
    ),
    JobParamSpec("scan_offsets", "Scan offsets", str, 0, 0, 0),
)
"""Machine settings that describe the machine, not the way of working."""


def machine_values(settings: MachineSettings) -> Values:
    """Extract the characteristics of the machine from the settings.

    Args:
        settings: Machine settings.

    Returns:
        JSON-ready values, by field name.
    """
    values = {spec.name: getattr(settings, spec.name) for spec in MACHINE_SPECS}
    values["scan_offsets"] = format_scan_offsets(settings.scan_offsets)
    return {k: v.value if isinstance(v, Enum) else v for k, v in values.items()}


def with_machine_values(settings: MachineSettings, values: Values) -> MachineSettings:
    """Replace the characteristics of the machine in the settings.

    Args:
        settings: Current settings.
        values: Known characteristics; the others keep their value.

    Returns:
        New settings.
    """
    changes = dict(values)
    if "air_command" in changes:
        changes["air_command"] = AirCommand(changes["air_command"])
    if "scan_offsets" in changes:
        changes["scan_offsets"] = parse_scan_offsets(changes["scan_offsets"])
    return replace(settings, **changes)


def material_values(job: Job) -> Values:
    """Extract from a job the values that depend on the material.

    Args:
        job: Any job.

    Returns:
        JSON-ready values, by field name.
    """
    data = job.to_dict()
    flat = {**data, **data["params"]}
    return {
        spec.name: flat[spec.name]
        for spec in MATERIAL_SPECS[job.type]
        if spec.name in flat
    }


def with_material_values(job: Job, values: Values) -> Job:
    """Replace in a job the values that depend on the material.

    Args:
        job: Source job.
        values: Values of the material; missing ones do not change.

    Returns:
        New job with the same identity and the same drawing options.
    """
    data = job.to_dict()
    for spec in MATERIAL_SPECS[job.type]:
        if spec.name in values:
            target = data if spec.storage == "job" else data["params"]
            target[spec.name] = values[spec.name]
    return Job.from_dict(data)


@dataclass(slots=True)
class Library:
    """Machines, and the settings tested on each of them.

    Attributes:
        machines: Known characteristics of each machine.
        entries: Values of each configuration.
    """

    machines: Dict[MachineId, Values] = field(default_factory=dict)
    entries: Dict[EntryKey, Values] = field(default_factory=dict)

    def find_machine(self, manufacturer: str, model: str) -> MachineId:
        """Find a machine whatever the case of its name.

        Args:
            manufacturer: Name typed by the user.
            model: Model typed by the user.

        Returns:
            Name used in the library, or the typed one for a new machine.
        """
        typed = MachineId(manufacturer.strip(), model.strip())
        wanted = tuple(part.casefold() for part in typed)
        for machine in self.machines:
            if tuple(part.casefold() for part in machine) == wanted:
                return machine
        return typed

    def materials(self, machine: MachineId) -> List[str]:
        """List the materials of a machine by name.

        Args:
            machine: Machine.

        Returns:
            Sorted names.
        """
        names = {key.material for key in self.entries if key.machine == machine}
        return sorted(names, key=str.casefold)

    def put(self, key: EntryKey, values: Values) -> None:
        """Add or replace a configuration.

        Args:
            key: Place of the configuration.
            values: Values to store.
        """
        self.machines.setdefault(key.machine, {})
        self.entries[key] = values

    def store_jobs(self, machine: MachineId, material: str, jobs: List[Job]) -> None:
        """Save the jobs of a layer as one material.

        Args:
            machine: Machine the settings were tested on.
            material: Name of the material.
            jobs: Jobs to save; the first one of each type is used.
        """
        for job in reversed(jobs):
            self.put(EntryKey(machine, material, job.type), material_values(job))

    def apply(self, machine: MachineId, material: str, jobs: List[Job]) -> List[Job]:
        """Give each job the settings of a material for its type.

        Args:
            machine: Machine in use.
            material: Name of the material.
            jobs: Jobs of a layer.

        Returns:
            New list. Jobs whose type is missing are unchanged.
        """
        return [
            with_material_values(
                job, self.entries.get(EntryKey(machine, material, job.type), {})
            )
            for job in jobs
        ]

    def remove_material(self, machine: MachineId, material: str) -> None:
        """Remove every configuration of a material on a machine.

        Args:
            machine: Machine.
            material: Name of the material.
        """
        for key in list(self.entries):
            if (key.machine, key.material) == (machine, material):
                del self.entries[key]

    def set_machine(self, machine: MachineId, values: Values) -> None:
        """Record a machine, and give it the materials that had none.

        Args:
            machine: Machine chosen in the settings.
            values: Its characteristics.
        """
        self.machines[machine] = values
        nobody = MachineId()
        for key in [key for key in self.entries if key.machine == nobody]:
            target = key._replace(machine=machine)
            if target not in self.entries:
                self.entries[target] = self.entries.pop(key)
        if not self.materials(nobody):
            self.machines.pop(nobody, None)
