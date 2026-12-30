"""Timers placed around the functions of InkBurn while it runs.

The code of the extension is not changed: the functions are replaced in memory,
in the process of the benchmark only.
"""

import functools
import importlib
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from types import ModuleType
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent

TARGETS = (
    "export_layers:ExportGCode.preprocess",
    "export_layers:ExportGCode._origin",
    "export_layers:ExportGCode._warn_ignored_clips",
    "export_layers:ExportGCode._warn_unpainted",
    "export_layers:ExportGCode._cut_segments",
    "export_layers:ExportGCode._fill_segments",
    "export_layers:ExportGCode._raster_segments",
    "export_layers:ExportGCode._adjust_scan_lines",
    "export_prepare:compensate_cuts",
    "persistence.svg_io:load_layers",
    "svg_layers:iter_visible_shapes",
    "svg_layers:get_image_elements",
    "svg_layers:iter_clip_owners",
    "svg_style:is_painted",
    "svg_style:has_visible_fill",
    "svg_style:read_fill",
    "svg_style:polygons_svg_bbox",
    "svg_style:apply_fill_power_to_hatch",
    "geometry.extractor:PathExtractor.machine_path",
    "geometry.extractor:flatten_path",
    "geometry.tabs:add_tabs",
    "geometry.nesting:find_containers",
    "geometry.nesting:_area",
    "geometry.nesting:_compare_boxes",
    "geometry.nesting:_surrounds",
    "geometry.offset:offset_paths",
    "geometry.offset:has_uncut_part",
    "geometry.shared:merge_shared_lines",
    "geometry.optimizer:PathOptimizer.optimize",
    "geometry.optimizer:rotate_closed_loop",
    "geometry.nearest:NearestPoints.__init__",
    "geometry.nearest:NearestPoints.nearest",
    "geometry.hatching:generate_hatch_lines_for_polygons",
    "raster.source:open_bitmap",
    "raster.processor:_to_grayscale",
    "raster.processor:_render",
    "raster.processor:RasterProcessor._scan_lines",
    "raster.processor:_power_runs",
    "geometry.scanning:adjust_scan_line",
    "geometry.simplify:simplify_polyline",
    "gcode.generator:GCodeGenerator.add_job",
    "gcode.estimator:TimeEstimator._plan",
)
"""Functions measured, as ``module:name``. Those called for every point are left
out, because the timer would take longer than they do."""


@dataclass(slots=True)
class Timing:
    """Time spent in one function.

    Attributes:
        calls: Number of calls.
        total: Seconds from call to return.
        own: Same, without the other measured functions it calls.
    """

    calls: int = 0
    total: float = 0.0
    own: float = 0.0


class Probe:
    """Measures functions that call each other.

    Each thread has its own chain of calls. The times of threads that run
    together add up, so they can exceed the duration of the export.

    Attributes:
        timings: Result by function name.
    """

    def __init__(self) -> None:
        """Start without any measure."""
        self.timings: dict[str, Timing] = {}
        self._local = threading.local()

    def install(self) -> None:
        """Replace every target, wherever a module of InkBurn refers to it."""
        for target in TARGETS:
            module_name, _, path = target.partition(":")
            owner: Any = importlib.import_module(module_name)
            *parents, name = path.split(".")
            for parent in parents:
                owner = getattr(owner, parent)
            original = getattr(owner, name)
            timed = self._timed(path, original)
            setattr(owner, name, timed)
            if not parents:
                for module in _project_modules():
                    if getattr(module, name, None) is original:
                        setattr(module, name, timed)

    def _timed(self, name: str, function: Callable[..., Any]) -> Callable[..., Any]:
        """Wrap a function; ``Any`` because each target has its own signature."""
        timing = self.timings[name] = Timing()

        @functools.wraps(function)
        def call(*args: Any, **kwargs: Any) -> Any:
            """Run the function between two readings of the clock."""
            timing.calls += 1
            result = self._run(name, timing, lambda: function(*args, **kwargs))
            if isinstance(result, Iterator):
                return self._iterate(name, timing, result)
            return result

        return call

    def _iterate(
        self, name: str, timing: Timing, items: Iterator[Any]
    ) -> Iterator[Any]:
        """Measure a generator while it works, not while its user does."""
        end = object()
        while (item := self._run(name, timing, lambda: next(items, end))) is not end:
            yield item

    def _run(self, name: str, timing: Timing, work: Callable[[], Any]) -> Any:
        """Time some work, and take it away from the function that asked for it."""
        stack: list[tuple[str, list[float]]] = self._local.__dict__.setdefault(
            "stack", []
        )
        nested = any(other == name for other, _children in stack)
        children = [0.0]
        stack.append((name, children))
        start = perf_counter()
        try:
            return work()
        finally:
            elapsed = perf_counter() - start
            stack.pop()
            timing.own += elapsed - children[0]
            timing.total += 0.0 if nested else elapsed
            if stack:
                stack[-1][1][0] += elapsed


def _project_modules() -> list[ModuleType]:
    """List the loaded modules of InkBurn."""
    return [
        module
        for module in list(sys.modules.values())
        if Path(getattr(module, "__file__", None) or "/").is_relative_to(_ROOT)
    ]
