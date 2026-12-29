"""Contour offset with Inkscape's own path operations.

A contour is offset by turning a stroke of twice the distance into a path,
then adding it to the filled contour (outwards) or removing it (inwards).
"""

import logging
from dataclasses import dataclass
from pathlib import Path as FilePath
from typing import List, Optional

import inkex
from inkex.command import inkscape, write_svg
from inkex.transforms import Transform

logger = logging.getLogger(__name__)

_DOCUMENT = b'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1000"/>'

_UNITS_PER_MM = 100.0
"""Working scale. At 1 unit per mm, Inkscape loses traced contours whose
edges are a fraction of a micrometre long."""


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
    """Offset closed contours in a single Inkscape run.

    Args:
        requests: Contours to offset.
        directory: Folder for the temporary files.

    Returns:
        New contour for each request, or ``None`` when it shrank to nothing.

    Raises:
        inkex.command.ProgramRunError: If Inkscape fails.
    """
    if not requests:
        return []
    root = inkex.load_svg(_DOCUMENT).getroot()
    strokes = ",".join(f"s{idx}" for idx in range(len(requests)))
    actions = [f"select-by-id:{strokes}", "object-stroke-to-path", "select-clear"]
    enlarge = Transform(scale=_UNITS_PER_MM)
    for idx, request in enumerate(requests):
        path = _without_arcs(request.path).transform(enlarge)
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

    svg_file = FilePath(directory) / "offset.svg"
    actions_file = FilePath(directory) / "offset-actions.txt"
    write_svg(root, str(svg_file))
    # A file avoids the command line length limit of Windows.
    actions_file.write_text(";".join(actions), encoding="utf-8")
    inkscape(str(svg_file), actions_file=str(actions_file))
    with svg_file.open("rb") as stream:
        result = inkex.load_svg(stream).getroot()
    logger.info("Offset %d contours", len(requests))
    return [_read(result, f"f{idx}") for idx in range(len(requests))]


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
