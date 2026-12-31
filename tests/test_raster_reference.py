"""The scan lines of an image, compared with a calculation dot by dot."""

import base64
import io
import itertools
import os
import random
import sys
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import numpy as np
import pytest
from PIL import Image

from models.job import Job, JobType
from raster import processor as raster
from raster.processor import RasterProcessor

_WIDTH, _HEIGHT = 41, 33
_TO_MACHINE = inkex.Transform(((1.0, 0.0, 0.0), (0.0, -1.0, 90.0)))
_TRANSFORMS = ("", "rotate(17)", "scale(-1.3,.7)", "matrix(.9,.2,-.4,1.1,3,-2)")

Line = tuple[list[tuple[float, float]], list[float]]


def _images() -> dict[str, Image.Image]:
    """Build one image of each kind, always the same ones."""
    dice = np.random.default_rng(5)
    size = (_HEIGHT, _WIDTH)
    noise = dice.integers(0, 256, size, np.uint8)
    slope = np.tile(np.linspace(0, 255, _WIDTH).astype(np.uint8), (_HEIGHT, 1))
    colors = dice.integers(0, 256, (*size, 3), np.uint8)
    palette = Image.fromarray(noise // 16).convert("P")
    palette.info["transparency"] = 3
    return {
        "noise": Image.fromarray(noise),
        "slope": Image.fromarray(slope),
        "black": Image.new("L", (_WIDTH, _HEIGHT), 0),
        "white": Image.new("L", (_WIDTH, _HEIGHT), 255),
        "one bit": Image.fromarray(noise).convert("1"),
        "colors": Image.fromarray(colors),
        "fading": Image.fromarray(np.dstack([colors, slope])),
        "cut out": Image.fromarray(np.dstack([colors, (noise > 127) * np.uint8(255)])),
        "transparent": Image.new("RGBA", (_WIDTH, _HEIGHT), (0, 0, 0, 0)),
        "palette": palette,
        "16 bits": Image.fromarray(noise.astype(np.uint16) * 257),
    }


_IMAGES = _images()


def _element(image: Image.Image, dice: random.Random) -> inkex.Image:
    """Place an image in a drawing."""
    stream = io.BytesIO()
    options = {k: v for k, v in image.info.items() if k == "transparency"}
    image.save(stream, "PNG", **options)
    data = base64.b64encode(stream.getvalue()).decode()
    ratio = dice.choice(("none", "xMidYMid", "xMinYMax slice"))
    svg = inkex.load_svg(
        '<svg xmlns="http://www.w3.org/2000/svg" width="90mm" height="90mm" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 90 90">'
        f'<image id="i" x="1.7" y="2.3" width="6.1" height="4.7" '
        f'preserveAspectRatio="{ratio}" transform="{dice.choice(_TRANSFORMS)}" '
        f'style="opacity:{dice.choice((1, 1, 0.4))}" '
        f'xlink:href="data:image/png;base64,{data}"/></svg>'.encode()
    )
    return svg.getroot().getElementById("i")


def _dot_by_dot(
    gray: Image.Image,
    visible: Image.Image | None,
    geometry: raster._ImageGeometry,
    transform: inkex.Transform,
    job: Job,
) -> list[Line]:
    """Compute the lines of an image with the rule written for one dot."""
    across = job.params["direction"] == "horizontal"
    count, length = geometry.rows, geometry.cols
    if not across:
        count, length = length, count
    lines: list[Line] = []
    for line in range(count):
        powers = []
        for dot in range(length):
            place = (dot, line) if across else (line, dot)
            is_clear = visible is not None and not visible.getpixel(place)
            low = 0.0 if is_clear else job.power_min
            share = 1.0 - gray.getpixel(place) / 255.0
            powers.append(int(low + share * (job.power_max - low)))
        runs, start = [], 0
        for power, group in itertools.groupby(powers):
            end = start + len(list(group))
            runs.append((start, end, power))
            start = end
        while runs and runs[0][2] <= 0:
            runs.pop(0)
        while runs and runs[-1][2] <= 0:
            runs.pop()
        if not runs:
            continue
        if line % 2:
            runs = [(end, start, power) for start, end, power in reversed(runs)]
        points = []
        for edge in (runs[0][0], *(end for _start, end, _power in runs)):
            spot = (edge, line + 0.5) if across else (line + 0.5, edge)
            points.append(transform.apply_to_point(geometry.point(*spot)).to_tuple())
        lines.append((points, [0.0, *(float(power) for *_edges, power in runs)]))
    return lines


@pytest.mark.parametrize("dither", ["none", "floyd", "threshold"])
@pytest.mark.parametrize("name", _IMAGES)
def test_lines_are_exactly_those_of_the_dots(
    name: str, dither: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not a single coordinate or S value may change, even by a rounding."""
    kept: dict[str, object] = {}
    for step in ("_render", "_visible_dots"):
        original = getattr(raster, step)

        def record(*args: object, step: str = step, original=original) -> object:
            """Keep the bitmap made by a step."""
            kept[step] = original(*args)
            return kept[step]

        monkeypatch.setattr(raster, step, record)
    bitmap_lines = RasterProcessor._bitmap_lines

    def placed(self: RasterProcessor, *args: object) -> object:
        """Keep the place of the image."""
        kept["place"] = args[1:3]
        return bitmap_lines(self, *args)

    monkeypatch.setattr(RasterProcessor, "_bitmap_lines", placed)
    dice = random.Random(f"{name} {dither}")
    options = itertools.product(
        ("horizontal", "vertical"), (0, 50), (1.0, 1.8), (False, True)
    )
    for direction, power_min, gamma, invert in options:
        dpi = dice.choice((97, 254))
        job = Job(
            type=JobType.RASTER,
            power_min=power_min,
            power_max=dice.choice((1000, 777.5)),
            params={
                "dpi": dpi,
                "direction": direction,
                "gamma": gamma,
                "invert": invert,
                "dither": dither,
            },
        )
        found = RasterProcessor(dpi, direction).process_image_element(
            _element(_IMAGES[name], dice), _TO_MACHINE, job
        )
        expected = _dot_by_dot(
            kept["_render"], kept["_visible_dots"], *kept["place"], job
        )
        for _ in range(2):  # A second pass reads the lines again.
            assert [
                ([point.to_tuple() for point in line.points], line.powers)
                for line in found
            ] == expected
        assert bool(found) == bool(expected)


def test_lines_are_not_kept_in_memory() -> None:
    """An image of 4000 x 4000 dots took more than 4 GB."""
    noise = np.random.default_rng(1).integers(0, 256, (400, 400), np.uint8)
    job = Job(type=JobType.RASTER, power_max=1000)
    lines = RasterProcessor(254).process_page(
        Image.fromarray(noise).convert("RGBA"), 40, 40, job
    )
    tracemalloc.start()
    points = sum(len(line.points) for line in lines)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert points > 150_000
    assert peak < 1_000_000
