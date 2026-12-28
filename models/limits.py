"""Comparison of job settings with the limits of a machine."""

from typing import Any, Dict, List, Mapping

from models.job import Job, job_type_label
from models.library import machine_values, material_values
from models.machine import MachineSettings
from translation import N_, _

_LIMITS = {
    "speed": ("max_speed", N_("feed rate")),
    "power_max": ("max_power", N_("power")),
    "power_min": ("max_power", N_("power min")),
}


def exceeded_limits(
    values: Mapping[str, Any], machine: Mapping[str, Any]
) -> Dict[str, str]:
    """Find the settings that a machine cannot reach.

    Args:
        values: Job settings by field name.
        machine: Known characteristics of the machine.

    Returns:
        Message for each field above its limit.
    """
    return {
        name: _("{setting} {value} is above the machine limit {limit}").format(
            setting=_(label), value=f"{values[name]:g}", limit=f"{machine[limit]:g}"
        )
        for name, (limit, label) in _LIMITS.items()
        if name in values and limit in machine and values[name] > machine[limit]
    }


def job_warnings(jobs: List[Job], settings: MachineSettings) -> List[str]:
    """Describe the active jobs that go over the limits of the machine.

    Args:
        jobs: Jobs of a layer.
        settings: Machine in use.

    Returns:
        One message per problem.
    """
    machine = machine_values(settings)
    return [
        _("{type}: {message}").format(type=job_type_label(job.type), message=message)
        for job in jobs
        if job.active
        for message in exceeded_limits(material_values(job), machine).values()
    ]
