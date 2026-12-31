"""Work done by Inkscape on the layers before the G-code is written.

Kerf compensation and whole-layer bitmaps need Inkscape. They are prepared
for all the layers first, so that a failure never leaves a partial G-code file.
"""

import logging
from typing import Dict, List, Tuple

import inkex
from inkex.command import ProgramRunError
from lxml import etree
from PIL import Image

from constants import COORD_PRECISION
from debug_utils import debug_output
from geometry.extractor import PathExtractor, flatten_path
from geometry.nesting import find_containers
from geometry.offset import OffsetRequest, has_uncut_part, offset_paths
from geometry.shared import drop_duplicates
from layer_shapes import LayerShapes
from models import DebugLevel
from models.job import Job, JobType
from models.layer import Layer
from models.machine import MachineSettings
from models.path import PathSegment, PathType
from raster.layer import render_layer
from translation import _

logger = logging.getLogger(__name__)

VisibleLayer = Tuple[Layer, inkex.Layer]
JobKey = Tuple[str, int]
"""Layer id and index among the active jobs of the layer."""


def renders_layer(job: Job) -> bool:
    """Tell whether a job engraves its whole layer as a bitmap.

    Args:
        job: Any job.

    Returns:
        True for a raster job set to the whole layer.
    """
    return job.type is JobType.RASTER and job.params.get("source") == "layer"


def kerf_width(job: Job, settings: MachineSettings) -> float:
    """Resolve the width of the cut.

    Args:
        job: Cut job.
        settings: Machine in use.

    Returns:
        Kerf of the job in mm, or else of the machine.
    """
    return float(job.params.get("kerf_width", 0.0)) or settings.kerf_width


def _cut_offset(job: Job, settings: MachineSettings) -> float:
    """Distance between the drawn line and the cut line.

    Args:
        job: Cut job.
        settings: Machine in use.

    Returns:
        Offset in mm, or 0 when it is below the output resolution.
    """
    kerf = kerf_width(job, settings) if job.params.get("kerf", True) else 0.0
    offset = job.offset + kerf / 2.0
    return offset if abs(offset) >= 10.0**-COORD_PRECISION else 0.0


def compensate_cuts(
    layers: List[VisibleLayer],
    shapes: LayerShapes,
    extractor: PathExtractor,
    settings: MachineSettings,
    directory: str,
) -> Dict[JobKey, List[PathSegment]]:
    """Offset the contours of every cut job that asks for it.

    Outlines grow and holes shrink, whether a hole belongs to the same
    object or not. Open paths stay on the line.

    Args:
        layers: Layers to export.
        shapes: Shapes of each layer.
        extractor: Reads the shapes in machine millimetres.
        settings: Machine in use.
        directory: Folder for the temporary files.

    Returns:
        Contours of the compensated jobs only.

    Raises:
        inkex.AbortExtension: If Inkscape fails.
    """
    cuts: Dict[JobKey, List[PathSegment]] = {}
    requests: List[OffsetRequest] = []
    targets: List[Tuple[Layer, JobKey, int]] = []
    for layer, elem in layers:
        for idx, job in enumerate(layer.active_jobs()):
            offset = _cut_offset(job, settings) if job.type is JobType.CUT else 0.0
            if not offset:
                continue
            key = (layer.layer_id, idx)
            paths, segments = _split_contours(shapes.painted(elem), extractor)
            if job.params.get("merge_lines", False):
                kept = drop_duplicates(segments)
                paths = [paths[i] for i in kept]
                segments = [segments[i] for i in kept]
            cuts[key] = segments
            for position, outers in enumerate(find_containers(segments)):
                if segments[position].path_type is PathType.CLOSED:
                    distance = -offset if len(outers) % 2 else offset
                    requests.append(OffsetRequest(paths[position], distance))
                    targets.append((layer, key, position))
    try:
        results = offset_paths(requests, directory)
    except ProgramRunError as exc:
        logger.error("Inkscape exited with code %s", exc.returncode)
        raise inkex.AbortExtension(
            _(
                "Inkscape failed while applying the kerf compensation. No "
                "G-code was written."
            )
        ) from exc

    replaced: Dict[Tuple[JobKey, int], List[PathSegment]] = {}
    too_small: Dict[str, List[str]] = {}
    uncut: Dict[str, List[str]] = {}
    for (layer, key, position), path, request in zip(targets, results, requests):
        source = cuts[key][position]
        if path is None:
            too_small.setdefault(layer.label, []).append(source.element_id)
            continue
        replaced[key, position] = flatten_path(
            path, source.element_id, source.element_type, extractor.curve_precision
        )
        if has_uncut_part(source, replaced[key, position], request.distance):
            uncut.setdefault(layer.label, []).append(source.element_id)
    _warn_too_small(too_small, settings)
    _warn_uncut(uncut, settings)
    return {
        key: [
            segment
            for position, source in enumerate(segments)
            for segment in replaced.get((key, position), [source])
        ]
        for key, segments in cuts.items()
    }


def render_layers(
    layers: List[VisibleLayer], document: etree._ElementTree, directory: str
) -> Dict[JobKey, Image.Image]:
    """Render the layers engraved as a whole.

    Args:
        layers: Layers to export.
        document: Prepared SVG document, left unchanged.
        directory: Folder for the temporary files.

    Returns:
        Page-sized bitmap of each such job.

    Raises:
        inkex.AbortExtension: If Inkscape fails.
    """
    bitmaps: Dict[JobKey, Image.Image] = {}
    for layer, _elem in layers:
        for idx, job in enumerate(layer.active_jobs()):
            if not renders_layer(job):
                continue
            try:
                bitmaps[layer.layer_id, idx] = render_layer(
                    document,
                    layer.layer_id,
                    int(job.params.get("dpi", 300)),
                    directory,
                )
            except ProgramRunError as exc:
                logger.error("Inkscape exited with code %s", exc.returncode)
                raise inkex.AbortExtension(
                    _(
                        "Inkscape failed while rendering layer '{layer}'. No G-code "
                        "was written."
                    ).format(layer=layer.label)
                ) from exc
    return bitmaps


def _split_contours(
    shapes: List[inkex.ShapeElement], extractor: PathExtractor
) -> Tuple[List[inkex.Path], List[PathSegment]]:
    """List the contours of some shapes, with and without their curves.

    Args:
        shapes: Shapes of a layer.
        extractor: Reads the shapes in machine millimetres.

    Returns:
        Paths and matching polylines, in machine millimetres.
    """
    paths: List[inkex.Path] = []
    segments: List[PathSegment] = []
    for shape in shapes:
        for path in extractor.machine_path(shape).break_apart():
            for segment in flatten_path(
                path,
                shape.get("id") or "",
                shape.tag_name or "unknown",
                extractor.curve_precision,
            ):
                paths.append(path)
                segments.append(segment)
    return paths, segments


def list_names(names: List[str]) -> str:
    """List object names in a message, the first ones only if they are many.

    Args:
        names: Names, repeated or not.

    Returns:
        Names separated by commas.
    """
    unique = list(dict.fromkeys(names))
    listed = ", ".join(unique[:10])
    if len(unique) > 10:
        listed = _("{names} and {count} more").format(
            names=listed, count=len(unique) - 10
        )
    return listed


def _warn_too_small(
    names: Dict[str, List[str]], settings: MachineSettings
) -> None:
    """Warn about contours that the offset would erase.

    Args:
        names: Object names per layer label.
        settings: Machine in use, for the message level.
    """
    for label, objects in names.items():
        debug_output(
            settings,
            _(
                "Layer '{layer}': too small for the kerf compensation, cut on the "
                "line: {names}."
            ).format(layer=label, names=list_names(objects)),
            DebugLevel.WARNING,
        )


def _warn_uncut(names: Dict[str, List[str]], settings: MachineSettings) -> None:
    """Warn about contours that are only cut in part.

    Args:
        names: Object names per layer label.
        settings: Machine in use, for the message level.
    """
    for label, objects in names.items():
        debug_output(
            settings,
            _(
                "Layer '{layer}': a part of these objects is not cut, because it is "
                "narrower than the kerf or lies inside lines that cross: {names}."
            ).format(layer=label, names=list_names(objects)),
            DebugLevel.WARNING,
        )

