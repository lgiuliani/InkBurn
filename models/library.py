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
from translation import N_, _

Values = Dict[str, Any]
"""JSON-ready values by field name."""

_LINE_SEPARATOR = " | "
"""Shown between the lines of a G-code block in a table cell."""


class MachineId(NamedTuple):
    """Name of a machine; both parts are empty when none was chosen."""

    manufacturer: str = ""
    model: str = ""

    @property
    def label(self) -> str:
        """Name shown to the user."""
        return " ".join(filter(None, self)) or _("(no machine)")


class EntryKey(NamedTuple):
    """Place of one configuration in the library."""

    machine: MachineId
    material: str
    job_type: JobType


class MaterialKey(NamedTuple):
    """A material on one machine, whatever the action."""

    machine: MachineId
    material: str


_MODE_SPEC = JobParamSpec(
    "laser_mode", N_("Laser mode"), str, 0, 0, 0,
    options=tuple((mode.value, mode.value) for mode in LaserMode),
)
_AIR_SPEC = JobParamSpec("air_assist", N_("Air assist"), bool, 0, 1, 1)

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
    JobParamSpec("module_power", N_("Module (W)"), float, 0, 1000, 0.5),
    JobParamSpec("max_power", N_("Max power (S)"), int, 1, 65535, 1),
    JobParamSpec("max_speed", N_("Max feed rate (mm/min)"), int, 1, 50000, 1),
    JobParamSpec("travel_speed", N_("Travel speed (mm/min)"), int, 100, 50000, 1),
    JobParamSpec("acceleration", N_("Acceleration (mm/s²)"), float, 0, 50000, 1),
    JobParamSpec("work_width", N_("Width (mm)"), float, 0, 5000, 1),
    JobParamSpec("work_height", N_("Height (mm)"), float, 0, 5000, 1),
    JobParamSpec("kerf_width", N_("Default kerf (mm)"), float, 0, 5, 0.01),
    JobParamSpec("laser_mode", "$32=1", bool, 0, 1, 1),
    JobParamSpec(
        "air_command", N_("Air command"), str, 0, 0, 0,
        options=(
            (AirCommand.M7.value, "M7"),
            (AirCommand.M8.value, "M8"),
            (AirCommand.NONE.value, N_("None")),
        ),
    ),
    JobParamSpec("scan_offsets", N_("Scan offsets"), str, 0, 0, 0),
    JobParamSpec("arcs", N_("Arcs"), bool, 0, 1, 1),
    JobParamSpec("start_gcode", N_("Start G-code"), str, 0, 0, 0),
    JobParamSpec("end_gcode", N_("End G-code"), str, 0, 0, 0),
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
        comments: Free text about a material, when there is one.
    """

    machines: Dict[MachineId, Values] = field(default_factory=dict)
    entries: Dict[EntryKey, Values] = field(default_factory=dict)
    comments: Dict[MaterialKey, str] = field(default_factory=dict)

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

    def comment(self, machine: MachineId, material: str) -> str:
        """Read the comment of a material.

        Args:
            machine: Machine.
            material: Name of the material.

        Returns:
            Comment, empty when there is none.
        """
        return self.comments.get(MaterialKey(machine, material), "")

    def set_comment(self, machine: MachineId, material: str, text: str) -> None:
        """Change the comment of a material; nothing is kept for an unknown one.

        Args:
            machine: Machine.
            material: Name of the material.
            text: New comment, empty to remove it.
        """
        key, text = MaterialKey(machine, material), text.strip()
        if text and material in self.materials(machine):
            self.comments[key] = text
        else:
            self.comments.pop(key, None)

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
        self.comments.pop(MaterialKey(machine, material), None)

    def remove_entry(self, key: EntryKey) -> None:
        """Remove one configuration, and the comment with the last one.

        Args:
            key: Configuration to remove.
        """
        del self.entries[key]
        if key.material not in self.materials(key.machine):
            self.comments.pop(MaterialKey(key.machine, key.material), None)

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
                comment = self.comments.get(MaterialKey(nobody, key.material))
                if comment:
                    self.comments.setdefault(
                        MaterialKey(machine, key.material), comment
                    )
        left = self.materials(nobody)
        self.comments = {
            key: text
            for key, text in self.comments.items()
            if key.machine != nobody or key.material in left
        }
        if not left:
            self.machines.pop(nobody, None)

    def remove_machine(self, machine: MachineId) -> None:
        """Remove a machine and everything tested on it.

        Args:
            machine: Machine to remove.
        """
        for material in self.materials(machine):
            self.remove_material(machine, material)
        self.machines.pop(machine, None)

    def rename_machine(self, old: MachineId, new: MachineId) -> bool:
        """Rename a machine, keeping its materials.

        Args:
            old: Current name.
            new: New name.

        Returns:
            False when the name is empty or already used.
        """
        found = self.find_machine(*new)
        if new == MachineId() or (found in self.machines and found != old):
            return False
        self.machines = {
            new if machine == old else machine: values
            for machine, values in self.machines.items()
        }
        self.entries = {
            key._replace(machine=new) if key.machine == old else key: values
            for key, values in self.entries.items()
        }
        self.comments = {
            key._replace(machine=new) if key.machine == old else key: text
            for key, text in self.comments.items()
        }
        return True

    def rename_material(self, machine: MachineId, old: str, new: str) -> bool:
        """Rename a material on one machine.

        Args:
            machine: Machine.
            old: Current name.
            new: New name.

        Returns:
            False when the name is empty or already used.
        """
        if not new or new in self.materials(machine):
            return False
        self.entries = {
            key._replace(material=new)
            if (key.machine, key.material) == (machine, old)
            else key: values
            for key, values in self.entries.items()
        }
        comment = self.comments.pop(MaterialKey(machine, old), "")
        self.set_comment(machine, new, comment)
        return True

    def copy_material(self, source: MachineId, material: str, target: MachineId) -> int:
        """Copy a material to another machine, as a starting point for tests.

        Powers keep the same percentage when both machines have a known
        maximum. Configurations and comment of the target are never replaced.

        Args:
            source: Machine to copy from.
            material: Name of the material.
            target: Machine to copy to.

        Returns:
            Number of configurations copied.
        """
        source_max = self.machines[source].get("max_power")
        target_max = self.machines[target].get("max_power")
        ratio = target_max / source_max if source_max and target_max else 1.0
        copied = 0
        for job_type in JobType:
            values = self.entries.get(EntryKey(source, material, job_type))
            key = EntryKey(target, material, job_type)
            if values is None or key in self.entries:
                continue
            powers: Values = {
                name: float(round(values[name] * ratio))
                for name in ("power_max", "power_min")
                if name in values
            }
            self.put(key, {**values, **powers})
            copied += 1
        if not self.comment(target, material):
            self.set_comment(target, material, self.comment(source, material))
        return copied


def value_choices(spec: JobParamSpec) -> List[Tuple[Any, str]]:
    """List the values of a field that is picked rather than typed.

    Args:
        spec: Field.

    Returns:
        Value and translated text of each choice, empty for a typed field.
    """
    if spec.value_type is bool:
        return [(True, _("yes")), (False, _("no"))]
    return [(value, _(label)) for value, label in spec.options]


def format_value(spec: JobParamSpec, value: Any) -> str:
    """Write a value for a table cell.

    Args:
        spec: Field.
        value: Its value, or None when unknown.

    Returns:
        Text, empty for an unknown value.
    """
    if value is None:
        return ""
    choices = value_choices(spec)
    if choices:
        return dict(choices)[value]
    if spec.value_type is str:
        return _LINE_SEPARATOR.join(value.splitlines())
    return f"{value:g}"


def parse_value(spec: JobParamSpec, text: str) -> Any:
    """Read a value typed in a table cell. Decimal commas are accepted.

    Args:
        spec: Field without choices.
        text: Typed text.

    Returns:
        Value, or None for a blank text.

    Raises:
        ValueError: If the text is not a valid value for the field.
    """
    text = text.strip()
    if not text:
        return None
    if spec.value_type is str:
        if spec.name == "scan_offsets":
            return format_scan_offsets(parse_scan_offsets(text))
        return "\n".join(line.strip() for line in text.split(_LINE_SEPARATOR.strip()))
    try:
        number = float(text.replace(",", "."))
    except ValueError as exc:
        raise ValueError(_("expected a number")) from exc
    if not spec.min_v <= number <= spec.max_v:
        raise ValueError(
            _("expected {lowest} to {highest}").format(
                lowest=f"{spec.min_v:g}", highest=f"{spec.max_v:g}"
            )
        )
    if spec.value_type is int:
        if number != int(number):
            raise ValueError(_("expected a whole number"))
        return int(number)
    return number
