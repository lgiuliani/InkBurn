"""G-code export extension for InkBurn.

Reads layer/job configuration from SVG ``data-job-X`` attributes,
processes each visible layer's active jobs in order, and streams a
single ``.nc`` file with GRBL 1.1 compatible G-code next to the SVG.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from itertools import chain
from pathlib import Path
from sys import platform
from typing import Dict, FrozenSet, List, Optional, TextIO, Tuple

import inkex
from PIL import Image
from inkex.command import ProgramRunError, inkscape, write_svg
from inkex.transforms import BoundingBox, Transform, Vector2d

from constants import ARC_CURVE_PRECISION, CURVE_PRECISION, START_ROOM_TOLERANCE
from debug_utils import debug_output
from export_prepare import (
    JobKey,
    VisibleLayer,
    compensate_cuts,
    kerf_width,
    list_names,
    render_layers,
    renders_layer,
)
from gcode.estimator import format_duration
from gcode.generator import GCodeGenerator
from geometry.extractor import PathExtractor
from geometry.hatching import (
    FilledShape,
    generate_hatch_lines_for_polygons,
    generate_shared_rows,
    join_row,
)
from geometry.nesting import find_containers, order_inner_first
from geometry.optimizer import PathOptimizer
from geometry.scanning import adjust_scan_line, overscan_distance, scan_offset
from geometry.shared import merge_shared_lines
from geometry.tabs import add_tabs
from geometry.units import document_to_machine
from layer_shapes import LayerShapes
from models import DebugLevel
from models.document import DocumentSettings
from models.job import Job, JobType
from models.layer import Layer
from models.limits import job_warnings
from models.machine import MachineSettings, Origin
from models.path import (
    Lines,
    LineStream,
    OptimizationMetrics,
    PathSegment,
    distance,
)
from persistence.preferences import load_machine_settings
from persistence.svg_io import load_document_settings, load_layers
from raster.processor import RasterProcessor
from raster.source import UnreadableImageError, complete_link
from svg_layers import (
    get_image_elements,
    get_object_name,
    is_visible,
    iter_clip_owners,
)
from svg_style import (
    Fill,
    apply_fill_power_to_hatch,
    fill_rule,
    polygons_svg_bbox,
    read_fill,
)
from translation import _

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


@dataclass(frozen=True, slots=True)
class _FillSource:
    """Filled shape ready to be hatched.

    Attributes:
        shape: SVG element.
        outline: Contours in machine millimetres.
        fill: Color or gradient.
        to_shape: Machine millimetres to the user space of the shape.
    """

    shape: inkex.ShapeElement
    outline: FilledShape
    fill: Fill
    to_shape: Transform


_LISTED_COMMENTS = 5
"""Comments named in a message; every shape of a drawing can have one."""

_ALL_JOBS = frozenset(JobType)
_LINE_JOBS = frozenset({JobType.CUT, JobType.CONTOUR})
"""Jobs that follow the lines of the drawing."""


def _open_file(filename: Path) -> None:
    """Open a file with the system default application, without waiting for it.

    Args:
        filename: Path to the file to open.
    """
    if platform == "win32":
        from os import startfile  # type: ignore[attr-defined]

        startfile(filename)
    else:
        opener = "open" if platform == "darwin" else "xdg-open"
        # Popen would warn that the program is still running, and Inkscape shows it.
        os.posix_spawnp(opener, [opener, str(filename)], os.environ)


@contextmanager
def _replaced_when_complete(target: Path) -> Iterator[TextIO]:
    """Write a file under a temporary name until it is complete.

    A program cut short would leave the laser on, so an error keeps the
    previous file as it was.

    Args:
        target: Final path.

    Yields:
        Text stream to write to.

    Raises:
        inkex.AbortExtension: If another program locks the final file.
    """
    partial = target.with_name(f"{target.name}.part")
    try:
        with partial.open("w", encoding="utf-8", newline="\n") as out:
            yield out
        partial.replace(target)
    except PermissionError as exc:
        raise inkex.AbortExtension(
            _(
                "{file} cannot be written: {reason}. Close the program that uses it, "
                "or check the rights of the folder."
            ).format(file=target, reason=exc.strerror)
        ) from exc
    finally:
        partial.unlink(missing_ok=True)


def _exported_elements(
    elem: inkex.Layer, jobs: List[Job], shapes: LayerShapes
) -> Iterator[inkex.BaseElement]:
    """Yield each object of a layer that at least one job engraves.

    Args:
        elem: SVG element of the layer.
        jobs: Active jobs of the layer.
        shapes: Shapes of each layer.

    Yields:
        Visible shapes and images, once each.
    """
    types = {job.type for job in jobs}
    if any(map(renders_layer, jobs)):
        # A bitmap shows the strokes too, like a cut follows every contour.
        types |= {JobType.CUT}
    if types & _LINE_JOBS:
        yield from shapes.painted(elem)
    elif JobType.FILL in types:
        yield from shapes.filled(elem)
    if JobType.RASTER in types:
        yield from get_image_elements(elem)


def _is_clear_at(fill: Fill, to_shape: Transform, point: Vector2d) -> bool:
    """Tell whether a fill is transparent at a point in machine millimetres."""
    return fill.is_clear(to_shape.apply_to_point(point))


def _burns(hatch: PathSegment) -> bool:
    """Tell whether a line has a power that does not round to zero."""
    return max(hatch.powers or [hatch.power or 0.0]) >= 0.5


class ExportGCode(inkex.OutputExtension):
    """Inkscape extension that exports SVG layers/jobs to G-code.

    Layers are processed in Layers-panel order (topmost first). For each
    visible layer, active jobs are executed in their defined order, unless
    cuts are kept for the end.
    """

    def __init__(self) -> None:
        """Initialize exporter."""
        super().__init__()
        self._settings = MachineSettings()
        self._generator = GCodeGenerator(self._settings)
        self._machine_transform = Transform()
        self._extractor = PathExtractor(self._machine_transform)
        self._shapes = LayerShapes()
        self._offset_cuts: Dict[JobKey, List[PathSegment]] = {}
        self._bitmaps: Dict[JobKey, Image.Image] = {}
        self._max_overscan = 0.0
        self._overscan_unavailable = False

    def load_raw(self) -> None:
        """Load the settings, then the document.

        ``run()`` shows the errors raised here, not those of the constructor.
        """
        self._settings = load_machine_settings()
        super().load_raw()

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
                _(
                    "Please save the SVG document first: the G-code file is "
                    "written next to it."
                )
            )
        output_path = Path(document_path).with_suffix(".nc")
        self.write_gcode(output_path, Path(document_path).stem)
        if self._settings.autolaunch:
            try:
                _open_file(output_path)
            except OSError as exc:
                debug_output(
                    self._settings,
                    _(
                        "G-code saved to {file}, but it could not be opened "
                        "automatically: {reason}"
                    ).format(file=output_path, reason=exc),
                    DebugLevel.WARNING,
                )

    def write_gcode(self, output_path: Path, document_name: str) -> None:
        """Turn the document into a G-code file and report the result.

        Args:
            output_path: File to write, replaced only once it is complete.
            document_name: Name written in the header.

        Raises:
            inkex.AbortExtension: If Inkscape cannot prepare the document or
                the file cannot be written.
        """
        # Read before Inkscape replaces the document by a prepared copy.
        document = load_document_settings(
            self.document.getroot(), DocumentSettings.defaults(self._settings)
        )
        for message in document.rejected:
            debug_output(self._settings, message, DebugLevel.CRITICAL)
        self._settings = document.applied_to(self._settings)
        self.preprocess()
        svg = self.document.getroot()
        self._machine_transform = document_to_machine(svg)
        self._extractor = PathExtractor(
            self._machine_transform, self._curve_precision
        )
        self._shapes = LayerShapes()

        layers, elements = load_layers(svg)
        visible = [
            (layer, elements[layer.layer_id])
            for layer in layers
            if is_visible(elements[layer.layer_id])
        ]
        self._complete_image_links(visible)
        origin = self._origin(svg, visible)
        self._offset_cuts = compensate_cuts(
            visible, self._shapes, self._extractor, self._settings, self.tempdir
        )
        self._bitmaps = render_layers(visible, self.document, self.tempdir)

        total_metrics = OptimizationMetrics()
        with _replaced_when_complete(output_path) as out:
            self._generator = GCodeGenerator(self._settings, out, origin)
            self._generator.add_header(document_name=document_name)
            self._export_layers(visible, total_metrics)
            self._generator.add_footer()

        self._warn_motion_limits()
        self._warn_cleaned_comments()
        self._report_job()
        logger.info("G-code written to %s", output_path)
        self._log_optimization_summary(total_metrics)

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
                _(
                    "Inkscape failed while converting the document to paths. No "
                    "G-code was written, because texts and clones would be missing."
                )
            ) from exc
        with copy.open("rb") as stream:
            document = inkex.load_svg(stream)
        self.document, self.svg = document, document.getroot()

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
            for exported in _exported_elements(
                elem, layer.active_jobs(), self._shapes
            ):
                transform = self._machine_transform @ exported.composed_transform()
                box += exported.path.transform(transform).bounding_box()
        if not box:
            return Vector2d(0.0, 0.0)
        if origin is Origin.DRAWING_CENTER:
            return box.center
        return Vector2d(box.left, box.top)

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
            self._warn_unpainted(layer, elem)
            for message in layer.rejected:
                debug_output(
                    self._settings,
                    _("{message} This job is not in the G-code.").format(message=message),
                    DebugLevel.CRITICAL,
                )
            for warning in job_warnings(layer.jobs, self._settings):
                debug_output(
                    self._settings,
                    _("Layer '{layer}': {warning}, which is used instead.").format(
                        layer=layer.label, warning=warning
                    ),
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

    def _adjust_scan_lines(self, segments: Lines, job: Job) -> LineStream:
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
        return LineStream(
            lambda: (
                adjust_scan_line(segment, job.power_max, overscan, offset)
                for segment in segments
            )
        )

    def _warn_motion_limits(self) -> None:
        """Warn about missing overscan and moves outside the work area."""
        settings = self._settings
        if self._overscan_unavailable:
            debug_output(
                settings,
                _(
                    "Overscan is off because the acceleration is unknown: enter the "
                    "lowest of $120 and $121 in Settings, Machine tab."
                ),
                DebugLevel.WARNING,
            )
        bounds = self._generator.bounds
        if settings.origin is not Origin.PAGE_CORNER:
            self._warn_oversize()
            if settings.origin is Origin.DRAWING_CORNER:
                self._warn_start_room()
        elif bounds.exceeds(settings.work_width, settings.work_height):
            debug_output(
                settings,
                _(
                    "The head leaves the work area: X {x_min:.2f} to {x_max:.2f} mm, "
                    "Y {y_min:.2f} to {y_max:.2f} mm (overscan: up to "
                    "{overscan:.2f} mm). Move the drawing or lower the engraving "
                    "speed."
                ).format(
                    x_min=bounds.x_min,
                    x_max=bounds.x_max,
                    y_min=bounds.y_min,
                    y_max=bounds.y_max,
                    overscan=self._max_overscan,
                ),
                DebugLevel.WARNING,
            )

    def _warn_cleaned_comments(self) -> None:
        """Tell which comments differ from the names in the drawing."""
        comments = self._generator.cleaned_comments
        if not comments:
            return
        shown = comments[:_LISTED_COMMENTS]
        if len(comments) > len(shown):
            shown.append("…")
        debug_output(
            self._settings,
            _(
                "The characters ! ~ ? were removed from comments of the G-code, "
                "because GRBL runs them even there:\n{comments}"
            ).format(comments="\n".join(shown)),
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
                _(
                    "The job needs {width:.2f} x {height:.2f} mm, more than the work "
                    "area (overscan: up to {overscan:.2f} mm)."
                ).format(
                    width=bounds.width,
                    height=bounds.height,
                    overscan=self._max_overscan,
                ),
                DebugLevel.WARNING,
            )

    def _warn_start_room(self) -> None:
        """Warn when the head goes behind the corner of the drawing it starts from.

        The position of the head in the work area is unknown, so only the user
        can check that the overscan, or the kerf, has enough room.
        """
        bounds = self._generator.bounds
        left, below = max(0.0, -bounds.x_min), max(0.0, -bounds.y_min)
        if max(left, below) < START_ROOM_TOLERANCE:
            return
        debug_output(
            self._settings,
            _(
                "The head goes up to {left:.2f} mm to the left of the start point and "
                "{below:.2f} mm below it: leave this room before starting."
            ).format(left=left, below=below),
            DebugLevel.WARNING,
        )

    def _report_job(self) -> None:
        """Show the size of the job and its estimated duration."""
        burnt, head = self._generator.burn_bounds, self._generator.bounds
        if burnt.is_empty:
            debug_output(
                self._settings,
                _(
                    "Nothing to engrave or cut: check that visible layers have an "
                    "active job."
                ),
                DebugLevel.WARNING,
            )
            return
        estimate = _("Estimated time: {duration}")
        if self._settings.acceleration <= 0:
            estimate = _("Estimated time: at least {duration}")
        lines = (
            _(
                "Size: {width:.1f} x {height:.1f} mm (X {x_min:.1f} to {x_max:.1f}, "
                "Y {y_min:.1f} to {y_max:.1f})"
            ).format(
                width=burnt.width,
                height=burnt.height,
                x_min=burnt.x_min,
                x_max=burnt.x_max,
                y_min=burnt.y_min,
                y_max=burnt.y_max,
            ),
            _(
                "Head moves: X {x_min:.1f} to {x_max:.1f}, Y {y_min:.1f} to {y_max:.1f}"
            ).format(
                x_min=head.x_min, x_max=head.x_max, y_min=head.y_min, y_max=head.y_max
            ),
            estimate.format(duration=format_duration(self._generator.duration)),
        )
        debug_output(self._settings, "\n".join(lines), DebugLevel.WARNING)

    def _warn_ignored_clips(self, layer: Layer, elem: inkex.Layer) -> None:
        """Warn once per clip or mask that the active jobs will ignore.

        Args:
            layer: Layer about to be exported.
            elem: SVG element of the layer.
        """
        clipped: Dict[inkex.BaseElement, List[str]] = {}
        # Whole-layer bitmaps are rendered with their clips and masks.
        jobs = [job for job in layer.active_jobs() if not renders_layer(job)]
        for exported in _exported_elements(elem, jobs, self._shapes):
            for owner in iter_clip_owners(exported):
                clipped.setdefault(owner, []).append(get_object_name(exported))
        for owner, names in clipped.items():
            debug_output(
                self._settings,
                _(
                    "Layer '{layer}': the clip or mask set on '{object}' is ignored; "
                    "engraved in full: {names}."
                ).format(
                    layer=layer.label,
                    object=get_object_name(owner),
                    names=", ".join(names),
                ),
                DebugLevel.WARNING,
            )

    def _warn_unpainted(self, layer: Layer, elem: inkex.Layer) -> None:
        """Name the objects that a cut or contour job leaves out.

        Args:
            layer: Layer about to be exported.
            elem: SVG element of the layer.
        """
        if not any(job.type in _LINE_JOBS for job in layer.active_jobs()):
            return
        painted = set(self._shapes.painted(elem))
        names = [
            get_object_name(shape)
            for shape in self._shapes.visible(elem)
            if shape not in painted
        ]
        if names:
            debug_output(
                self._settings,
                _(
                    "Layer '{layer}': not cut, because they have no fill and no "
                    "stroke: {names}."
                ).format(layer=layer.label, names=list_names(names)),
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
        segments = self._offset_cuts.pop((layer.layer_id, job_index), None)
        if segments is None:
            segments = [
                segment
                for shape in self._shapes.painted(elem)
                for segment in self._extractor.extract_from_element(shape)
            ]
        # The beam also eats half of its width at each end of a tab.
        tab_width = float(job.params.get("tab_width", 0.5)) + kerf_width(job, self._settings)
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
            _("Layer '{layer}': {length:.1f} mm of shared lines cut once").format(
                layer=label, length=saved
            ),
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
            for shape in self._shapes.filled(elem)
        ]
        angle = float(job.params.get("angle", 45.0))
        angles = [angle, angle + 90.0] if job.params.get("cross_hatch") else [angle]
        alternate = bool(job.params.get("alternate", True))
        ordered: List[PathSegment] = []
        for sweep_angle in angles:
            start = ordered[-1].end_point if ordered else self._generator.position
            if job.params.get("sweep") == "layer":
                rows = self._build_shared_rows(groups, job, sweep_angle)
                ordered += self._order_rows(rows, start, alternate)
                continue
            # Sorted apart, or the head would mix both directions.
            ordered += self._optimize_segments(
                self._build_hatch_segments(groups, job, sweep_angle),
                layer.label,
                total_metrics,
                can_reverse=alternate,
                start=start,
            )
        if not ordered:
            debug_output(
                self._settings,
                _(
                    "Layer '{layer}': nothing to engrave for the fill job. Shapes "
                    "need a visible fill that is not white."
                ).format(layer=layer.label),
                DebugLevel.WARNING,
            )
        return ordered

    def _raster_segments(
        self,
        layer: Layer,
        elem: inkex.Layer,
        job_index: int,
    ) -> Lines:
        """Build the scan-line segments of a raster job."""
        job = layer.active_jobs()[job_index]
        processor = RasterProcessor(
            dpi=int(job.params.get("dpi", 300)),
            direction=str(job.params.get("direction", "horizontal")),
        )
        bitmap = self._bitmaps.pop((layer.layer_id, job_index), None)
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
                _(
                    "Layer '{layer}': no images for raster job. To engrave shapes "
                    "and texts, set 'Engrave' to the whole layer."
                ).format(layer=layer.label),
                DebugLevel.WARNING,
            )
            return []

        sources: List[Lines] = []
        for image in images:
            try:
                sources.append(
                    processor.process_image_element(
                        image, self._machine_transform, job
                    )
                )
            except UnreadableImageError as exc:
                self._report_image(image, layer.label, exc)
        return LineStream(lambda: chain.from_iterable(sources))

    def _complete_image_links(self, layers: List[VisibleLayer]) -> None:
        """Give the full address of every linked image to Inkscape.

        Inkscape rewrites the links for the temporary copy it saves; those it
        cannot resolve still start from the folder of the document. A missing
        image is removed from the copy: Inkscape would draw an icon instead,
        and a raster job would engrave it.

        Args:
            layers: Layers to export.
        """
        images = list(self.document.getroot().iter(inkex.addNS("image", "svg")))
        if not images:
            return
        copy = Path(self.tempdir) / "input.svg"
        files = (copy, self.options.input_file, self.document_path())
        folders = [Path(str(file)).parent for file in files if file]
        engraved = {
            image: layer.label
            for layer, elem in layers
            if any(job.type is JobType.RASTER for job in layer.active_jobs())
            for image in get_image_elements(elem)
        }
        for image in images:
            try:
                complete_link(image, folders)
            except UnreadableImageError as exc:
                if image in engraved:
                    self._report_image(image, engraved[image], exc)
                image.getparent().remove(image)

    def _report_image(
        self, image: inkex.Image, label: str, reason: UnreadableImageError
    ) -> None:
        """Tell the user that an image is left out."""
        debug_output(
            self._settings,
            _("Image '{image}' of layer '{layer}' is not engraved: {reason}.").format(
                image=get_object_name(image), layer=label, reason=reason
            ),
            DebugLevel.CRITICAL,
        )

    # ------------------------------------------------------------------
    # Fill construction
    # ------------------------------------------------------------------

    def _build_hatch_segments(
        self,
        groups: List[ShapeSegments],
        job: Job,
        angle: float,
    ) -> List[PathSegment]:
        """Build one sweep of hatch segments from grouped filled shapes.

        Args:
            groups: Filled shapes with their contours.
            job: Fill job.
            angle: Direction of the lines in degrees.

        Returns:
            Lines that burn, shape after shape.
        """
        spacing = float(job.params.get("spacing", 0.5))
        alternate = bool(job.params.get("alternate", True))

        hatch_segments: List[PathSegment] = []
        for source in self._fill_sources(groups):
            hatches = generate_hatch_lines_for_polygons(
                source.outline.polygons,
                angle=angle,
                spacing=spacing,
                alternate=alternate,
                fill_rule=source.outline.fill_rule,
            )
            for hatch in hatches:
                hatch.element_id = source.shape.get("id") or "hatch"
                hatch.element_type = source.shape.tag_name or "hatch"
                self._apply_power(hatch, source, job)
            # White leaves nothing to burn: do not follow it with the beam off.
            hatch_segments.extend(hatch for hatch in hatches if _burns(hatch))
        return hatch_segments

    def _build_shared_rows(
        self, groups: List[ShapeSegments], job: Job, angle: float
    ) -> List[PathSegment]:
        """Build lines that each cross all the filled shapes of a layer.

        Args:
            groups: Filled shapes with their contours, in paint order.
            job: Fill job.
            angle: Direction of the lines in degrees.

        Returns:
            Lines from one side of the drawing to the other, all in the same
            direction, with the beam off between the shapes.
        """
        sources = self._fill_sources(groups)
        rows = generate_shared_rows(
            [source.outline for source in sources],
            angle,
            float(job.params.get("spacing", 0.5)),
        )
        lines: List[PathSegment] = []
        for row in rows:
            for index, part in row:
                self._apply_power(part, sources[index], job)
            # White is a blank like the others, but it hides what is below.
            burnt = [part for _, part in row if _burns(part)]
            if burnt:
                lines.append(join_row(burnt))
        return lines

    def _order_rows(
        self, rows: List[PathSegment], start: Vector2d, alternate: bool
    ) -> List[PathSegment]:
        """Follow the lines one after the other, from the nearest side.

        Args:
            rows: Lines from one side to the other, in the same direction.
            start: Position of the head.
            alternate: Whether every second line runs backwards.

        Returns:
            Lines in the order to burn them.
        """
        if not rows:
            return []
        if self._settings.path_optimization and distance(
            start, rows[-1].start_point
        ) < distance(start, rows[0].start_point):
            rows = rows[::-1]
        if not alternate:
            return rows
        return [row.reverse() if idx % 2 else row for idx, row in enumerate(rows)]

    def _fill_sources(self, groups: List[ShapeSegments]) -> List[_FillSource]:
        """Read the fill of each shape that has an inside.

        Args:
            groups: Filled shapes with their contours.

        Returns:
            Shapes in the same order.
        """
        sources: List[_FillSource] = []
        for shape, segments in groups:
            polygons = [seg.points for seg in segments if len(seg.points) >= 3]
            placement = self._machine_transform @ shape.composed_transform()
            if (
                not polygons
                or abs(placement.a * placement.d - placement.b * placement.c) < 1e-12
            ):
                continue  # Flattened to a line: there is nothing to fill.
            to_shape = -placement
            fill = read_fill(shape, polygons_svg_bbox(polygons, to_shape))
            is_clear = (
                partial(_is_clear_at, fill, to_shape) if fill.has_clear_part else None
            )
            sources.append(
                _FillSource(
                    shape=shape,
                    outline=FilledShape(polygons, fill_rule(shape), is_clear),
                    fill=fill,
                    to_shape=to_shape,
                )
            )
        return sources

    def _apply_power(self, hatch: PathSegment, source: _FillSource, job: Job) -> None:
        """Give a line the power of the fill of its shape."""
        spacing = float(job.params.get("spacing", 0.5))
        step = max(self._settings.resolution, min(spacing, 1.0))
        apply_fill_power_to_hatch(hatch, source.fill, job, source.to_shape, step)

    # ------------------------------------------------------------------
    # Optimization / reporting
    # ------------------------------------------------------------------

    def _optimize_segments(
        self,
        segments: List[PathSegment],
        label: str,
        total_metrics: OptimizationMetrics,
        containers: Optional[List[List[int]]] = None,
        can_reverse: bool = True,
        start: Optional[Vector2d] = None,
    ) -> List[PathSegment]:
        """Optionally reorder segments, starting from the current head position.

        Args:
            segments: Lines of the job.
            label: Layer name, for the message.
            total_metrics: Metrics updated in place.
            containers: Contours around each one.
            can_reverse: Whether the job accepts lines run backwards.
            start: Position of the head, the current one if omitted.

        Returns:
            Lines in the order to burn them.
        """
        if not self._settings.path_optimization or not segments:
            return segments

        optimizer = PathOptimizer(
            start_position=self._generator.position if start is None else start
        )
        optimized, metrics = optimizer.optimize(
            segments,
            enable_direction_optimization=(
                can_reverse and self._settings.direction_optimization
            ),
            containers=containers,
        )
        total_metrics.original_travel_distance += metrics.original_travel_distance
        total_metrics.optimized_travel_distance += metrics.optimized_travel_distance
        total_metrics.paths_reversed += metrics.paths_reversed

        debug_output(
            self._settings,
            _(
                "Layer '{layer}': travel reduced by {savings:.1f}% (paths reversed: "
                "{count})"
            ).format(
                layer=label,
                savings=metrics.travel_savings,
                count=metrics.paths_reversed,
            ),
            DebugLevel.INFO,
        )
        return optimized

    def _log_optimization_summary(self, total_metrics: OptimizationMetrics) -> None:
        """Report a cumulative path optimization summary when available."""
        if total_metrics.original_travel_distance <= 0:
            return
        debug_output(
            self._settings,
            _(
                "=== Optimization Summary ===\n"
                "Travel reduced: {savings:.1f}%\n"
                "Original: {before:.1f}mm\n"
                "Optimized: {after:.1f}mm\n"
                "Paths reversed: {count}"
            ).format(
                savings=total_metrics.travel_savings,
                before=total_metrics.original_travel_distance,
                after=total_metrics.optimized_travel_distance,
                count=total_metrics.paths_reversed,
            ),
            DebugLevel.INFO,
        )


if __name__ == "__main__":
    ExportGCode().run()
