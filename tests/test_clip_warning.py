"""Tests for the warning about ignored clips and masks."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from models.job import Job, JobType
from models.layer import Layer
from models.machine import DebugLevel, MachineSettings
from models.path import OptimizationMetrics

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape">
  <style>.clipped {{ clip-path: url(#c) }}</style>
  <defs><clipPath id="c"><path d="M 0 0 H 5 V 5 Z"/></clipPath></defs>
  <g inkscape:groupmode="layer" id="L" inkscape:label="Work">{content}</g>
</svg>"""
RECT = '<rect id="{id}" width="9" height="9" {attrs}/>'


@pytest.fixture()
def warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect the warnings shown to the Inkscape user."""
    messages: list[str] = []

    def record(_settings: MachineSettings, message: str, level: DebugLevel) -> None:
        """Keep warnings that mention a clip or a mask."""
        if level is DebugLevel.WARNING and ("clip" in message or "mask" in message):
            messages.append(message)

    monkeypatch.setattr(export_layers, "debug_output", record)
    return messages


def _export(content: str, *job_types: JobType) -> None:
    """Run jobs on a layer holding the given SVG content."""
    svg = inkex.load_svg(SVG.format(content=content).encode()).getroot()
    exporter = ExportGCode()
    exporter.tempdir = ""
    exporter.options.input_file = None
    layer = Layer("L", "Work", jobs=[Job.create_default(t) for t in job_types])
    exporter._export_layers([(layer, svg.getElementById("L"))], OptimizationMetrics())


@pytest.mark.parametrize(
    ("attrs", "kind"),
    [
        ('clip-path="url(#c)"', "clip"),
        ('style="clip-path:url(#c)"', "clip"),
        ('class="clipped"', "clip"),
        ('mask="url(#m)"', "mask"),
    ],
)
def test_clipped_shape_is_named(warnings: list[str], attrs: str, kind: str) -> None:
    """A clip or mask is found in attributes, inline style and CSS."""
    _export(RECT.format(id="r1", attrs=attrs), JobType.CUT)
    (message,) = warnings
    assert "r1" in message
    assert kind in message


def test_label_is_preferred_to_id(warnings: list[str]) -> None:
    """The name shown in the Objects panel is used when there is one."""
    attrs = 'inkscape:label="Logo" clip-path="url(#c)"'
    _export(RECT.format(id="r1", attrs=attrs), JobType.CUT)
    assert "Logo" in warnings[0]


def test_clip_on_parent_group(warnings: list[str]) -> None:
    """A clip on an ancestor names the group and every shape inside."""
    shapes = RECT.format(id="r1", attrs="") + RECT.format(id="r2", attrs="")
    _export(f'<g id="outer" clip-path="url(#c)"><g>{shapes}</g></g>', JobType.CUT)
    (message,) = warnings
    assert all(name in message for name in ("outer", "r1", "r2"))


def test_clipped_image(warnings: list[str]) -> None:
    """A masked image is reported by a raster job."""
    _export('<image id="photo" width="0" height="0" mask="url(#m)"/>', JobType.RASTER)
    (message,) = warnings
    assert "photo" in message


def test_warned_once_for_several_jobs(warnings: list[str]) -> None:
    """Fill then cut on the same shape gives one warning."""
    _export(
        RECT.format(id="r1", attrs='clip-path="url(#c)"'), JobType.FILL, JobType.CUT
    )
    assert len(warnings) == 1


@pytest.mark.parametrize(
    ("attrs", "job_type"),
    [
        ("", JobType.CUT),
        ('clip-path="none"', JobType.CUT),
        ('clip-path="url(#c)"', JobType.RASTER),
        ('clip-path="url(#c)" style="fill:none"', JobType.FILL),
        ('clip-path="url(#c)" style="display:none"', JobType.CUT),
    ],
)
def test_no_warning_when_nothing_is_clipped(
    warnings: list[str], attrs: str, job_type: JobType
) -> None:
    """Unclipped objects and objects the job skips stay silent."""
    _export(RECT.format(id="r1", attrs=attrs), job_type)
    assert warnings == []
