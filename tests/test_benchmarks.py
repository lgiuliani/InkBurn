"""The benchmarks must keep working, and always measure the same work."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path

import pytest

from benchmarks.drawings import SCENARIOS, contours
from benchmarks.probe import TARGETS
from benchmarks.run import measure, summary_table


@pytest.mark.parametrize("name", ["contours_1000", "raster_1000_logo", "vertices_10000"])
def test_drawings_never_change(name: str) -> None:
    """Two drawings of the same scenario are identical."""
    assert SCENARIOS[name].build() == SCENARIOS[name].build()


def test_number_of_contours() -> None:
    """The frame is one of the contours asked for."""
    assert contours(1_000).count("<path ") == 1_000


def test_scenario_is_measured(tmp_path: Path) -> None:
    """A real measure, in its own processes, with and without the timers."""
    result = measure("vertices_10000", tmp_path, repeats=1, preprocess=False)
    assert result["counts"]["segments"] == 1
    assert result["counts"]["points"] == 10_001
    names = {target.partition(":")[2] for target in TARGETS}
    assert {"find_containers", "flatten_path"} <= set(result["functions"]) <= names
    own = sum(timing["own"] for timing in result["functions"].values())
    assert 0 < own <= result["seconds_with_timers"]
    assert "| vertices_10000 |" in summary_table({"results": {"vertices_10000": result}})
