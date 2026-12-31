"""Kerf compensation of compound paths, with the real Inkscape.

Each layer holds one drawing. The parts to keep are the areas inside an odd
number of its contours: the cut line must stay in the waste, at half the kerf.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import numpy as np
import pytest
from inkex.command import is_inkscape_available
from numpy.typing import NDArray

from export_prepare import compensate_cuts
from geometry.extractor import PathExtractor
from layer_shapes import LayerShapes
from geometry.units import document_to_machine
from models.machine import MachineSettings
from persistence.svg_io import load_layers
from test_offset_inkscape import Points, _along, _distances, _inside, _polylines

pytestmark = pytest.mark.skipif(
    not is_inkscape_available(), reason="needs Inkscape"
)

_OFFSET = 0.1
"""Half of the kerf, in mm."""

_PAGE = 50.0
_NEAR, _FAR = _OFFSET - 0.005, 4 * _OFFSET + 0.005


def _box(x: float, y: float, width: float, height: float) -> str:
    """Rectangle, as a part of a path."""
    return f"M {x} {y} h {width} v {height} h {-width} Z "


def _disc(x: float, y: float, radius: float) -> str:
    """Circle, as a part of a path."""
    arc = f"A {radius} {radius} 0 1 1"
    return f"M {x + radius} {y} {arc} {x - radius} {y} {arc} {x + radius} {y} Z "


_PLATE = _box(5, 5, 40, 40)
_STAR = "M 25 5 L 37 41 L 6 19 H 44 L 13 41 Z "
_EIGHT = "M 5 5 L 45 45 V 5 L 5 45 Z "
_CROSS = "M 20 10 H 21 V 20 H 30 V 21 H 21 V 30 H 20 V 21 H 10 V 20 H 20 Z "
_DUMBBELL = "M 10 10 H 20 V 14.95 H 30 V 10 H 40 V 20 H 30 V 15.05 H 20 V 20 H 10 Z "

_DRAWINGS: dict[str, tuple[list[str], int]] = {
    "two holes and an island": (
        [_PLATE + _box(10, 10, 12, 12) + _disc(35, 35, 5) + _box(13, 13, 5, 5)], 4
    ),
    "hole drawn the other way": ([_PLATE + "M 10 10 V 20 H 20 V 10 Z"], 2),
    "relative commands": (
        ["m 5 5 h 40 v 40 h -40 z m 5 5 h 10 v 10 h -10 z m 15 15 h 5 v 5 h -5 z"], 3
    ),
    "hole on the edge": ([_PLATE + _box(5, 15, 10, 10)], 2),
    "holes joined by a corner": ([_PLATE + _box(10, 10, 10, 10) + _box(20, 20, 10, 10)], 3),
    "holes with a common side": ([_PLATE + _box(10, 10, 10, 10) + _box(20, 10, 10, 10)], 3),
    "wall thinner than the kerf": (
        [_PLATE + _box(10, 10, 10, 10) + _box(20.1, 10, 10, 10)], 3
    ),
    "neck splits the hole": ([_PLATE + _DUMBBELL], 3),
    "cross-shaped hole": ([_PLATE + _CROSS], 2),
    "sharp hole": ([_PLATE + "M 10 25 L 40 21 V 29 Z"], 2),
    "circles in each other": (["".join(_disc(25, 25, r) for r in (20, 15, 10, 5, 1))], 5),
    "thin ring": ([_disc(25, 25, 20) + _disc(25, 25, 19.95)], 2),
    "separate objects": ([_PLATE, _box(10, 10, 10, 10), _disc(15, 15, 2)], 3),
    # A hole in these ones was taken for an outline, and cut larger.
    "hole in a star with crossing lines": ([_STAR + _disc(25, 25, 2)], 2),
    "hole in a figure of eight": ([_EIGHT + _disc(38, 25, 3)], 2),
    "separate hole in a figure of eight": ([_EIGHT, _disc(12, 25, 3)], 2),
}


def _material(points: Points, contours: list[Points]) -> NDArray[np.bool_]:
    """Tell which points belong to a part to keep."""
    return np.sum([_inside(points, [contour]) for contour in contours], axis=0) % 2 == 1


@pytest.fixture(scope="module")
def cuts(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[Points]]:
    """Cut lines of every drawing, from a single run of Inkscape."""
    root = inkex.SvgDocumentElement()
    root.set("width", f"{_PAGE}mm")
    root.set("height", f"{_PAGE}mm")
    root.set("viewBox", f"0 0 {_PAGE} {_PAGE}")
    job = json.dumps({"type": "cut", "params": {"kerf_width": 2 * _OFFSET}})
    for name, (paths, _count) in _DRAWINGS.items():
        layer = inkex.Layer.new(name, id=name.replace(" ", "-"))
        layer.set("data-job-0", job)
        for path in paths:
            layer.append(inkex.PathElement.new(path))
        root.append(layer)
    layers, elements = load_layers(root)
    results = compensate_cuts(
        [(layer, elements[layer.layer_id]) for layer in layers],
        LayerShapes(),
        PathExtractor(document_to_machine(root), 0.001),
        MachineSettings(),
        str(tmp_path_factory.mktemp("compound")),
    )
    return {
        layer.label: [
            np.array([(point.x, _PAGE - point.y) for point in segment.points])
            for segment in results[layer.layer_id, 0]
        ]
        for layer in layers
    }


@pytest.mark.parametrize("name", _DRAWINGS)
def test_cut_stays_in_the_waste(name: str, cuts: dict[str, list[Points]]) -> None:
    """Outlines grow, holes shrink, and no contour is lost or added."""
    paths, count = _DRAWINGS[name]
    drawn = [line for path in paths for line in _polylines(inkex.Path(path))]
    cut = cuts[name]
    assert len(cut) == count
    points = _along(cut)
    distances = _distances(points, drawn)
    assert distances.min() >= _NEAR and distances.max() <= _FAR
    assert not _material(points, drawn).any()

    random = np.random.default_rng(0)
    around = _along(drawn)
    points = np.concatenate([
        random.uniform(0, _PAGE, (1500, 2)),
        around + random.normal(0, _OFFSET, around.shape),
    ])
    kept, distances = _material(points, drawn), _distances(points, drawn)
    left = _material(points, cut)
    assert left[kept | (distances < _NEAR)].all()
    assert not left[~kept & (distances > _FAR)].any()
