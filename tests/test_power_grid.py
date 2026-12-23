"""Tests for the power / speed test grid."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest

import power_grid
from geometry.units import document_to_machine
from models.job import JobType, LaserMode
from models.machine import MachineSettings
from persistence.svg_io import load_layers
from power_grid import PowerSpeedGrid, spread

PAGE = """<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="200mm"
  viewBox="0 0 {vw} 400"/>"""


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str, width: int = 200
) -> inkex.SvgDocumentElement:
    """Run the extension on an empty page and return the document."""
    monkeypatch.setattr(
        power_grid, "load_machine_settings", lambda: MachineSettings()
    )
    source, target = tmp_path / "in.svg", tmp_path / "out.svg"
    source.write_text(PAGE.format(w=width, vw=2 * width), encoding="utf-8")
    PowerSpeedGrid().run([*args, f"--output={target}", str(source)])
    return inkex.load_svg(target.read_bytes()).getroot()


def test_spread() -> None:
    """Both bounds are included; a single step uses the highest value."""
    assert spread(200, 1000, 5) == [200, 400, 600, 800, 1000]
    assert spread(200, 1000, 1) == [1000]


def test_grid_layers_and_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One layer per pair, labels first, then rising powers."""
    svg = _run(
        tmp_path, monkeypatch, "--power_steps=2", "--speed_steps=3", "--passes=2"
    )
    layers = [layer for layer in load_layers(svg)[0] if layer.jobs]
    assert len({layer.layer_id for layer in layers}) == 7
    assert layers[0].label == "Labels"
    jobs = [layer.jobs[0] for layer in layers[1:]]
    assert [job.power_max for job in jobs] == [200] * 3 + [1000] * 3
    assert {job.speed for job in jobs} == {1000, 3000, 5000}
    assert {job.type for job in jobs} == {JobType.FILL}
    assert {job.laser_mode for job in jobs} == {LaserMode.M4}
    assert {job.passes for job in jobs} == {2}


def test_squares_have_the_requested_size_in_mm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The size holds on a page whose user unit is half a millimetre."""
    svg = _run(
        tmp_path, monkeypatch, "--power_steps=1", "--speed_steps=1", "--cell=8"
    )
    (square,) = svg.xpath("//svg:rect")
    transform = document_to_machine(svg) @ square.composed_transform()
    box = square.path.transform(transform).bounding_box()
    assert (box.width, box.height) == pytest.approx((8, 8))
    assert (box.left, box.bottom) == pytest.approx((24, 176))


@pytest.mark.parametrize(
    "option", ["--power_max=1001", "--speed_max=6001", "--power_min=1000"]
)
def test_refused_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, option: str
) -> None:
    """Values that would be clamped, or a reversed range, stop the command."""
    extra = "--power_max=500" if option == "--power_min=1000" else "--passes=1"
    monkeypatch.setattr(inkex.utils, "errormsg", lambda *_: None)
    with pytest.raises((inkex.AbortExtension, SystemExit)):
        _run(tmp_path, monkeypatch, option, extra)


def test_page_too_small_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The grid is still drawn, with a message."""
    _run(tmp_path, monkeypatch, width=50)
    assert "leaves the page" in capsys.readouterr().err
