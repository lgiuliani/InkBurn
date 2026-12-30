"""Contour offset with Inkscape's own path operations.

A contour is offset by turning a stroke of twice the distance into a path,
then adding it to the filled contour (outwards) or removing it (inwards).
"""

import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import repeat
from pathlib import Path as FilePath
from typing import List, Optional

import inkex
import numpy as np
from inkex.command import inkscape, write_svg
from inkex.transforms import Transform
from numpy.typing import NDArray

from constants import COORD_PRECISION
from geometry.extractor import flatten_path
from models.path import PathSegment

logger = logging.getLogger(__name__)

_DOCUMENT = b'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1000"/>'

_UNITS_PER_MM = 100.0
"""Working scale. At 1 unit per mm, Inkscape loses traced contours whose
edges are a fraction of a micrometre long."""

_REMNANT_TOLERANCE = 0.005
"""Error in mm accepted on the distance of a contour, below the output resolution."""

_SMALLEST = 10.0**-COORD_PRECISION
"""Size in mm under which a contour is a single point in the G-code."""

_CORNER_REACH = 4.0
"""Offsets between a sharp corner and its cut, at most, as for the miter limit."""

_LEAST_LOSS = 0.5
"""Length in mm under which a part that is not cut is not worth a message."""

_RUN_SIZE = 250
"""Contours given to each run of Inkscape."""

_MOST_RUNS = 4
"""Runs of Inkscape at the same time, at most, to bound the memory."""

_BATCH = 100
"""Points measured at a time."""


@dataclass(frozen=True, slots=True)
class OffsetRequest:
    """One closed contour to offset.

    Attributes:
        path: Contour in machine millimetres.
        distance: Offset in mm, positive to enlarge the contour.
    """

    path: inkex.Path
    distance: float


def offset_paths(
    requests: List[OffsetRequest], directory: str
) -> List[Optional[inkex.Path]]:
    """Offset closed contours with Inkscape.

    The time of a run grows faster than its number of contours, so they are
    shared between small runs, a few of them at the same time.

    Args:
        requests: Contours to offset.
        directory: Folder for the temporary files.

    Returns:
        New contour for each request, or ``None`` when it shrank to nothing.

    Raises:
        inkex.command.ProgramRunError: If Inkscape fails.
    """
    parts = [
        requests[first : first + _RUN_SIZE]
        for first in range(0, len(requests), _RUN_SIZE)
    ]
    names = [f"offset-{number}" for number in range(len(parts))]
    with ThreadPoolExecutor(min(_MOST_RUNS, os.cpu_count() or 1)) as pool:
        results = list(pool.map(_offset_part, parts, names, repeat(directory)))
    logger.info("Offset %d contours in %d runs", len(requests), len(parts))
    return [path for part in results for path in part]


def _offset_part(
    requests: List[OffsetRequest], name: str, directory: str
) -> List[Optional[inkex.Path]]:
    """Offset some contours in a single Inkscape run.

    Args:
        requests: Contours to offset.
        name: Start of the names of the temporary files, different for each run.
        directory: Folder for these files.

    Returns:
        New contour for each request, or ``None`` when it shrank to nothing.

    Raises:
        inkex.command.ProgramRunError: If Inkscape fails.
    """
    root = inkex.load_svg(_DOCUMENT).getroot()
    strokes = ",".join(f"s{idx}" for idx in range(len(requests)))
    actions = [f"select-by-id:{strokes}", "object-stroke-to-path", "select-clear"]
    enlarge = Transform(scale=_UNITS_PER_MM)
    for idx, request in enumerate(requests):
        path = _close(_without_arcs(request.path)).transform(enlarge)
        width = 2.0 * abs(request.distance) * _UNITS_PER_MM
        root.append(_shape(f"f{idx}", path, "fill:#000;stroke:none"))
        root.append(
            _shape(
                f"s{idx}",
                path,
                f"fill:none;stroke:#000;stroke-width:{width:.4f};"
                "stroke-linejoin:miter;stroke-miterlimit:4",
            )
        )
        actions += [
            f"select-by-id:f{idx},s{idx}",
            "path-union" if request.distance > 0 else "path-difference",
            "select-clear",
        ]
    actions += ["export-overwrite", "export-do"]

    svg_file = FilePath(directory) / f"{name}.svg"
    actions_file = FilePath(directory) / f"{name}-actions.txt"
    write_svg(root, str(svg_file))
    # A file avoids the command line length limit of Windows.
    actions_file.write_text(";".join(actions), encoding="utf-8")
    inkscape(str(svg_file), actions_file=str(actions_file))
    with svg_file.open("rb") as stream:
        result = inkex.load_svg(stream).getroot()
    return [
        _drop_remnants(_read(result, f"f{idx}"), request)
        for idx, request in enumerate(requests)
    ]


def _drop_remnants(
    path: Optional[inkex.Path], request: OffsetRequest
) -> Optional[inkex.Path]:
    """Remove the contours left by a stroke wider than a round shape.

    The inner side of such a stroke turns over, which leaves a hole in it. A
    disc smaller than the offset then keeps a small contour instead of
    vanishing. A hole as wide as the kerf leaves specks, that would burn the
    same point several times.

    Args:
        path: Result of the path operations, if any.
        request: Contour and offset it comes from.

    Returns:
        Contours that can be cut and are really at the offset, or ``None`` without any.
    """
    if path is None:
        return None
    contours = path.break_apart()
    if len(contours) == 1 and _sticks_out(contours[0], request):
        return path
    lines = [
        np.array([(point.x, point.y) for point in segment.points])
        for segment in flatten_path(request.path, "", "path", _REMNANT_TOLERANCE / 5)
    ]
    starts = np.concatenate([line[:-1] for line in lines])
    steps = np.concatenate([np.diff(line, axis=0) for line in lines])
    kept = [
        contour
        for contour in contours
        if _size(contour) >= _SMALLEST
        and _reaches(contour, starts, steps, abs(request.distance))
    ]
    if len(kept) == len(contours):
        return path
    return inkex.Path([step for contour in kept for step in contour]) if kept else None


def _sticks_out(contour: inkex.Path, request: OffsetRequest) -> bool:
    """Tell quickly that an enlarged contour is at the offset.

    Args:
        contour: Only contour of the result.
        request: Contour and offset it comes from.

    Returns:
        True when a point is outside the bounding box of the drawn contour by the
        whole offset. False proves nothing.
    """
    drawn = request.path.bounding_box()
    if request.distance <= 0 or drawn is None:
        return False
    points = np.array([(point.x, point.y) for point in contour.end_points])
    low, high = points.min(axis=0), points.max(axis=0)
    margin = max(
        drawn.left - low[0], drawn.top - low[1], high[0] - drawn.right, high[1] - drawn.bottom
    )
    return bool(margin >= abs(request.distance) - _REMNANT_TOLERANCE)


def _size(contour: inkex.Path) -> float:
    """Largest side of the bounding box of a contour, in mm."""
    box = contour.bounding_box()
    return max(box.width, box.height) if box else 0.0


def _reaches(
    contour: inkex.Path,
    starts: NDArray[np.float64],
    steps: NDArray[np.float64],
    distance: float,
) -> bool:
    """Tell whether a contour gets as far as the offset from the drawn line.

    Args:
        contour: One contour of the result.
        starts: First point of each edge of the drawn line.
        steps: Vector of each of these edges.
        distance: Offset in mm, without its sign.

    Returns:
        False when all its points are nearer than the offset.
    """
    points = np.array([(point.x, point.y) for point in contour.end_points])
    return _is_beyond(points, starts, steps, distance - _REMNANT_TOLERANCE)


def _is_beyond(
    points: NDArray[np.float64],
    starts: NDArray[np.float64],
    steps: NDArray[np.float64],
    distance: float,
) -> bool:
    """Tell whether a point is at least at some distance from every edge.

    Args:
        points: ``(n, 2)`` points.
        starts: First point of each edge.
        steps: Vector of each edge.
        distance: Distance in mm.

    Returns:
        True as soon as one point is that far.
    """
    lengths = np.maximum((steps**2).sum(axis=1), np.finfo(float).tiny)
    for first in range(0, len(points), _BATCH):
        gaps = points[first : first + _BATCH, None] - starts
        places = np.clip((gaps * steps).sum(axis=2) / lengths, 0.0, 1.0)
        away = np.linalg.norm(gaps - places[..., None] * steps, axis=2).min(axis=1)
        if away.max() >= distance:
            return True
    return False


def has_uncut_part(
    drawn: PathSegment, cut: List[PathSegment], distance: float
) -> bool:
    """Tell whether a part of a contour has no cut line next to it.

    A slot or a neck narrower than the kerf disappears from the result, while
    the rest of the contour is cut.

    Args:
        drawn: Closed contour.
        cut: Lines that replace it.
        distance: Offset between them in mm.

    Returns:
        True when the missing part is long enough to matter. Sharp corners,
        which are always cut at some distance, do not count.
    """
    reach = max(_CORNER_REACH * abs(distance), _LEAST_LOSS)
    # Two points of neighbouring cells are never farther than the reach.
    cell = reach / math.sqrt(8.0)
    lines = [np.array([(p.x, p.y) for p in line.points]) for line in cut]
    points = _spread(np.array([(p.x, p.y) for p in drawn.points]), cell)
    corner = points.min(axis=0) - reach
    width = int(np.ptp(points[:, 0]) / cell) + 20
    near = np.concatenate([_spread(line, cell) for line in lines])
    rows = np.floor((near - corner) / cell).astype(np.int64) @ (1, width)
    around = [x + y * width for x in (-1, 0, 1) for y in (-1, 0, 1)]
    cells = np.floor((points - corner) / cell).astype(np.int64) @ (1, width)
    left = points[~np.isin(cells, np.unique(np.add.outer(rows, around)))]
    starts = np.concatenate([line[:-1] for line in lines])
    steps = np.concatenate([np.diff(line, axis=0) for line in lines])
    return _is_beyond(left, starts, steps, reach)


def _spread(line: NDArray[np.float64], step: float) -> NDArray[np.float64]:
    """Add points along a line.

    Args:
        line: ``(n, 2)`` points.
        step: Longest distance between two results in mm.

    Returns:
        Points of the line and others between them.
    """
    along = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])
    count = int(along[-1] / step) + 2
    places = np.union1d(along, np.linspace(0.0, along[-1], count))
    return np.stack([np.interp(places, along, axis) for axis in line.T], axis=1)


def _without_arcs(path: inkex.Path) -> inkex.Path:
    """Replace the elliptical arcs of a path by Bézier curves.

    Inkscape 1.4.4 outlines a large arc with an error that can reach the kerf:
    a disc of 80 mm then comes out in dozens of pieces.

    Args:
        path: Any path.

    Returns:
        Path of the same shape, without arcs.
    """
    result = inkex.Path()
    for step in path.to_absolute().proxy_iterator():
        if step.letter == "A":
            result.extend(step.to_curves())
        else:
            result.append(step.command)
    return result


def _close(path: inkex.Path) -> inkex.Path:
    """Join both ends of a contour drawn without a closing command.

    Inkscape would see an open line, and leave a notch in the corner where the
    contour starts.

    Args:
        path: One contour, whose ends are at the same place or nearly.

    Returns:
        The same contour, closed.
    """
    if path[-1].letter in "zZ":
        return path
    superpath = path.to_superpath()
    first, last = superpath[0][0], superpath[0][-1]
    if last[0] == last[1]:
        last[0] = list(first[1])
    last[1] = list(first[1])
    closed = superpath.to_path()
    if closed[-1].letter not in "zZ":
        closed.close()
    return closed


def _shape(name: str, path: inkex.Path, style: str) -> inkex.PathElement:
    """Build a path element.

    Args:
        name: Element id.
        path: Geometry.
        style: Inline CSS.

    Returns:
        New element.
    """
    element = inkex.PathElement()
    element.set("id", name)
    element.set("d", str(path))
    element.set("style", style)
    return element


def _read(root: inkex.SvgDocumentElement, name: str) -> Optional[inkex.Path]:
    """Read one result of the path operations.

    Args:
        root: Document written by Inkscape.
        name: Element id.

    Returns:
        Geometry in machine millimetres, or ``None`` when nothing is left.
    """
    element = root.getElementById(name)
    if element is None or not element.get("d"):
        return None
    shrink = Transform(scale=1.0 / _UNITS_PER_MM)
    return element.path.transform(shrink @ element.composed_transform())
