"""Measure the duration and the memory of exports on generated drawings.

Development tool. The drawings are the same at each run, and nothing of the
extension is changed: some functions are only timed. Each measure runs in its
own process. Run it with the Python that has ``inkex``:

    python tools/benchmark.py                        # every scenario
    python tools/benchmark.py contours-1000 raster-1000-photo
    python tools/benchmark.py --profile fill         # with the Python profiler
    python tools/benchmark.py --json results.json
    python tools/benchmark.py --repeat 3 nesting-10000 order-10000   # one step alone

The digest of the G-code tells whether a change of the code changed its result.
"""

import argparse
import cProfile
import hashlib
import io
import json
import logging
import math
import os
import platform
import pstats
import random
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import redirect_stderr
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import inkex
import numpy as np
from inkex.transforms import Vector2d
from PIL import Image

import export_layers
import export_prepare
import layer_shapes
from gcode import generator
from geometry import extractor
from geometry.nesting import find_containers
from geometry.optimizer import PathOptimizer
from models.machine import MachineSettings
from models.path import PathSegment, PathType
from raster.processor import RasterProcessor

logger = logging.getLogger(__name__)

_SEED = 20261230
_CELL = 10.0
"""Side in mm of the square given to each group of contours."""

_SETTINGS = MachineSettings(
    max_power=1000, max_speed=6000, acceleration=1000.0, autolaunch=False
)

_HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
    'width="{side}mm" height="{side}mm" viewBox="0 0 {side} {side}"{options}>'
)
_LAYER = '<g inkscape:groupmode="layer" id="{name}" inkscape:label="{label}" {jobs}>'


# ------------------------------------------------------------------
# Drawings
# ------------------------------------------------------------------


def _layer(
    content: list[str], jobs: list[dict[str, Any]], name: str = "L", label: str = "Benchmark"
) -> str:
    """Build a layer.

    Args:
        content: Elements of the layer.
        jobs: Jobs of the layer, without identifiers.
        name: Identifier of the layer.
        label: Name shown by Inkscape.

    Returns:
        SVG text.
    """
    attributes = " ".join(
        f"data-job-{i}='{json.dumps({'id': f'job-{i}', 'active': True, **job})}'"
        for i, job in enumerate(jobs)
    )
    return "".join([_LAYER.format(name=name, label=label, jobs=attributes), *content, "</g>"])


def _drawing(content: list[str], side: float, jobs: list[dict[str, Any]]) -> str:
    """Build a document with one layer.

    Args:
        content: Elements of the layer.
        side: Width and height of the page in mm.
        jobs: Jobs of the layer, without identifiers.

    Returns:
        SVG text.
    """
    return _HEAD.format(side=side, options="") + _layer(content, jobs) + "</svg>"


def _blob(dice: random.Random, x: float, y: float, radius: float) -> str:
    """Draw a round shape made of six Bézier curves.

    Args:
        dice: Source of the irregular outline.
        x: Center along X.
        y: Center along Y.
        radius: Largest radius.

    Returns:
        SVG path data of a closed contour.
    """
    count = 6
    reach = 4.0 / 3.0 * math.tan(math.pi / (2 * count))
    radii = [radius * dice.uniform(0.85, 1.0) for _ in range(count)]
    knots = []
    for i, size in enumerate(radii):
        turn = 2.0 * math.pi * i / count
        cos, sin = math.cos(turn), math.sin(turn)
        knots.append(
            [
                (x + size * (cos + side * sin), y + size * (sin - side * cos))
                for side in (reach, 0.0, -reach)
            ]
        )
    data = f"M {knots[0][1][0]:.4f} {knots[0][1][1]:.4f}"
    for before, after in zip(knots, knots[1:] + knots[:1]):
        points = (before[2], after[0], after[1])
        data += " C " + " ".join(f"{px:.4f} {py:.4f}" for px, py in points)
    return data + " Z"


def _blobs(count: int, left: float = 0.0, prefix: str = "p") -> tuple[list[str], float]:
    """Draw parts with a hole, two contours for each object.

    Args:
        count: Number of contours.
        left: Left of the parts in mm.
        prefix: Start of the identifiers.

    Returns:
        Elements, and the side in mm of the square that holds them.
    """
    dice = random.Random(_SEED)
    parts = count // 2
    columns = math.ceil(math.sqrt(parts))
    content = []
    for i in range(parts):
        x, y = left + (i % columns + 0.5) * _CELL, (i // columns + 0.5) * _CELL
        data = _blob(dice, x, y, 4.5) + " " + _blob(dice, x, y, 2.0)
        content.append(
            f'<path id="{prefix}{i}" d="{data}" style="fill:#000;fill-rule:evenodd"/>'
        )
    return content, columns * _CELL


def _contours(count: int, jobs: list[dict[str, Any]], folder: Path) -> str:
    """Draw parts with a hole in one layer.

    Args:
        count: Number of contours.
        jobs: Jobs of the layer.
        folder: Unused.

    Returns:
        SVG text.
    """
    content, side = _blobs(count)
    return _drawing(content, side, jobs)


def _boxes(count: int, left: float) -> list[str]:
    """Draw squares side by side, which share their edges.

    Args:
        count: Number of squares.
        left: Left of the first one in mm.

    Returns:
        Elements.
    """
    columns = math.ceil(math.sqrt(count))
    return [
        f'<path id="b{i}" d="M {left + i % columns * _CELL} {i // columns * _CELL} '
        f'h {_CELL} v {_CELL} h -{_CELL} Z" style="stroke:#000;fill:none"/>'
        for i in range(count)
    ]


def _layers(count: int, folder: Path) -> str:
    """Draw four layers with eight jobs, the cuts after everything else.

    Args:
        count: Number of contours of each layer.
        folder: Unused.

    Returns:
        SVG text.
    """
    mark = {**_cut(), "type": "contour"}
    fill = {"type": "fill", "speed": 3000, "power": 300, "params": {"spacing": 0.5}}
    jobs = {
        "Mark and cut": [mark, _cut()],
        "Tabs": [{**_cut(tabs=3), "passes": 2}],
        "Fill and cut": [fill, mark, _cut()],
        "Shared lines": [mark, _cut(merge_lines=True)],
    }
    layers, left = [], 0.0
    for i, (label, given) in enumerate(jobs.items()):
        content, side = _blobs(count, left, f"p{i}-")
        if label == "Shared lines":
            content, side = _boxes(count, left), math.ceil(math.sqrt(count)) * _CELL
        layers.append(_layer(content, given, f"L{i}", label))
        left += side + _CELL
    options = ' data-inkburn-origin="drawing_corner" data-inkburn-cut-last="true"'
    return "".join([_HEAD.format(side=left, options=options), *layers, "</svg>"])


def _dense(count: int, vertices: int, jobs: list[dict[str, Any]], folder: Path) -> str:
    """Draw nested wavy rings made of straight moves.

    Args:
        count: Number of contours.
        vertices: Vertices of each contour.
        jobs: Jobs of the layer.
        folder: Unused.

    Returns:
        SVG text.
    """
    content = []
    turns = np.arange(vertices) * 2.0 * math.pi / vertices
    for i in range(count):
        radii = (190.0 * (i + 1) / count) * (1.0 + 0.02 * np.sin(turns * 40.0))
        xs, ys = 200.0 + radii * np.cos(turns), 200.0 + radii * np.sin(turns)
        data = " ".join(f"{x:.4f},{y:.4f}" for x, y in zip(xs, ys))
        content.append(f'<path id="r{i}" d="M {data} Z" style="stroke:#000;fill:none"/>')
    return _drawing(content, 400.0, jobs)


def _photo(side: int) -> np.ndarray:
    """Make soft shades with some grain, like a photo."""
    y, x = np.mgrid[0:side, 0:side] / side
    noise = np.random.default_rng(_SEED).normal(0.0, 6.0, (side, side))
    return 128.0 + 70.0 * np.sin(9.0 * x + 3.0 * y) * np.cos(7.0 * y) + noise


def _logo(side: int) -> np.ndarray:
    """Make a black ring and black bars on wide white areas."""
    y, x = np.mgrid[0:side, 0:side] / side
    distance = np.hypot(x - 0.25, y - 0.25)
    is_ring = (distance > 0.1) & (distance < 0.2)
    is_bar = (x > 0.55) & (x < 0.95) & (y > 0.35) & (y * 20.0 % 2.0 < 1.0)
    return np.where(is_ring | is_bar, 0.0, 255.0)


def _raster(
    side: int,
    jobs: list[dict[str, Any]],
    folder: Path,
    make: Callable[[int], np.ndarray] = _photo,
) -> str:
    """Link an image, engraved with one dot for each pixel.

    Args:
        side: Width and height in pixels.
        jobs: Jobs of the layer, at 254 DPI.
        folder: Folder that receives the image.
        make: Gives the gray levels, from 0 to 255.

    Returns:
        SVG text.
    """
    file = folder / "photo.png"
    Image.fromarray(np.clip(make(side), 0, 255).astype(np.uint8)).save(file)
    size = side / 10.0
    link = f'<image id="i" xlink:href="{file.as_uri()}" width="{size}" height="{size}"/>'
    return _drawing([link], size, jobs)


@dataclass(frozen=True, slots=True)
class Scenario:
    """One drawing to export.

    Attributes:
        about: What it shows.
        draw: Builds the SVG text, given a folder for linked files.
        kerf: Kerf in mm.
    """

    about: str
    draw: Callable[[Path], str]
    kerf: float = 0.0


# ------------------------------------------------------------------
# Single steps, on contours made without any drawing
# ------------------------------------------------------------------

Containers = list[list[int]]
Lines = list[PathSegment]


def _ring(x: float, y: float, radius: float, count: int, wave: float = 0.0) -> PathSegment:
    """Make a closed contour.

    Args:
        x: Center along X.
        y: Center along Y.
        radius: Mean radius.
        count: Number of vertices.
        wave: Height of its twelve waves, as a part of the radius.

    Returns:
        Contour that ends on its first point.
    """
    turns = np.arange(count) * 2.0 * math.pi / count
    radii = radius * (1.0 + wave * np.sin(12.0 * turns))
    xs, ys = x + radii * np.cos(turns), y + radii * np.sin(turns)
    points = [Vector2d(*pair) for pair in zip(xs.tolist(), ys.tolist())]
    return PathSegment([*points, points[0]], "c", "path", PathType.CLOSED)


def _parts(count: int) -> Lines:
    """Make parts with a hole, side by side."""
    dice = random.Random(_SEED)
    columns = math.ceil(math.sqrt(count // 2))
    found = []
    for i in range(count // 2):
        x, y = (i % columns + 0.5) * _CELL, (i // columns + 0.5) * _CELL
        for size in (4.5, 2.0):
            found.append(_ring(x, y, size * dice.uniform(0.8, 1.0), 24))
    return found


def _plate(count: int) -> Lines:
    """Make a large plate with a wavy edge, full of small holes."""
    dice = random.Random(_SEED)
    holes = [
        _ring(dice.uniform(-250, 250), dice.uniform(-250, 250), 1.0, 24)
        for _ in range(count - 1)
    ]
    return [_ring(0.0, 0.0, 400.0, 5000, 0.02), *holes]


def _nested(count: int) -> Lines:
    """Make contours that all surround the next ones."""
    return [_ring(0.0, 0.0, 200.0 * (count - i) / count, 60) for i in range(count)]


def _crossed(count: int) -> Lines:
    """Make contours that cross many others."""
    dice = random.Random(_SEED)
    side = 12.0 * math.sqrt(count)
    return [
        _ring(
            dice.uniform(0, side), dice.uniform(0, side), dice.uniform(3, 40), 90, 0.3
        )
        for _ in range(count)
    ]


def _strokes(count: int) -> Lines:
    """Make short open lines in every direction."""
    dice = random.Random(_SEED)
    side = 3.0 * math.sqrt(count)
    found = []
    for _ in range(count):
        x, y = dice.uniform(0, side), dice.uniform(0, side)
        end = Vector2d(x + dice.uniform(-4, 4), y + dice.uniform(-4, 4))
        found.append(PathSegment([Vector2d(x, y), end], "l", "path"))
    return found


def _nest(lines: Lines, containers: Containers) -> object:
    """Find the contours around each one."""
    return find_containers(lines)


def _order(lines: Lines, containers: Containers) -> object:
    """Choose the order of the lines, and give all their points."""
    ordered, metrics = PathOptimizer().optimize(lines, containers=containers)
    points = [[(p.x, p.y) for p in line.points] for line in ordered]
    return [points, metrics.optimized_travel_distance, metrics.paths_reversed]


@dataclass(frozen=True, slots=True)
class Step:
    """One step of the export, measured alone.

    Attributes:
        about: What it shows.
        draw: Builds the lines.
        run: Step to time, given the lines and the contours around each one.
        is_nested: Whether the step needs these contours.
    """

    about: str
    draw: Callable[[], Lines]
    run: Callable[[Lines, Containers], object]
    is_nested: bool = False


def _steps() -> dict[str, Step]:
    """List the steps by name."""
    found: dict[str, Step] = {}
    for count in (1000, 10000, 50000):
        found[f"nesting-{count}"] = Step(
            f"Nesting of {count} contours, parts with a hole",
            lambda count=count: _parts(count),
            _nest,
        )
    found["nesting-plate"] = Step(
        "Nesting of 5000 holes in a plate of 5000 vertices", lambda: _plate(5000), _nest
    )
    found["nesting-deep"] = Step(
        "Nesting of 300 contours, one inside the other", lambda: _nested(300), _nest
    )
    found["nesting-dense"] = Step(
        "Nesting of 20 contours of 20000 vertices, one inside the other",
        lambda: [_ring(0.0, 0.0, 10.0 * (20 - i), 20000, 0.02) for i in range(20)],
        _nest,
    )
    found["nesting-crossed"] = Step(
        "Nesting of 1000 contours that cross each other", lambda: _crossed(1000), _nest
    )
    for count in (1000, 10000, 50000):
        found[f"order-{count}"] = Step(
            f"Order of {count} contours, parts with a hole",
            lambda count=count: _parts(count),
            _order,
            True,
        )
        found[f"order-lines-{count}"] = Step(
            f"Order of {count} open lines", lambda count=count: _strokes(count), _order
        )
    return found


def _cut(**params: Any) -> dict[str, Any]:
    """Describe a cut job."""
    return {"type": "cut", "speed": 1000, "power": 800, "params": params}


def _engrave(dither: str) -> dict[str, Any]:
    """Describe a raster job at 254 DPI, which makes dots of 0.1 mm."""
    params = {"dpi": 254, "dither": dither}
    return {"type": "raster", "speed": 3000, "power": 500, "params": params}


def _scenarios() -> dict[str, Scenario]:
    """List the scenarios by name, the fastest ones first."""
    found: dict[str, Scenario] = {}
    for count in (1000, 5000, 10000):
        for kerf in (0.0, 0.1):
            found[f"contours-{count}" + ("-kerf" if kerf else "")] = Scenario(
                f"{count} contours, one cut" + (", kerf compensation" if kerf else ""),
                lambda folder, count=count: _contours(count, [_cut()], folder),
                kerf,
            )
    found["jobs-3"] = Scenario(
        "1000 contours, three cuts",
        lambda folder: _contours(1000, [_cut()] * 3, folder),
    )
    found["jobs-3-kerf"] = Scenario(
        "1000 contours, three cuts, kerf compensation",
        lambda folder: _contours(1000, [_cut()] * 3, folder),
        0.1,
    )
    found["jobs-tabs-merge"] = Scenario(
        "1000 contours, a cut with tabs, then one with shared lines",
        lambda folder: _contours(
            1000, [_cut(tabs=4), _cut(merge_lines=True)], folder
        ),
    )
    found["jobs-layers"] = Scenario(
        "4 layers of 500 contours, 8 jobs, cuts last", lambda folder: _layers(500, folder)
    )
    found["vertices"] = Scenario(
        "20 contours of 20000 vertices",
        lambda folder: _dense(20, 20000, [_cut()], folder),
    )
    fill = {"type": "fill", "speed": 3000, "power": 300, "params": {"spacing": 0.1}}
    found["fill"] = Scenario(
        "1000 contours, one fill, lines 0.1 mm apart",
        lambda folder: _contours(1000, [fill], folder),
    )
    found["raster-1000-logo"] = Scenario(
        "Image of 1000 x 1000, black and white logo",
        lambda folder: _raster(1000, [_engrave("none")], folder, _logo),
    )
    for side in (1000, 2000, 4000):
        for name, dither in (("dither", "floyd"), ("photo", "none")):
            found[f"raster-{side}-{name}"] = Scenario(
                f"Image of {side} x {side}, "
                + ("black and white dots" if dither == "floyd" else "shades of gray"),
                lambda folder, side=side, dither=dither: _raster(
                    side, [_engrave(dither)], folder
                ),
            )
    return found


# ------------------------------------------------------------------
# Measures
# ------------------------------------------------------------------


@dataclass(slots=True)
class Timer:
    """Time spent in each function, without the timed functions it calls.

    Attributes:
        seconds: Time by label.
        calls: Number of calls by label.
    """

    seconds: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    calls: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    _inner: list[float] = field(default_factory=lambda: [0.0])

    def _run(self, label: str, function: Callable[[], Any]) -> Any:
        """Call a function and record its own time."""
        start = time.perf_counter()
        self._inner.append(0.0)
        try:
            return function()
        finally:
            total = time.perf_counter() - start
            self.seconds[label] += total - self._inner.pop()
            self._inner[-1] += total

    def watch(self, owner: object, name: str, label: str) -> None:
        """Time a function under a label.

        Args:
            owner: Module or class that holds it.
            name: Its name there.
            label: Name in the results; several functions can share it.
        """
        original = getattr(owner, name)

        def timed(*args: Any, **kwargs: Any) -> Any:
            """Stand in for the function."""
            self.calls[label] += 1
            return self._run(label, lambda: original(*args, **kwargs))

        setattr(owner, name, timed)

    def watch_iterator(self, owner: object, name: str, label: str) -> None:
        """Time a function that yields its results, as :meth:`watch` does."""
        original = getattr(owner, name)
        end = object()

        def timed(*args: Any, **kwargs: Any) -> Iterator[Any]:
            """Stand in for the function."""
            self.calls[label] += 1
            items = iter(original(*args, **kwargs))
            while (item := self._run(label, lambda: next(items, end))) is not end:
                yield item

        setattr(owner, name, timed)


def _watch_export(timer: Timer) -> None:
    """Time the main steps of an export. Threads must not be timed inside."""
    exporter, processor = export_layers.ExportGCode, RasterProcessor
    timer.watch(exporter, "preprocess", "Inkscape: objects to paths")
    timer.watch(export_layers, "load_layers", "Read layers and jobs")
    timer.watch_iterator(
        layer_shapes, "iter_visible_shapes", "SVG: list visible shapes"
    )
    timer.watch(layer_shapes, "is_painted", "SVG: read styles")
    timer.watch(layer_shapes, "has_visible_fill", "SVG: read styles")
    for module in (export_layers, export_prepare):
        timer.watch(module, "find_containers", "Nesting")
    timer.watch(export_layers, "iter_clip_owners", "SVG: read styles")
    timer.watch(extractor.PathExtractor, "machine_path", "SVG: read and place paths")
    timer.watch(extractor, "flatten_path", "Flatten curves")
    timer.watch(export_prepare, "flatten_path", "Flatten curves")
    timer.watch(export_prepare, "offset_paths", "Kerf: Inkscape and checks")
    timer.watch(export_prepare, "has_uncut_part", "Kerf: narrow parts")
    timer.watch(export_layers, "add_tabs", "Tabs")
    timer.watch(export_layers, "merge_shared_lines", "Shared lines")
    timer.watch(PathOptimizer, "optimize", "Order of the paths")
    timer.watch(
        export_layers, "generate_hatch_lines_for_polygons", "Fill: hatch lines"
    )
    timer.watch(export_layers, "read_fill", "Fill: power")
    timer.watch(export_layers, "apply_fill_power_to_hatch", "Fill: power")
    timer.watch(processor, "process_image_element", "Raster: read and resample")
    timer.watch_iterator(processor, "_scan_lines", "Raster: scan lines")
    timer.watch(export_layers, "adjust_scan_line", "Overscan")
    timer.watch(generator, "simplify_polyline", "G-code: simplify")
    timer.watch(generator.GCodeGenerator, "add_job", "G-code: moves and arcs")
    timer.watch(generator.TimeEstimator, "_plan", "G-code: duration estimate")


@dataclass(slots=True)
class Result:
    """Measures of one export.

    Attributes:
        name: Scenario.
        error: Why the export failed, empty otherwise.
        seconds: Duration of the export, without the creation of the drawing.
        steps: Time in each step, without the steps it contains.
        calls: Number of calls of each step.
        segments: Lines given to the G-code writer, for all the jobs.
        points: Points of these lines.
        moves: Lines of G-code, comments included.
        size: Size of the G-code in bytes.
        digest: Digest of the G-code without its date.
        memory: Highest memory of Python in MB, 0 when unknown.
        child_memory: The same for the largest run of Inkscape.
    """

    name: str
    error: str = ""
    seconds: float = 0.0
    steps: dict[str, float] = field(default_factory=dict)
    calls: dict[str, int] = field(default_factory=dict)
    segments: int = 0
    points: int = 0
    moves: int = 0
    size: int = 0
    digest: str = ""
    memory: float = 0.0
    child_memory: float = 0.0


def _count_output(result: Result) -> None:
    """Count the lines given to the G-code writer."""
    original = generator.GCodeGenerator.add_segment

    def counted(self: object, segment: PathSegment, *args: Any) -> None:
        """Stand in for ``add_segment``."""
        result.segments += 1
        result.points += len(segment.points)
        original(self, segment, *args)

    generator.GCodeGenerator.add_segment = counted


def _read_output(result: Result, file: Path) -> None:
    """Measure the G-code file."""
    digest = hashlib.sha256()
    with file.open("rb") as stream:
        for line in stream:
            result.moves += 1
            result.size += len(line)
            if not line.startswith(b"; Date:"):
                digest.update(line)
    result.digest = digest.hexdigest()[:16]


def _read_memory(result: Result) -> None:
    """Read the highest memory of this process, where the system gives it."""
    if sys.platform == "win32":
        return
    import resource

    unit = 1024.0**2 if sys.platform == "darwin" else 1024.0
    result.memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit
    result.child_memory = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / unit


def _limit_memory(limit: float) -> None:
    """Make Python fail rather than fill the memory of the computer."""
    if limit <= 0 or sys.platform != "linux":
        return
    import resource

    size = int(limit * 1024**2)
    resource.setrlimit(resource.RLIMIT_DATA, (size, size))


def _measure_step(name: str, profile: bool) -> Result:
    """Run one step in this process.

    Args:
        name: Step.
        profile: Log the slowest functions, which makes the step slower.

    Returns:
        Measures. The digest is that of the result of the step.
    """
    step = _steps()[name]
    result = Result(name)
    lines = step.draw()
    result.segments = len(lines)
    result.points = sum(len(line.points) for line in lines)
    containers = find_containers(lines) if step.is_nested else [[] for _ in lines]
    profiler = cProfile.Profile()
    start = time.perf_counter()
    if profile:
        output = profiler.runcall(step.run, lines, containers)
    else:
        output = step.run(lines, containers)
    result.seconds = time.perf_counter() - start
    result.digest = hashlib.sha256(repr(output).encode()).hexdigest()[:16]
    _read_memory(result)
    if profile:
        _log_profile(profiler)
    return result


def _log_profile(profiler: cProfile.Profile) -> None:
    """Show the slowest functions."""
    table = io.StringIO()
    pstats.Stats(profiler, stream=table).sort_stats("tottime").print_stats(25)
    logger.info("%s", table.getvalue())


def measure(name: str, profile: bool = False) -> Result:
    """Export the drawing of a scenario in this process.

    Args:
        name: Scenario.
        profile: Log the slowest functions, which makes the export slower.

    Returns:
        Measures. The functions of the extension stay timed afterwards.
    """
    if name in _steps():
        return _measure_step(name, profile)
    scenario = _scenarios()[name]
    result = Result(name)
    timer = Timer()
    settings = MachineSettings(**{**_fields(_SETTINGS), "kerf_width": scenario.kerf})
    export_layers.load_machine_settings = lambda: settings
    if not profile:
        _watch_export(timer)
    _count_output(result)
    profiler = cProfile.Profile()
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        source = folder / "drawing.svg"
        source.write_text(scenario.draw(folder), encoding="utf-8")
        exporter = export_layers.ExportGCode()
        exporter.document_path = lambda: str(source)
        messages = io.StringIO()
        start = time.perf_counter()
        try:
            with redirect_stderr(messages):
                run = lambda: exporter.run([str(source)], output=str(folder / "unused"))
                profiler.runcall(run) if profile else run()
            _read_output(result, source.with_suffix(".nc"))
        except MemoryError:
            result.error = "memory limit reached"
        result.seconds = time.perf_counter() - start
    _read_memory(result)
    order = sorted(timer.seconds, key=timer.seconds.__getitem__, reverse=True)
    result.steps = {label: timer.seconds[label] for label in order}
    result.calls = dict(timer.calls)
    if profile:
        _log_profile(profiler)
    return result


def _fields(settings: MachineSettings) -> dict[str, Any]:
    """List the values given to build settings."""
    return {name: getattr(settings, name) for name in settings.__dataclass_fields__}


def _measure_apart(name: str, limit: float, timeout: float, profile: bool) -> Result:
    """Measure a scenario in a new process.

    Args:
        name: Scenario.
        limit: Memory limit in MB, 0 for none.
        timeout: Longest duration in seconds.
        profile: Show the slowest functions.

    Returns:
        Measures, or the reason of the failure.
    """
    command = [sys.executable, "-W", "ignore", __file__, "--child", name]
    command += ["--memory", str(limit), *(["--profile"] if profile else [])]
    try:
        run = subprocess.run(command, stdout=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        return Result(name, error=f"stopped after {timeout:.0f} s")
    if run.returncode:
        return Result(name, error=f"exit code {run.returncode}")
    return Result(**json.loads(run.stdout))


def _median(results: list[Result]) -> Result:
    """Keep the run of median duration, with the median of each step."""
    ordered = sorted(results, key=lambda result: result.seconds)
    kept = ordered[len(ordered) // 2]
    if len({result.digest for result in results}) > 1:
        kept.error = "the G-code differs between two runs"
    kept.steps = {
        label: median(result.steps.get(label, 0.0) for result in results)
        for label in kept.steps
    }
    return kept


# ------------------------------------------------------------------
# Report
# ------------------------------------------------------------------


def _duration(seconds: float) -> str:
    """Write a duration, with more decimals for a short step."""
    return f"{seconds:.1f}" if seconds >= 10 else f"{seconds:.2f}"


def _report(results: list[Result]) -> str:
    """Write the measures as Markdown tables."""
    lines = [
        "| Scenario | Total (s) | Python (MB) | Inkscape (MB) | Segments | Points "
        "| G-code lines | Digest |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r.name} | {r.error or _duration(r.seconds)} | {r.memory:.0f} "
            f"| {r.child_memory:.0f} | {r.segments} | {r.points} | {r.moves} "
            f"| {r.digest} |"
        )
    for r in results:
        if not r.steps:
            continue
        lines += ["", f"**{r.name}**", "", "| Step | Seconds | Share | Calls |"]
        lines.append("| --- | --- | --- | --- |")
        steps = {**r.steps, "Everything else": r.seconds - sum(r.steps.values())}
        for label, seconds in steps.items():
            if seconds >= 0.01 * r.seconds:
                lines.append(
                    f"| {label} | {seconds:.2f} | {seconds / r.seconds:.0%} "
                    f"| {r.calls.get(label, '')} |"
                )
    return "\n".join(lines)


def _environment() -> dict[str, Any]:
    """Describe the computer, without any personal name."""
    return {
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "processors": os.cpu_count(),
        "inkex": getattr(inkex, "__version__", "unknown"),
        "numpy": np.__version__,
    }


def main() -> None:
    """Read the command line and measure."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    scenarios = {**_scenarios(), **_steps()}
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", metavar="scenario")
    parser.add_argument("--list", action="store_true", help="show the scenarios")
    parser.add_argument("--repeat", type=int, default=1, help="runs, the median is kept")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds")
    parser.add_argument("--memory", type=float, default=3000.0, help="limit in MB")
    parser.add_argument("--profile", action="store_true", help="slowest functions")
    parser.add_argument("--json", type=Path, help="file for all the measures")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.child:
        _limit_memory(options.memory)
        logging.getLogger().setLevel(logging.INFO if options.profile else logging.WARNING)
        result = measure(options.child, options.profile)
        sys.stdout.write(json.dumps(asdict(result)))
        return
    if options.list:
        for name, scenario in scenarios.items():
            logger.info("%-22s %s", name, scenario.about)
        return
    unknown = set(options.names) - set(scenarios)
    if unknown:
        parser.error(f"unknown scenario: {', '.join(sorted(unknown))}")
    results = []
    for name in options.names or scenarios:
        runs = [
            _measure_apart(name, options.memory, options.timeout, options.profile)
            for _ in range(max(1, options.repeat))
        ]
        results.append(_median(runs))
        logger.info("%s: %s", name, results[-1].error or f"{_duration(results[-1].seconds)} s")
    if options.json:
        data = {"environment": _environment(), "results": [asdict(r) for r in results]}
        options.json.write_text(json.dumps(data, indent=2), encoding="utf-8")
    logger.info("\n%s", _report(results))


if __name__ == "__main__":
    main()
