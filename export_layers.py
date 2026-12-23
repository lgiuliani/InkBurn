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
from typing import Dict, List, Tuple

import inkex
from inkex.command import ProgramRunError, inkscape, write_svg
from inkex.transforms import Transform

from debug_utils import debug_output
from gcode.generator import GCodeGenerator
from geometry.extractor import PathExtractor
from geometry.hatching import generate_hatch_lines_for_polygons
from geometry.optimizer import PathOptimizer
from geometry.scanning import adjust_scan_line, overscan_distance, scan_offset
from geometry.units import document_to_machine
from models import DebugLevel
from models.job import Job, JobType
from models.layer import Layer
from models.path import OptimizationMetrics, PathSegment, PathType
from persistence.preferences import load_machine_settings
from persistence.svg_io import load_layers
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
    if types & {JobType.CUT, JobType.FILL}:
        for shape in iter_visible_shapes(elem):
            if JobType.CUT in types or has_visible_fill(shape):
                yield shape
    if JobType.RASTER in types:
        yield from get_image_elements(elem)


class ExportGCode(inkex.OutputExtension):
    """Inkscape extension that exports SVG layers/jobs to G-code.

    Layers are processed in Layers-panel order (topmost first). For each
    visible layer, active jobs are executed in their defined order.
    """

    def __init__(self) -> None:
        """Initialize exporter."""
        super().__init__()
        self._settings = load_machine_settings()
        self._generator = GCodeGenerator(self._settings)
        self._machine_transform = Transform()
        self._extractor = PathExtractor(self._machine_transform)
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
        self._extractor = PathExtractor(self._machine_transform)

        output_path = Path(document_path).with_suffix(".nc")
        total_metrics = OptimizationMetrics()
        with output_path.open("w", encoding="utf-8", newline="\n") as out:
            self._generator = GCodeGenerator(self._settings, out)
            self._generator.add_header(document_name=Path(document_path).stem)
            layers, elements = load_layers(svg)
            for layer in layers:
                elem = elements.get(layer.layer_id)
                if elem is not None and is_visible(elem):
                    self._process_layer(layer, elem, total_metrics)
            self._generator.add_footer()

        self._warn_motion_limits()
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

    def _process_layer(
        self,
        layer: Layer,
        elem: inkex.Layer,
        total_metrics: OptimizationMetrics,
    ) -> None:
        """Process all active jobs for a single layer."""
        self._extractor.clear_cache()
        self._warn_ignored_clips(layer, elem)
        for idx, job in enumerate(layer.active_jobs()):
            match job.type:
                case JobType.CUT:
                    segments = self._cut_segments(layer, elem, job, total_metrics)
                case JobType.FILL:
                    segments = self._fill_segments(layer, elem, job, total_metrics)
                case JobType.RASTER:
                    segments = self._raster_segments(layer, elem, job)
            if job.type is not JobType.CUT:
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
        if bounds.exceeds(settings.work_width, settings.work_height):
            debug_output(
                settings,
                f"The head leaves the work area: X {bounds.x_min:.2f} to "
                f"{bounds.x_max:.2f} mm, Y {bounds.y_min:.2f} to "
                f"{bounds.y_max:.2f} mm (overscan: up to "
                f"{self._max_overscan:.2f} mm). Move the drawing or lower the "
                "engraving speed.",
                DebugLevel.WARNING,
            )

    def _warn_ignored_clips(self, layer: Layer, elem: inkex.Layer) -> None:
        """Warn once per clip or mask that the active jobs will ignore.

        Args:
            layer: Layer about to be exported.
            elem: SVG element of the layer.
        """
        clipped: Dict[inkex.BaseElement, List[str]] = {}
        for exported in _exported_elements(elem, layer.active_jobs()):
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
        job: Job,
        total_metrics: OptimizationMetrics,
    ) -> List[PathSegment]:
        """Build the ordered contour segments of a cut job."""
        if job.offset or self._settings.kerf_width:
            debug_output(
                self._settings,
                f"Layer '{layer.label}': contour offset / kerf compensation is "
                "not implemented yet; paths are cut on the line.",
                DebugLevel.WARNING,
            )
        segments = [
            segment
            for shape in iter_visible_shapes(elem)
            for segment in self._extractor.extract_from_element(shape)
        ]
        return self._optimize_segments(segments, layer.label, total_metrics)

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
        job: Job,
    ) -> List[PathSegment]:
        """Build the scan-line segments of a raster job."""
        images = get_image_elements(elem)
        if not images:
            debug_output(
                self._settings,
                f"Layer '{layer.label}': no images for raster job",
                DebugLevel.WARNING,
            )
            return []

        processor = RasterProcessor(
            dpi=int(job.params.get("dpi", 300)),
            direction=str(job.params.get("direction", "horizontal")),
        )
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
    ) -> List[PathSegment]:
        """Optionally reorder segments, starting from the current head position."""
        if not self._settings.path_optimization or not segments:
            return segments

        optimizer = PathOptimizer(start_position=self._generator.position)
        optimized, metrics = optimizer.optimize(
            segments,
            enable_direction_optimization=self._settings.direction_optimization,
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
