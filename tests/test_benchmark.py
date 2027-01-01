"""Tests for the measuring tool."""

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from tools import benchmark


def test_drawings_are_the_same_at_each_run(tmp_path: Path) -> None:
    """Measures made on different days can be compared."""
    for name in ("contours-1000", "jobs-3", "jobs-layers", "fill"):
        scenario = benchmark._scenarios()[name]
        assert scenario.draw(tmp_path) == scenario.draw(tmp_path)
    images = []
    for _ in range(2):
        benchmark._raster(50, [benchmark._engrave("none")], tmp_path)
        images.append((tmp_path / "photo.png").read_bytes())
    assert images[0] == images[1]


def test_time_of_a_step_leaves_out_the_steps_it_contains(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sum of the steps never exceeds the duration of the export."""
    clock = iter(range(100))
    monkeypatch.setattr(benchmark.time, "perf_counter", lambda: next(clock))

    class Steps:
        """Two functions, one calling the other."""

        def outer(self) -> str:
            """Call the inner one twice."""
            return self.inner() + self.inner()

        def inner(self) -> str:
            """Do nothing."""
            return "x"

    timer = benchmark.Timer()
    timer.watch(Steps, "outer", "outer")
    timer.watch(Steps, "inner", "inner")
    assert Steps().outer() == "xx"
    assert timer.calls == {"outer": 1, "inner": 2}
    # The clock moves by one at each reading: 0 to 5 in all, twice 1 inside.
    assert timer.seconds == {"outer": 3, "inner": 2}


def test_steps_are_the_same_at_each_run() -> None:
    """The digest of a step only depends on the code that it measures."""
    results = [benchmark._measure_step("order-1000", False) for _ in range(2)]
    assert results[0].digest == results[1].digest
    assert results[0].segments == 1000
    assert not set(benchmark._steps()) & set(benchmark._scenarios())


@pytest.fixture
def no_inkscape(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measure here without Inkscape, and put back what the tool replaces."""
    exporter, writer = benchmark.export_layers.ExportGCode, benchmark.generator.GCodeGenerator
    monkeypatch.setattr(benchmark.export_layers, "load_machine_settings", None)
    monkeypatch.setattr(writer, "add_segment", writer.add_segment)
    monkeypatch.setattr(benchmark, "_watch_export", lambda timer: None)
    monkeypatch.setattr(exporter, "preprocess", lambda self: None)


def _measure(
    monkeypatch: pytest.MonkeyPatch, draw: Callable[[Path], str]
) -> benchmark.Result:
    """Measure one small drawing."""
    small = {"small": benchmark.Scenario("small", draw)}
    monkeypatch.setattr(benchmark, "_scenarios", lambda: small)
    return benchmark.measure("small")


def test_export_is_measured(monkeypatch: pytest.MonkeyPatch, no_inkscape: None) -> None:
    """The drawing is exported once."""
    result = _measure(
        monkeypatch, lambda folder: benchmark._contours(8, [benchmark._cut()], folder)
    )
    assert (result.name, result.error, result.segments) == ("small", "", 8)
    assert result.moves > 8 and result.digest


def test_image_is_measured(monkeypatch: pytest.MonkeyPatch, no_inkscape: None) -> None:
    """The lines of an image have no length: they are made while they are written."""
    job = benchmark._engrave("none")
    result = _measure(
        monkeypatch, lambda folder: benchmark._raster(100, [job], folder, benchmark._logo)
    )
    assert result.error == ""
    # White lines are skipped; the others hold few points, unlike a photo.
    assert 40 < result.segments < 100
    assert result.points < 10 * result.segments


def test_every_job_of_every_layer_is_measured(
    monkeypatch: pytest.MonkeyPatch, no_inkscape: None, tmp_path: Path
) -> None:
    """Four layers, eight jobs, and the cuts at the end."""
    kinds: list[str] = []
    writer = benchmark.generator.GCodeGenerator
    original = writer.add_job

    def add_job(self: object, segments: object, job: Any, *args: Any) -> None:
        """Note the type of the job."""
        kinds.append(str(job.type.value))
        original(self, segments, job, *args)

    monkeypatch.setattr(writer, "add_job", add_job)
    result = _measure(monkeypatch, lambda folder: benchmark._layers(8, folder))
    assert result.error == ""
    assert len(kinds) == 8
    assert kinds[-4:] == ["cut"] * 4 and "cut" not in kinds[:-4]
