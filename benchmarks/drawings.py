"""Drawings and images made for the benchmarks.

Everything comes from a fixed seed, so that two runs measure the same work.
"""

import base64
import io
import json
import math
import random
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw

from models.machine import Origin

_SEED = 20261230
_CELL = 24.0
"""Side in mm of the square that holds one part."""

_DOTS_PER_MM = 10
"""Resolution of the images: 254 DPI, so one pixel is one dot."""


@dataclass(frozen=True, slots=True)
class Scenario:
    """One export to measure.

    Attributes:
        summary: What the drawing holds.
        build: Function that writes the SVG.
        settings: Machine settings that differ from the benchmark defaults.
        repeats: Exports timed; fewer for the ones that take minutes.
        needs_inkscape: Whether the export itself runs Inkscape.
    """

    summary: str
    build: Callable[[], str]
    settings: Mapping[str, object] = field(default_factory=dict)
    repeats: int = 3
    needs_inkscape: bool = False


def _job(kind: str, number: int = 0, **values: object) -> str:
    """Write a job attribute with a fixed id, so that the output never changes."""
    data = {"id": f"bench-{number}", "type": kind, **values}
    return f"data-job-{number}='{json.dumps(data)}'"


def _layer(name: str, jobs: str, content: str) -> str:
    """Write an Inkscape layer."""
    return (
        f'<g inkscape:groupmode="layer" id="{name}" inkscape:label="{name}" {jobs}>\n'
        f"{content}\n</g>"
    )


def _document(width: float, height: float, *layers: str) -> str:
    """Write a document whose user unit is the millimetre."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        f'width="{width:g}mm" height="{height:g}mm" '
        f'viewBox="0 0 {width:g} {height:g}">\n' + "\n".join(layers) + "\n</svg>"
    )


def _path(name: str, data: str, style: str) -> str:
    """Write a path element."""
    return f'<path id="{name}" d="{data}" style="{style}"/>'


def _polygon(points: list[tuple[float, float]]) -> str:
    """Write a closed path made of straight lines."""
    return "M " + " L ".join(f"{x:.4f},{y:.4f}" for x, y in points) + " Z"


def _radial(
    x: float, y: float, count: int, radius: Callable[[float], float]
) -> list[tuple[float, float]]:
    """List points around a center, at a distance that depends on the angle."""
    angles = (2.0 * math.pi * idx / count for idx in range(count))
    return [(x + radius(a) * math.cos(a), y + radius(a) * math.sin(a)) for a in angles]


def _part(x: float, y: float, rng: random.Random) -> Iterator[str]:
    """Yield the five contours of a part: a rounded plate and four holes.

    Args:
        x: Left of the cell in mm.
        y: Top of the cell in mm.
        rng: Source of the small differences between parts.

    Yields:
        Path data with straight lines, Bézier curves and arcs.
    """
    side, r = 20.0 + rng.uniform(-1.0, 1.0), rng.uniform(2.0, 4.0)
    k, flat = r * 0.4477, side - 2.0 * r
    yield (
        f"M {x + r:.4f},{y:.4f} h {flat:.4f} c {r - k:.4f},0 {r:.4f},{k:.4f} {r:.4f},{r:.4f} "
        f"v {flat:.4f} c 0,{r - k:.4f} {-k:.4f},{r:.4f} {-r:.4f},{r:.4f} "
        f"h {-flat:.4f} c {k - r:.4f},0 {-r:.4f},{-k:.4f} {-r:.4f},{-r:.4f} "
        f"v {-flat:.4f} c 0,{k - r:.4f} {k:.4f},{-r:.4f} {r:.4f},{-r:.4f} Z"
    )
    hole = rng.uniform(1.5, 2.5)
    yield (
        f"M {x + 5 - hole:.4f},{y + 5:.4f} a {hole:.4f},{hole:.4f} 0 1 0 {2 * hole:.4f},0 "
        f"a {hole:.4f},{hole:.4f} 0 1 0 {-2 * hole:.4f},0 Z"
    )
    size = rng.uniform(2.0, 3.0)
    yield _polygon(_radial(x + 14, y + 5, 6, lambda _a: size))
    yield (
        f"M {x + 3:.4f},{y + 13:.4f} h 5 a 1.5,1.5 0 0 1 0,3 h -5 a 1.5,1.5 0 0 1 0,-3 Z"
    )
    phase = rng.uniform(0.0, math.pi)
    yield _polygon(
        _radial(x + 14, y + 14, 40, lambda a: 2.5 + 0.8 * math.sin(5 * a + phase))
    )


def _parts(count: int, left: float, style: str, prefix: str) -> tuple[str, float]:
    """Draw contours in a square grid of parts.

    Args:
        count: Exact number of contours.
        left: Left of the grid in mm.
        style: Inline CSS of each path.
        prefix: Start of the ids.

    Returns:
        Elements, and the side of the grid in mm.
    """
    rng = random.Random(_SEED)
    columns = math.ceil(math.sqrt(math.ceil(count / 5)))
    data = (
        outline
        for idx in range(math.ceil(count / 5))
        for outline in _part(
            left + 2.0 + idx % columns * _CELL, 2.0 + idx // columns * _CELL, rng
        )
    )
    lines = [_path(f"{prefix}{n}", next(data), style) for n in range(count)]
    return "\n".join(lines), columns * _CELL + 2.0


_LINE = "fill:none;stroke:#000;stroke-width:0.1"
_BLACK = "fill:#000;stroke:none"


def contours(count: int, kind: str = "cut", **params: object) -> str:
    """Draw separate contours in one layer, inside a frame.

    Args:
        count: Number of contours, frame included.
        kind: Type of the only job.
        params: ``params`` of this job.

    Returns:
        SVG text.
    """
    style = _LINE if kind == "cut" else _BLACK
    content, side = _parts(count - 1, 0.0, style, "c")
    frame = _path("frame", f"M 0,0 H {side:g} V {side:g} H 0 Z", _LINE)
    return _document(
        side, side, _layer("Parts", _job(kind, params=params), f"{content}\n{frame}")
    )


def several_jobs(count: int) -> str:
    """Draw four layers with eight jobs, seven of which follow the contours.

    Args:
        count: Number of contours in each layer.

    Returns:
        SVG text.
    """
    content, layers, side = [], [], 0.0
    for idx in range(3):
        style = _BLACK if idx == 2 else _LINE
        text, side = _parts(count, idx * 1.05 * side, style, f"l{idx}-")
        content.append(text)
    columns = math.ceil(math.sqrt(count))
    boxes = "\n".join(
        _path(
            f"box{n}",
            f"M {3.2 * side + n % columns * 10:.4f},{n // columns * 10} h 10 v 10 h -10 Z",
            _LINE,
        )
        for n in range(count)
    )
    layers = [
        _layer("Mark and cut", _job("contour") + " " + _job("cut", 1), content[0]),
        _layer("Tabs", _job("cut", passes=2, params={"tabs": 3}), content[1]),
        _layer(
            "Fill and cut",
            " ".join([_job("fill"), _job("contour", 1), _job("cut", 2)]),
            content[2],
        ),
        _layer(
            "Shared lines",
            _job("contour") + " " + _job("cut", 1, params={"merge_lines": True}),
            boxes,
        ),
    ]
    return _document(3.2 * side + columns * 10, max(side, columns * 10), *layers)


def many_vertices(count: int, rings: int = 1, kind: str = "cut", **params: object) -> str:
    """Draw wavy contours made of many short lines, one inside the other.

    Args:
        count: Vertices of each contour.
        rings: Number of contours.
        kind: Type of the only job.
        params: ``params`` of this job.

    Returns:
        SVG text.
    """
    style = _LINE if kind == "cut" else _BLACK
    paths = [
        _path(
            f"ring{idx}",
            _polygon(
                _radial(
                    100.0,
                    100.0,
                    count,
                    lambda a, size=95.0 * (rings - idx) / rings: size
                    * (0.95 + 0.04 * math.sin(24 * a) + 0.004 * math.sin(count / 8 * a)),
                )
            ),
            style,
        )
        for idx in range(rings)
    ]
    return _document(200, 200, _layer("Rings", _job(kind, params=params), "\n".join(paths)))


def _photo(size: int) -> Image.Image:
    """Make an image with soft shades and some grain, like a photo."""
    rng = np.random.default_rng(_SEED)
    x = np.linspace(0.0, 1.0, size, dtype=np.float32)
    y = x[:, None]
    shade: NDArray[np.float32] = (
        128
        + 60 * np.sin(5 * x + 3 * y)
        + 40 * np.cos(9 * y - 4 * x * y)
        + rng.normal(0.0, 3.0, (size, size)).astype(np.float32)
    )
    return Image.fromarray(np.clip(shade, 0, 255).astype(np.uint8))


def _logo(size: int) -> Image.Image:
    """Make a black and white image with wide plain areas."""
    image = Image.new("L", (size, size), 255)
    draw = ImageDraw.Draw(image)
    unit = size // 20
    draw.ellipse((unit, unit, 9 * unit, 9 * unit), fill=0)
    draw.ellipse((3 * unit, 3 * unit, 7 * unit, 7 * unit), fill=255)
    for idx in range(6):
        top = (2 * idx + 7) * unit
        draw.rectangle((11 * unit, top, 19 * unit, top + unit), fill=0)
    return image


def raster(size: int, make: Callable[[int], Image.Image], **params: object) -> str:
    """Embed a square image engraved with one dot per pixel.

    Args:
        size: Side in pixels.
        make: Function that draws the image.
        params: ``params`` of the raster job.

    Returns:
        SVG text.
    """
    buffer = io.BytesIO()
    make(size).save(buffer, "PNG", compress_level=1)
    data = base64.b64encode(buffer.getvalue()).decode("ascii")
    side = size / _DOTS_PER_MM
    image = (
        f'<image id="picture" width="{side:g}" height="{side:g}" '
        f'xlink:href="data:image/png;base64,{data}"/>'
    )
    job = _job("raster", speed=3000, params={"dpi": 254, **params})
    return _document(side, side, _layer("Picture", job, image))


SCENARIOS: dict[str, Scenario] = {
    "contours_1000": Scenario("1 000 contours, 1 cut job", lambda: contours(1_000)),
    "contours_5000": Scenario("5 000 contours, 1 cut job", lambda: contours(5_000)),
    "contours_10000": Scenario("10 000 contours, 1 cut job", lambda: contours(10_000)),
    "jobs_4x500": Scenario(
        "4 layers of 500 contours, 8 jobs (4 cut, 3 contour, 1 fill), cuts last",
        lambda: several_jobs(500),
        {"cut_last": True, "origin": Origin.DRAWING_CORNER},
    ),
    "raster_1000_photo": Scenario(
        "1000 x 1000 photo, gray levels", lambda: raster(1_000, _photo)
    ),
    "raster_1000_dither": Scenario(
        "1000 x 1000 photo, dithered", lambda: raster(1_000, _photo, dither="floyd")
    ),
    "raster_1000_logo": Scenario(
        "1000 x 1000 black and white logo", lambda: raster(1_000, _logo)
    ),
    "raster_4000_photo": Scenario(
        "4000 x 4000 photo, gray levels", lambda: raster(4_000, _photo), repeats=1
    ),
    "raster_4000_logo": Scenario(
        "4000 x 4000 black and white logo", lambda: raster(4_000, _logo)
    ),
    "vertices_10000": Scenario(
        "1 contour of 10 000 vertices, cut", lambda: many_vertices(10_000)
    ),
    "vertices_100000": Scenario(
        "1 contour of 100 000 vertices, cut", lambda: many_vertices(100_000)
    ),
    "vertices_nested": Scenario(
        "10 nested contours of 10 000 vertices, cut", lambda: many_vertices(10_000, 10)
    ),
    "nesting_300_rings": Scenario(
        "300 contours all nested in each other, cut", lambda: many_vertices(64, 300)
    ),
    "fill_1000": Scenario(
        "1 000 filled contours, lines every 0.1 mm",
        lambda: contours(1_000, "fill", spacing=0.1),
    ),
    "fill_vertices_10000": Scenario(
        "1 filled contour of 10 000 vertices, lines every 0.1 mm",
        lambda: many_vertices(10_000, kind="fill", spacing=0.1),
    ),
    "kerf_1000": Scenario(
        "1 000 contours, kerf compensation by Inkscape",
        lambda: contours(1_000, kerf_width=0.1),
        needs_inkscape=True,
    ),
}
"""Every scenario by name."""
