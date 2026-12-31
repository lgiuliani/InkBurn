"""Tests for the measuring tool."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from tools import benchmark


def test_drawings_are_the_same_at_each_run(tmp_path: Path) -> None:
    """Measures made on different days can be compared."""
    for name in ("contours-1000", "jobs-3", "fill"):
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


def test_export_is_measured(monkeypatch: pytest.MonkeyPatch) -> None:
    """The drawing is exported once, without Inkscape here."""
    exporter, writer = benchmark.export_layers.ExportGCode, benchmark.generator.GCodeGenerator
    # These are replaced by the tool in its own process: put them back afterwards.
    monkeypatch.setattr(benchmark.export_layers, "load_machine_settings", None)
    monkeypatch.setattr(writer, "add_segment", writer.add_segment)
    monkeypatch.setattr(benchmark, "_watch_export", lambda timer: None)
    monkeypatch.setattr(exporter, "preprocess", lambda self: None)
    draw = lambda folder: benchmark._contours(8, [benchmark._cut()], folder)
    small = {"small": benchmark.Scenario("8 contours", draw)}
    monkeypatch.setattr(benchmark, "_scenarios", lambda: small)
    result = benchmark.measure("small")
    assert (result.name, result.error, result.segments) == ("small", "", 8)
    assert result.moves > 8 and result.digest
