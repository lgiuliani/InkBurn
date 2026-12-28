"""Tests for the power / speed test grid."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dataclasses import replace

import inkex
import pytest

from geometry.units import document_to_machine
from models.grid import Axis, GridPlan, default_axis, grid_settings
from models.job import Job, JobType
from models.machine import MachineSettings
from persistence.svg_io import load_layers
from svg_grid import draw_grid, grid_size

_PAGE = """<svg xmlns="http://www.w3.org/2000/svg" width="200mm" height="200mm"
  viewBox="0 0 400 400"/>"""
_PLAN = GridPlan(
    material="",
    job=Job.create_default(JobType.FILL),
    columns=Axis("power_max", 200, 1000, 2),
    rows=Axis("speed", 1000, 5000, 3),
    cell=8,
    gap=3,
    label_job=Job.create_default(JobType.CONTOUR),
)


def _draw(plan: GridPlan) -> inkex.SvgDocumentElement:
    """Draw a grid on a page whose user unit is half a millimetre."""
    svg = inkex.load_svg(_PAGE).getroot()
    draw_grid(svg, plan)
    return svg


def test_axis_values() -> None:
    """Both bounds are included; a single step uses the highest value."""
    assert Axis("power_max", 200, 1000, 5).values() == [200, 400, 600, 800, 1000]
    assert Axis("power_max", 200, 1000, 1).values() == [1000]


def test_axis_never_repeats_a_value() -> None:
    """A range too short for the number of steps gives fewer squares."""
    assert Axis("power_max", 1, 3, 5).values() == [1, 2, 3]


@pytest.mark.parametrize(
    ("name", "known", "expected"),
    [
        ("power_max", 500, (300, 700)),
        ("power_max", 1000, (600, 1000)),
        ("speed", 150, (90, 210)),
        ("speed", 6000, (3600, 6000)),
        ("speed", None, (1000, 5000)),
        ("power_max", None, (200, 1000)),
        ("passes", 1, (1, 3)),
        ("passes", 10, (6, 14)),
        ("spacing", 0.125, (0.075, 0.175)),
    ],
)
def test_default_range(
    name: str, known: float | None, expected: tuple[float, float]
) -> None:
    """The range surrounds the known value and respects the machine."""
    axis = default_axis(name, MachineSettings(), known)
    assert (axis.lowest, axis.highest) == expected


def test_grid_layers_and_jobs() -> None:
    """One layer per pair, labels first, then from the lightest square."""
    layers = [layer for layer in load_layers(_draw(_PLAN))[0] if layer.jobs]
    assert len({layer.layer_id for layer in layers}) == 7
    assert layers[0].label == "Labels"
    assert layers[1].label == "S200 F5000"
    jobs = [layer.jobs[0] for layer in layers[1:]]
    assert [job.power_max for job in jobs] == [200] * 3 + [1000] * 3
    assert [job.speed for job in jobs] == [5000, 3000, 1000] * 2
    assert {job.type for job in jobs} == {JobType.FILL}
    assert len({job.id for job in jobs}) == 6


def test_squares_keep_the_other_settings() -> None:
    """Air, passes and spacing are those of the plan, the angle is flat."""
    job = replace(Job.create_default(JobType.FILL), air_assist=False, passes=2)
    job.params["spacing"] = 0.125
    square = replace(_PLAN, job=job).job_at(300, 2000)
    assert (square.air_assist, square.passes) == (False, 2)
    assert (square.params["spacing"], square.params["angle"]) == (0.125, 0)


def test_cut_squares_have_no_kerf_compensation() -> None:
    """The squares are cut at their drawn size."""
    plan = replace(_PLAN, job=Job.create_default(JobType.CUT))
    assert plan.job_at(300, 2000).params["kerf"] is False


@pytest.mark.parametrize("material", ["MDF 3 mm", ""])
def test_squares_carry_the_material(material: str) -> None:
    """The best square can then be saved as this material."""
    layers = load_layers(_draw(replace(_PLAN, material=material)))[0]
    squares = [layer for layer in layers if layer.label.startswith("S")]
    assert {layer.material for layer in squares} == {material}


def test_squares_have_the_requested_size_in_mm() -> None:
    """The size does not depend on the user unit of the page."""
    one = Axis("power_max", 500, 500, 1)
    plan = replace(_PLAN, columns=one, rows=Axis("speed", 1000, 1000, 1))
    svg = _draw(plan)
    (square,) = svg.xpath("//svg:rect")
    transform = document_to_machine(svg) @ square.composed_transform()
    box = square.path.transform(transform).bounding_box()
    assert (box.width, box.height) == pytest.approx((8, 8))
    assert (box.left, box.bottom) == pytest.approx((24, 176))
    assert grid_size(plan) == pytest.approx((box.right, 200 - box.top))


def test_passes_are_whole_and_not_repeated() -> None:
    """A short range has one step per pass."""
    assert default_axis("passes", MachineSettings(), 1).values() == [1, 2, 3]


def test_spacing_is_only_for_engraving() -> None:
    """The other types have no lines to space."""
    names = {t: [s.name for s in grid_settings(t)] for t in (JobType.FILL, JobType.CUT)}
    assert names[JobType.FILL] == ["power_max", "speed", "passes", "spacing"]
    assert names[JobType.CUT] == ["power_max", "speed", "passes"]


def test_other_axes() -> None:
    """Fewer passes and wider lines burn less, so they run first."""
    plan = replace(
        _PLAN, columns=Axis("spacing", 0.1, 0.2, 2), rows=Axis("passes", 1, 2, 2)
    )
    layers = [layer for layer in load_layers(_draw(plan))[0] if layer.jobs][1:]
    assert [layer.label for layer in layers] == [
        "0.2 mm x1", "0.2 mm x2", "0.1 mm x1", "0.1 mm x2",
    ]
    jobs = [layer.jobs[0] for layer in layers]
    assert [job.params["spacing"] for job in jobs] == [0.2, 0.2, 0.1, 0.1]
    assert [job.passes for job in jobs] == [1, 2, 1, 2]


def test_title_tells_the_shared_settings() -> None:
    """The settings of the axes are not repeated."""
    plan = replace(_PLAN, material="MDF 3 mm")
    assert plan.title() == ["MDF 3 mm", "Fill x1 0.5 mm M4 air"]
    texts = [text.text for text in _draw(plan).xpath("//svg:text")]
    assert texts[:2] == ["Fill x1 0.5 mm M4 air", "MDF 3 mm"]
    job = replace(Job.create_default(JobType.CUT), air_assist=False)
    assert replace(_PLAN, job=job).title() == ["Cut x1 M3"]


def test_labels_are_optional() -> None:
    """Without labels, only the squares are drawn."""
    svg = _draw(replace(_PLAN, label_job=None))
    assert not svg.xpath("//svg:text")
    assert len([layer for layer in load_layers(svg)[0] if layer.jobs]) == 6
