"""Tests for the explanations of the job parameters."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib.util
from pathlib import Path

from models.job import JOB_PARAM_SPECS

# Loaded by path: the config_core package needs GTK.
_FILE = Path(__file__).parent.parent / "config_core" / "job_help.py"
_SPEC = importlib.util.spec_from_file_location("job_help", _FILE)
assert _SPEC is not None and _SPEC.loader is not None
job_help_module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(job_help_module)


def test_every_parameter_is_explained() -> None:
    """A new parameter must come with its explanation."""
    for job_type, specs in JOB_PARAM_SPECS.items():
        for name in ("laser_mode", "air_assist", *(spec.name for spec in specs)):
            assert job_help_module.job_help(job_type, name)
