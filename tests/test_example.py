"""The example supplied must show every active job it describes."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path

import inkex
import pytest

from models.job import JobType
from persistence.svg_io import load_layers
from svg_layers import iter_visible_shapes
from svg_style import has_visible_fill

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_fill_jobs_have_something_to_engrave() -> None:
    """A fill job skips the shapes that have no fill color."""
    svg = inkex.load_svg(str(EXAMPLES / "example.svg")).getroot()
    filled = [
        layer.layer_id
        for layer in load_layers(svg)[0]
        if any(job.active and job.type is JobType.FILL for job in layer.jobs)
    ]
    assert filled == ["layer2"]
    assert all(map(has_visible_fill, iter_visible_shapes(svg.getElementById("layer2"))))


@pytest.mark.parametrize("name", ["example.nc", "expected_output.nc"])
def test_gcode_supplied_has_the_active_jobs(name: str) -> None:
    """The files follow the drawing: fill before cut, no hidden layer."""
    lines = (EXAMPLES / name).read_text(encoding="ascii").splitlines()
    jobs = [line.split()[2] for line in lines if line.startswith("; Job:")]
    assert jobs == ["cut", "fill", "cut", "cut"]
    assert not any("Hidden" in line for line in lines)
