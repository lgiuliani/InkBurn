"""G-code export extension for InkBurn.

Reads layer/job configuration from SVG ``data-job-X`` attributes,
processes each visible layer's active jobs in order, and streams a
single ``.nc`` file with GRBL 1.1 compatible G-code next to the SVG.
"""

import logging
import subprocess
from collections.abc import Iterator
from pathlib import Path
from sys import platform
from typing import Dict, FrozenSet, List, Optional, Tuple

import inkex
from PIL import Image
from inkex.command import ProgramRunError, inkscape, write_svg
from inkex.transforms import BoundingBox, Transform, Vector2d

from constants import ARC_CURVE_PRECISION, COORD_PRECISION, CURVE_PRECISION
from debug_utils import debug_output
from gcode.estimator import format_duration
from gcode.generator import GCodeGenerator
from geometry.extractor import PathExtractor, flatten_path
from geometry.hatching import generate_hatch_lines_for_polygons
from geometry.nesting import find_containers, order_inner_first
from geometry.offset import OffsetRequest, offset_paths
from geometry.optimizer import PathOptimizer
from geometry.scanning import adjust_scan_line, overscan_distance, scan_offset
from geometry.shared import drop_duplicates, merge_shared_lines
from geometry.tabs import add_tabs
from geometry.units import document_to_machine
from models import DebugLevel
from models.job import Job, JobType
from models.layer import Layer
from models.limits import job_warnings
from models.machine import Origin
from models.path import OptimizationMetrics, PathSegment, PathType
from persistence.preferences import load_machine_settings
from persistence.svg_io import load_layers
from raster.layer import render_layer
from raster.processor import RasterProcessor
from svg_layers import (
    get_image_elements,
    get_object_name,
    is_visible,
    iter_clip_owners,
    iter_visible_shapes,
)
from svg_style import (
    apply_fill_power_to_hatch,
    fill_rule,
    has_visible_fill,
    polygons_svg_bbox,
)

logger = logging.getLogger(__name__)

_TYPES_TO_PATH = (
    "rect", "circle", "ellipse", "line", "polyline", "polygon", "text",
)
_PREPARE_ACTIONS = (
    "unlock-all",
    # Selecting nested clones directly corrupts the memory of Inkscape 1.4.3.
    "select-all:layers",
    "clone-unlink-recursively",
    "select-clear",
    # Flow roots contain rectangles, so they are converted on their own.
    "select-by-element:flowRoot",
    "object-to-path",
    "select-clear",
    *(f"select-by-element:{name}" for name in _TYPES_TO_PATH),
    "object-to-path",
    "export-overwrite",
    "export-do",
)
"""Inkscape actions run on a temporary copy before reading the shapes."""

ShapeSegments = Tuple[inkex.ShapeElement, List[PathSegment]]
VisibleLayer = Tuple[Layer, inkex.Layer]
JobKey = Tuple[str, int]
"""Layer id and index among the active jobs of the layer."""

_ALL_JOBS = frozenset(JobType)
_LINE_JOBS = frozenset({JobType.CUT, JobType.CONTOUR})
"""Jobs that follow the lines of the drawing."""


def _open_file(filename: Path) -> None:
    """Open a file with the system default application.

    Args:
        filename: Path to the file to open.
    """
    if platform == "win32":
        from os import startfile  # type: ignore[attr-defined]

        startfile(filename)
    else:
        opener = "open" if platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, str(filename)])


def _renders_layer(job: Job) -> bool:
    """Tell whether a job engraves its whole layer as a bitmap.

    Args:
        job: Any job.

    Returns:
        True for a raster job set to the whole layer.
    """
    return job.type is JobType.RASTER and job.params.get("source") == "layer"


def _exported_elements(
    elem: inkex.Layer, jobs: List[Job]
) -> Iterator[inkex.BaseElement]:
    """Yield each object of a layer that at least one job engraves.

    Args:
        elem: SVG element of the layer.
        jobs: Active jobs of the layer.

    Yields:
        Visible shapes and images, once each.
    """
    types = {job.type for job in jobs}
    if any(map(_renders_layer, jobs)):
        # A bitmap shows the strokes too, like a cut follows every contour.
        types |= {JobType.CUT}
    follows_lines = bool(types & _LINE_JOBS)
    if follows_lines or JobType.FILL in types:
        for shape in iter_visible_shapes(elem):
            if follows_lines or has_visible_fill(shape):
                yield shape
    if JobType.RASTER in types:
        yield from get_image_elements(elem)


class ExportGCode(inkex.OutputExtension):
    """Inkscape extension that exports SVG layers/jobs to G-code.

    Layers are processed in Layers-panel order (topmost first). For each
    visible layer, active jobs are executed in their defined order, unless
    cuts are kept for the end.
    """

    def __init__(self) -> None:
        """Initialize exporter."""
        super().__init__()
        self._settings = load_machine_settings()
        self._generator = GCodeGenerator(self._settings)
        self._machine_transform = Transform()
        self._extractor = PathExtractor(self._machine_transform)
        self._offset_cuts: Dict[JobKey, List[PathSegment]] = {}
        self._bitmaps: Dict[JobKey, Image.Image] = {}
        self._max_overscan = 0.0
        self._overscan_unavailable = False

    def save(self, stream: object) -> None:
        """Generate the G-code file next to the SVG document.

        The SVG itself is never written: only a preprocessed in-memory
        copy is read.

        Args:
            stream: Inkscape output stream (unused; G-code goes to a file).

        Raises:
            inkex.AbortExtension: If the document has never been saved or
                Inkscape cannot prepare it.
        """
        document_path = self.document_path()
        if not document_path:
            raise inkex.AbortExtension(
                "Please save the SVG document first: the G-code file is "
                "written next to it."
            )

        self.preprocess()
        svg = self.document.getroot()
        self._machine_transform = document_to_machine(svg)
        self._extractor = PathExtractor(
            self._machine_transform, self._curve_precision
        )

        layers, elements = load_layers(svg)
        visible = [
            (layer, elements[layer.layer_id])
            for layer in layers
            if is_visible(elements[layer.layer_id])
        ]
        origin = self._origin(svg, visible)
        self._offset_cuts = self._compensate_cuts(visible)
        self._bitmaps = self._render_layers(visible)

        output_path = Path(document_path).with_suffix(".nc")
        total_metrics = OptimizationMetrics()
        with output_path.open("w", encoding="utf-8", newline="\n") as out:
            self._generator = GCodeGenerator(self._settings, out, origin)
            self._generator.add_header(document_name=Path(document_path).stem)
            self._export_layers(visible, total_metrics)
            self._generator.add_footer()

        self._warn_motion_limits()
        self._report_job()
        logger.info("G-code written to %s", output_path)
        self._log_optimization_summary(total_metrics)
        if self._settings.autolaunch:
            try:
                _open_file(output_path)
            except OSError as exc:
                debug_output(
                    self._settings,
                    f"G-code saved to {output_path}, but it could not be "
                    f"opened automatically: {exc}",
                    DebugLevel.WARNING,
                )

    @property
    def _curve_precision(self) -> float:
        """Flattening tolerance in mm, finer when arcs replace the moves."""
        return ARC_CURVE_PRECISION if self._settings.arcs else CURVE_PRECISION

    def preprocess(self) -> None:
        """Unlink clones and convert objects to paths in a temporary copy.

        Replaces the inkex version, which unlinks clones after the path
        conversion: Inkscape 1.4.3 crashes when the original of a clone has
        just been converted.

        Raises:
            inkex.AbortExtension: If Inkscape fails, since the G-code would
                lack every text and clone.
        """
        copy = Path(self.tempdir) / "input.svg"
        write_svg(self.document, str(copy))
        try:
            inkscape(str(copy), actions=";".join(_PREPARE_ACTIONS))
        except ProgramRunError as exc:
            logger.error("Inkscape exited with code %s", exc.returncode)
            raise inkex.AbortExtension(
                "Inkscape failed while converting the document to paths. No "
                "G-code was written, because texts and clones would be missing."
            ) from exc
        with copy.open("rb") as stream:
            self.document = inkex.load_svg(stream)
        self.svg = self.document.getroot()

    # ------------------------------------------------------------------
    # Layer processing
    # ------------------------------------------------------------------

    def _origin(
        self, svg: inkex.SvgDocumentElement, layers: List[VisibleLayer]
    ) -> Vector2d:
        """Locate the machine zero on the page.

        Args:
            svg: Root element of the prepared document.
            layers: Layers to export.

        Returns:
            Point in page millimetres (the page corner for an empty drawing).
        """
        origin = self._settings.origin
        if origin is Origin.PAGE_CORNER:
            return Vector2d(0.0, 0.0)
        if origin is Origin.PAGE_CENTER:
            return Vector2d(
                svg.to_dimensional(svg.viewport_width, "mm") / 2.0,
                svg.to_dimensional(svg.viewport_height, "mm") / 2.0,
            )
        box = BoundingBox()
        for layer, elem in layers:
            for exported in _exported_elements(elem, layer.active_jobs()):
                transform = self._machine_transform @ exported.composed_transform()
                box += exported.path.transform(transform).bounding_box()
        if not box:
            return Vector2d(0.0, 0.0)
        if origin is Origin.DRAWING_CENTER:
            return box.center
        return Vector2d(box.left, box.top)

    def _kerf_width(self, job: Job) -> float:
        """Width of the cut in mm: the one of the job, or else of the machine."""
        return float(job.params.get("kerf_width", 0.0)) or self._settings.kerf_width

    def _cut_offset(self, job: Job) -> float:
        """Distance between the drawn line and the cut line.

        Args:
            job: Cut job.

        Returns:
            Offset in mm, or 0 when it is below the output resolution.
        """
        kerf = self._kerf_width(job) if job.params.get("kerf", True) else 0.0
        offset = job.offset + kerf / 2.0
        return offset if abs(offset) >= 10.0**-COORD_PRECISION else 0.0

    def _compensate_cuts(
        self, layers: List[VisibleLayer]
    ) -> Dict[JobKey, List[PathSegment]]:
        """Offset the contours of every cut job that asks for it.

        Outlines grow and holes shrink, whether a hole belongs to the same
        object or not. Open paths stay on the line.

        Args:
            layers: Layers to export.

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
                offset = self._cut_offset(job) if job.type is JobType.CUT else 0.0
                if not offset:
                    continue
                key = (layer.layer_id, idx)
                paths, segments = self._split_contours(elem)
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
            results = offset_paths(requests, self.tempdir)
        except ProgramRunError as exc:
            logger.error("Inkscape exited with code %s", exc.returncode)
            raise inkex.AbortExtension(
                "Inkscape failed while applying the kerf compensation. No "
                "G-code was written."
            ) from exc

        replaced: Dict[Tuple[JobKey, int], List[PathSegment]] = {}
        too_small: Dict[str, List[str]] = {}
        for (layer, key, position), path in zip(targets, results):
            source = cuts[key][position]
            if path is None:
                too_small.setdefault(layer.label, []).append(source.element_id)
                continue
            replaced[key, position] = flatten_path(
                path, source.element_id, source.element_type, self._curve_precision
            )
        self._warn_too_small(too_small)
        return {
            key: [
                segment
                for position, source in enumerate(segments)
                for segment in replaced.get((key, position), [source])
            ]
            for key, segments in cuts.items()
        }

    def _render_layers(
        self, layers: List[VisibleLayer]
    ) -> Dict[JobKey, Image.Image]:
        """Render the layers engraved as a whole.

        Args:
            layers: Layers to export.

        Returns:
            Page-sized bitmap of each such job.

        Raises:
            inkex.AbortExtension: If Inkscape fails.
        """
        bitmaps: Dict[JobKey, Image.Image] = {}
        for layer, _elem in layers:
            for idx, job in enumerate(layer.active_jobs()):
                if not _renders_layer(job):
                    continue
                try:
                    bitmaps[layer.layer_id, idx] = render_layer(
                        self.document,
                        layer.layer_id,
                        int(job.params.get("dpi", 300)),
                        self.tempdir,
                    )
                except ProgramRunError as exc:
                    logger.error("Inkscape exited with code %s", exc.returncode)
                    raise inkex.AbortExtension(
                        f"Inkscape failed while rendering layer '{layer.label}'. "
                        "No G-code was written."
                    ) from exc
        return bitmaps

    def _split_contours(
        self, elem: inkex.Layer
    ) -> Tuple[List[inkex.Path], List[PathSegment]]:
        """List the contours of a layer, with and without their curves.

        Args:
            elem: SVG element of the layer.

        Returns:
            Paths and matching polylines, in machine millimetres.
        """
        paths: List[inkex.Path] = []
        segments: List[PathSegment] = []
        for shape in iter_visible_shapes(elem):
            for path in self._extractor.machine_path(shape).break_apart():
                for segment in flatten_path(
                    path,
                    shape.get("id") or "",
                    shape.tag_name or "unknown",
                    self._curve_precision,
                ):
                    paths.append(path)
                    segments.append(segment)
        return paths, segments

    def _warn_too_small(self, names: Dict[str, List[str]]) -> None:
        """Warn about contours that the offset would erase.

        Args:
            names: Object names per layer label.
        """
        for label, objects in names.items():
            unique = list(dict.fromkeys(objects))
            more = f" and {len(unique) - 10} more" if len(unique) > 10 else ""
            debug_output(
                self._settings,
                f"Layer '{label}': too small for the kerf compensation, cut on "
                f"the line: {', '.join(unique[:10])}{more}.",
                DebugLevel.WARNING,
            )

    def _export_layers(
        self, layers: List[VisibleLayer], total_metrics: OptimizationMetrics
    ) -> None:
        """Run the jobs of all layers, keeping cuts for the end if asked.

        Args:
            layers: Visible layers, topmost first.
            total_metrics: Metrics updated in place.
        """
        for layer, elem in layers:
            self._warn_ignored_clips(layer, elem)
            for warning in job_warnings(layer.jobs, self._settings):
                debug_output(
                    self._settings,
                    f"Layer '{layer.label}': {warning}, which is used instead.",
                    DebugLevel.WARNING,
                )
        phases = [_ALL_JOBS]
        if self._settings.cut_last:
            cuts = frozenset({JobType.CUT})
            phases = [_ALL_JOBS - cuts, cuts]
        for job_types in phases:
            for layer, elem in layers:
                self._process_layer(layer, elem, total_metrics, job_types)

    def _process_layer(
        self,
        layer: Layer,
        elem: inkex.Layer,
        total_metrics: OptimizationMetrics,
        job_types: FrozenSet[JobType] = _ALL_JOBS,
    ) -> None:
        """Process the active jobs of a single layer.

        Args:
            layer: Layer model.
            elem: SVG element of the layer.
            total_metrics: Metrics updated in place.
            job_types: Types of the jobs to run now.
        """
        self._extractor.clear_cache()
        for idx, job in enumerate(layer.active_jobs()):
            if job.type not in job_types:
                continue
            match job.type:
                case JobType.CUT | JobType.CONTOUR:
                    segments = self._cut_segments(layer, elem, idx, total_metrics)
                case JobType.FILL:
                    segments = self._fill_segments(layer, elem, job, total_metrics)
                case JobType.RASTER:
                    segments = self._raster_segments(layer, elem, idx)
            if job.type not in _LINE_JOBS:
                segments = self._adjust_scan_lines(segments, job)
            if segments:
                self._generator.add_comment(f"Layer: {layer.label}")
                self._generator.add_job(segments, job, idx)

    def _adjust_scan_lines(
        self, segments: List[PathSegment], job: Job
    ) -> List[PathSegment]:
        """Apply overscan and line shift to the lines of a fill or raster job.

        Overscan needs GRBL laser mode: with ``$32=0`` the head stops at
        each power change anyway.

        Args:
            segments: Ordered scan lines.
            job: Fill or raster job.

        Returns:
            Adjusted scan lines, in the same order.
        """
        speed = self._settings.clamp_speed(job.speed)
        overscan = 0.0
        if segments and self._settings.laser_mode and job.params.get("overscan", True):
            overscan = overscan_distance(speed, self._settings.acceleration)
            self._max_overscan = max(self._max_overscan, overscan)
            self._overscan_unavailable |= self._settings.acceleration <= 0
        offset = scan_offset(self._settings.scan_offsets, speed)
        return [
            adjust_scan_line(segment, job.power_max, overscan, offset)
            for segment in segments
        ]

    def _warn_motion_limits(self) -> None:
        """Warn about missing overscan and moves outside the work area."""
        settings = self._settings
        if self._overscan_unavailable:
            debug_output(
                settings,
                "Overscan is off because the acceleration is unknown: enter the "
                "lowest of $120 and $121 in Machine Settings.",
                DebugLevel.WARNING,
            )
        bounds = self._generator.bounds
        if settings.origin is not Origin.PAGE_CORNER:
            self._warn_oversize()
        elif bounds.exceeds(settings.work_width, settings.work_height):
            debug_output(
                settings,
                f"The head leaves the work area: X {bounds.x_min:.2f} to "
                f"{bounds.x_max:.2f} mm, Y {bounds.y_min:.2f} to "
                f"{bounds.y_max:.2f} mm (overscan: up to "
                f"{self._max_overscan:.2f} mm). Move the drawing or lower the "
                "engraving speed.",
                DebugLevel.WARNING,
            )

    def _warn_oversize(self) -> None:
        """Warn when the moves cannot fit in the work area.

        With a zero inside the work area, negative positions are normal and
        only the overall size can be checked.
        """
        width, height = self._settings.work_width, self._settings.work_height
        bounds = self._generator.bounds
        if (0 < width < bounds.width) or (0 < height < bounds.height):
            debug_output(
                self._settings,
                f"The job needs {bounds.width:.2f} x {bounds.height:.2f} mm, "
                f"more than the work area (overscan: up to "
                f"{self._max_overscan:.2f} mm).",
                DebugLevel.WARNING,
            )

    def _report_job(self) -> None:
        """Show the size of the job and its estimated duration."""
        burnt, head = self._generator.burn_bounds, self._generator.bounds
        if burnt.is_empty:
            debug_output(
                self._settings,
                "Nothing to engrave or cut: check that visible layers have an "
                "active job.",
                DebugLevel.WARNING,
            )
            return
        approximate = "" if self._settings.acceleration > 0 else " at least"
        debug_output(
            self._settings,
            f"Size: {burnt.width:.1f} x {burnt.height:.1f} mm "
            f"(X {burnt.x_min:.1f} to {burnt.x_max:.1f}, "
            f"Y {burnt.y_min:.1f} to {burnt.y_max:.1f})\n"
            f"Head moves: X {head.x_min:.1f} to {head.x_max:.1f}, "
            f"Y {head.y_min:.1f} to {head.y_max:.1f}\n"
            f"Estimated time:{approximate} "
            f"{format_duration(self._generator.duration)}",
            DebugLevel.WARNING,
        )

    def _warn_ignored_clips(self, layer: Layer, elem: inkex.Layer) -> None:
        """Warn once per clip or mask that the active jobs will ignore.

        Args:
            layer: Layer about to be exported.
            elem: SVG element of the layer.
        """
        clipped: Dict[inkex.BaseElement, List[str]] = {}
        # Whole-layer bitmaps are rendered with their clips and masks.
        jobs = [job for job in layer.active_jobs() if not _renders_layer(job)]
        for exported in _exported_elements(elem, jobs):
            for owner in iter_clip_owners(exported):
                clipped.setdefault(owner, []).append(get_object_name(exported))
        for owner, names in clipped.items():
            debug_output(
                self._settings,
                f"Layer '{layer.label}': the clip or mask set on "
                f"'{get_object_name(owner)}' is ignored; engraved in full: "
                f"{', '.join(names)}.",
                DebugLevel.WARNING,
            )

    def _cut_segments(
        self,
        layer: Layer,
        elem: inkex.Layer,
        job_index: int,
        total_metrics: OptimizationMetrics,
    ) -> List[PathSegment]:
        """Build the ordered lines of a cut or contour job."""
        job = layer.active_jobs()[job_index]
        segments = self._offset_cuts.get((layer.layer_id, job_index))
        if segments is None:
            segments = [
                segment
                for shape in iter_visible_shapes(elem)
                for segment in self._extractor.extract_from_element(shape)
            ]
        # The beam also eats half of its width at each end of a tab.
        tab_width = float(job.params.get("tab_width", 0.5)) + self._kerf_width(job)
        segments = [
            add_tabs(
                segment, int(job.params.get("tabs", 0)), tab_width, job.power_max
            )
            for segment in segments
        ]
        containers = find_containers(segments)
        if job.params.get("merge_lines", False):
            segments, containers = self._merge_lines(
                segments, containers, job.power_max, layer.label
            )
        if not self._settings.path_optimization:
            return order_inner_first(segments, containers)
        return self._optimize_segments(
            segments, layer.label, total_metrics, containers
        )

    def _merge_lines(
        self,
        segments: List[PathSegment],
        containers: List[List[int]],
        power: float,
        label: str,
    ) -> Tuple[List[PathSegment], List[List[int]]]:
        """Cut only once the lines shared by several contours.

        Args:
            segments: Contours of the job.
            containers: Contours around each one.
            power: S value of the job.
            label: Layer name, for the message.

        Returns:
            Remaining pieces, and the pieces each one must precede.
        """
        merged = merge_shared_lines(segments, power)
        pieces_of: Dict[int, List[int]] = {}
        for position, (source, _piece) in enumerate(merged):
            pieces_of.setdefault(source, []).append(position)
        pieces = [piece for _source, piece in merged]
        saved = sum(s.length for s in segments) - sum(p.length for p in pieces)
        debug_output(
            self._settings,
            f"Layer '{label}': {saved:.1f} mm of shared lines cut once",
            DebugLevel.INFO,
        )
        return pieces, [
            [
                position
                for outer in containers[source]
                for position in pieces_of.get(outer, [])
            ]
            for source, _piece in merged
        ]

    def _fill_segments(
        self,
        layer: Layer,
        elem: inkex.Layer,
        job: Job,
        total_metrics: OptimizationMetrics,
    ) -> List[PathSegment]:
        """Build the ordered hatch segments of a fill job."""
        groups = [
            (shape, self._extractor.extract_from_element(shape))
            for shape in iter_visible_shapes(elem)
            if has_visible_fill(shape)
        ]
        hatch_segments = self._build_hatch_segments(groups, job)
        if not hatch_segments:
            debug_output(
                self._settings,
                f"Layer '{layer.label}': no filled closed paths for fill job",
                DebugLevel.WARNING,
            )
        return self._optimize_segments(hatch_segments, layer.label, total_metrics)

    def _raster_segments(
        self,
        layer: Layer,
        elem: inkex.Layer,
        job_index: int,
    ) -> List[PathSegment]:
        """Build the scan-line segments of a raster job."""
        job = layer.active_jobs()[job_index]
        processor = RasterProcessor(
            dpi=int(job.params.get("dpi", 300)),
            direction=str(job.params.get("direction", "horizontal")),
        )
        bitmap = self._bitmaps.get((layer.layer_id, job_index))
        if bitmap is not None:
            svg = elem.root
            return processor.process_page(
                bitmap,
                svg.to_dimensional(svg.viewport_width, "mm"),
                svg.to_dimensional(svg.viewport_height, "mm"),
                job,
            )
        images = get_image_elements(elem)
        if not images:
            debug_output(
                self._settings,
                f"Layer '{layer.label}': no images for raster job. To engrave "
                "shapes and texts, set 'Engrave' to the whole layer.",
                DebugLevel.WARNING,
            )
            return []

        return [
            segment
            for image in images
            for segment in processor.process_image_element(
                image, self._machine_transform, job
            )
        ]

    # ------------------------------------------------------------------
    # Fill construction
    # ------------------------------------------------------------------

    def _build_hatch_segments(
        self,
        groups: List[ShapeSegments],
        job: Job,
    ) -> List[PathSegment]:
        """Build hatch segments from grouped filled shapes."""
        angle = float(job.params.get("angle", 45.0))
        spacing = float(job.params.get("spacing", 0.5))
        alternate = bool(job.params.get("alternate", True))
        sample_step = max(self._settings.resolution, min(spacing, 1.0))
        to_document = -self._machine_transform

        hatch_segments: List[PathSegment] = []
        for shape, segments in groups:
            polygons = [
                seg.points
                for seg in segments
                if seg.path_type is PathType.CLOSED and len(seg.points) >= 3
            ]
            if not polygons:
                continue

            bbox = polygons_svg_bbox(polygons, to_document)
            hatches = generate_hatch_lines_for_polygons(
                polygons,
                angle=angle,
                spacing=spacing,
                alternate=alternate,
                fill_rule=fill_rule(shape),
            )
            for hatch in hatches:
                hatch.element_id = shape.get("id") or "hatch"
                hatch.element_type = shape.tag_name or "hatch"
                apply_fill_power_to_hatch(
                    hatch, shape, job, to_document, bbox, sample_step
                )
            hatch_segments.extend(hatches)
        return hatch_segments

    # ------------------------------------------------------------------
    # Optimization / reporting
    # ------------------------------------------------------------------

    def _optimize_segments(
        self,
        segments: List[PathSegment],
        label: str,
        total_metrics: OptimizationMetrics,
        containers: Optional[List[List[int]]] = None,
    ) -> List[PathSegment]:
        """Optionally reorder segments, starting from the current head position."""
        if not self._settings.path_optimization or not segments:
            return segments

        optimizer = PathOptimizer(start_position=self._generator.position)
        optimized, metrics = optimizer.optimize(
            segments,
            enable_direction_optimization=self._settings.direction_optimization,
            containers=containers,
        )
        total_metrics.original_travel_distance += metrics.original_travel_distance
        total_metrics.optimized_travel_distance += metrics.optimized_travel_distance
        total_metrics.paths_reversed += metrics.paths_reversed

        debug_output(
            self._settings,
            f"Layer '{label}': travel reduced by {metrics.travel_savings:.1f}% "
            f"({metrics.paths_reversed} paths reversed)",
            DebugLevel.INFO,
        )
        return optimized

    def _log_optimization_summary(self, total_metrics: OptimizationMetrics) -> None:
        """Report a cumulative path optimization summary when available."""
        if total_metrics.original_travel_distance <= 0:
            return
        debug_output(
            self._settings,
            f"=== Optimization Summary ===\n"
            f"Travel reduced: {total_metrics.travel_savings:.1f}%\n"
            f"Original: {total_metrics.original_travel_distance:.1f}mm\n"
            f"Optimized: {total_metrics.optimized_travel_distance:.1f}mm\n"
            f"Paths reversed: {total_metrics.paths_reversed}",
            DebugLevel.INFO,
        )


if __name__ == "__main__":
    ExportGCode().run()
