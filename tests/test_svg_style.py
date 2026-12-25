"""Tests for the mapping of colors to the power range of a job."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.transforms import Vector2d

from models.job import Job, JobType
from svg_style import read_fill


def _power(fill: str, x: float = 0.0, defs: str = "") -> float:
    """Power of a shape filling a 10 x 10 box, with a range of 100 to 900."""
    text = (
        f'<svg xmlns="http://www.w3.org/2000/svg"><defs>{defs}</defs>'
        f'<path id="p" style="fill:{fill}"/></svg>'
    )
    shape = inkex.load_svg(text.encode()).getroot().getElementById("p")
    job = Job.create_default(JobType.FILL)
    job.power_min, job.power_max = 100.0, 900.0
    return read_fill(shape, (0.0, 0.0, 10.0, 10.0)).power(job, Vector2d(x, 10))


@pytest.mark.parametrize(
    ("color", "expected"),
    [("#000000", 900.0), ("#ffffff", 100.0), ("white", 100.0), ("black", 900.0)],
)
def test_black_is_the_highest_power_and_white_the_lowest(
    color: str, expected: float
) -> None:
    """The range of the job is fully used."""
    assert _power(color) == pytest.approx(expected)


def test_mid_fill_uses_intermediate_power() -> None:
    """Intermediate luminance maps inside the power range."""
    assert _power("rgb(128,128,128)") == pytest.approx(100 + 800 * 127 / 255)


def test_linear_gradient_samples_at_point() -> None:
    """Gradient fill power depends on the location."""
    defs = (
        '<linearGradient id="grad"><stop offset="0%" style="stop-color:#000"/>'
        '<stop offset="100%" style="stop-color:#fff"/></linearGradient>'
    )
    powers = [_power("url(#grad)", x, defs) for x in (0.0, 5.0, 10.0)]
    assert powers == pytest.approx([900.0, 500.0, 100.0])
