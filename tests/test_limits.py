"""Tests for the comparison of jobs with the limits of the machine."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.job import Job, JobType
from models.limits import exceeded_limits, job_warnings
from models.machine import MachineSettings


def test_fields_above_the_limits() -> None:
    """A value equal to the limit is accepted; unknown limits are ignored."""
    values = {"speed": 7000.0, "power_max": 1000.0, "power_min": 0.0}
    machine = {"max_speed": 6000, "max_power": 1000}
    assert list(exceeded_limits(values, machine)) == ["speed"]
    assert exceeded_limits(values, {}) == {}


def test_only_active_jobs_are_checked() -> None:
    """The message names the job and both values."""
    job = Job.create_default(JobType.FILL)
    job.power_max = 600.0
    settings = MachineSettings(max_power=255)
    (message,) = job_warnings([job], settings)
    assert message == "Fill: power 600 is above the machine limit 255"
    job.active = False
    assert job_warnings([job], settings) == []


def test_export_warns_and_clamps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The user is told, once, that the limit replaces the value."""
    svg = b"""<svg xmlns="http://www.w3.org/2000/svg"
      xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
      width="100mm" height="100mm" viewBox="0 0 100 100">
      <g inkscape:groupmode="layer" id="L" inkscape:label="Part"
       data-job-0='{"type":"contour","speed":9000,"passes":2}'>
      <path d="M 10 50 H 50"/></g></svg>"""
    messages: list[str] = []
    monkeypatch.setattr(
        export_layers, "debug_output", lambda _s, text, _level: messages.append(text)
    )
    exporter = ExportGCode()
    exporter._settings = MachineSettings()
    exporter.document = inkex.load_svg(svg)
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    assert [m for m in messages if "limit" in m] == [
        "Layer 'Part': Contour: feed rate 9000 is above the machine limit 6000, "
        "which is used instead."
    ]
    assert "F6000" in (tmp_path / "d.nc").read_text(encoding="utf-8")
