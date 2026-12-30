"""Tests for contour jobs, which mark lines without cutting."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest

import export_layers
from export_layers import ExportGCode
from geometry import offset as offset_module
from models.job import Job, JobType, LaserMode
from models.library import Library, MachineId
from models.machine import MachineSettings, Origin

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="100mm" viewBox="0 0 100 100">
  <g inkscape:groupmode="layer" id="L" {jobs}>
  <path id="p" style="fill:none;stroke:#000" d="M 10 50 H 50 V 90 H 10 Z"/></g></svg>"""
CUT = '{"id":"c","type":"cut","power_max":900,"params":{"kerf":false}}'
MARK = '{"id":"m","type":"contour","power_max":200,"laser_mode":"M4","offset":3}'


def _export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *jobs: str, **settings: object
) -> list[str]:
    """Export a square; any call to Inkscape for an offset fails the test."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        """Contours are never offset."""
        raise AssertionError("no offset expected")

    monkeypatch.setattr(offset_module, "inkscape", refuse)
    monkeypatch.setattr(export_layers, "debug_output", lambda *_: None)
    exporter = ExportGCode()
    exporter._settings = MachineSettings(**settings)
    attributes = " ".join(f"data-job-{i}='{job}'" for i, job in enumerate(jobs))
    exporter.document = inkex.load_svg(SVG.format(jobs=attributes).encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    return (tmp_path / "d.nc").read_text(encoding="utf-8").splitlines()


def test_contour_stays_on_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The kerf and an offset left in the job are ignored."""
    blocks = _export(tmp_path, monkeypatch, MARK, kerf_width=0.2)
    start = blocks.index("M4S0")
    assert blocks[start - 1:start + 5] == [
        "G0X10Y10", "M4S0", "G1Y50F800S200", "X50", "Y10", "X10",
    ]


@pytest.mark.parametrize(("cut_last", "order"), [(True, "mc"), (False, "cm")])
def test_contours_run_with_the_engravings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut_last: bool, order: str
) -> None:
    """Only cuts wait for the end."""
    blocks = _export(tmp_path, monkeypatch, CUT, MARK, cut_last=cut_last)
    ids = [block[-2] for block in blocks if block.startswith("; Job")]
    assert "".join(ids) == order


def test_contour_counts_for_the_drawing_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shapes without fill are part of the drawing."""
    blocks = _export(tmp_path, monkeypatch, MARK, origin=Origin.DRAWING_CORNER)
    assert "G0X0Y0" in blocks


def test_material_keeps_cut_and_contour_apart() -> None:
    """Both can be used in the same layer with their own settings."""
    cut, mark = Job.create_default(JobType.CUT), Job.create_default(JobType.CONTOUR)
    assert mark.laser_mode is LaserMode.M4
    cut.power_max, mark.power_max = 900.0, 200.0
    library = Library()
    library.store_jobs(MachineId(), "m", [cut, mark])
    fresh = [Job.create_default(JobType.CONTOUR), Job.create_default(JobType.CUT)]
    applied = library.apply(MachineId(), "m", fresh)
    assert [job.power_max for job in applied] == [200, 900]


def test_round_trip_and_summary() -> None:
    """The new type survives the SVG attributes."""
    job = Job.create_default(JobType.CONTOUR)
    assert Job.from_json(job.to_json()) == job
    assert "S600 F800" in job.get_summary()
