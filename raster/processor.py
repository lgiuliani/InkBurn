"""Raster image processing for InkBurn extension.

Converts embedded SVG ``<image>`` elements to scan-line path segments by:

1. Decoding the image data (base64 data URI or file reference).
2. Laying it on white (transparent pixels do not burn), then converting to
   grayscale via PIL.
3. Resampling so that one output dot equals ``25.4 / dpi`` millimetres
   on the machine, whatever the document units or element transforms.
4. Applying gamma, then dithering or a threshold when asked.
5. Producing boustrophedon scan lines where pixel intensity maps
   linearly to laser power (white → ``power_min``, black → ``power_max``).
   Dots without any visible pixel start from zero instead of ``power_min``.

Runs of identical power are merged and blank (zero power) margins are
trimmed so that the generated G-code only contains meaningful moves.
"""

import logging
import math
from dataclasses import dataclass
from collections.abc import Callable, Iterator
from typing import List, Optional, Tuple

import numpy as np
from inkex import Image as SvgImage
from inkex.transforms import Transform, Vector2d
from numpy.typing import NDArray

from models.job import Job
from models.path import Lines, LineStream, PathSegment, PathType
from raster.source import fit_in_box, open_bitmap
from svg_style import effective_opacity

logger = logging.getLogger(__name__)

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment, misc]
    logger.warning("Pillow (PIL) not available — raster jobs will be skipped")

Coordinate = float | NDArray[np.float64]
"""One position, or those of several points."""

LineReader = Callable[[int], NDArray[np.int64]]
"""Gives the S value of each dot of a line."""


@dataclass(frozen=True, slots=True)
class _ImageGeometry:
    """Placement of an image in its own user space.

    Attributes:
        x: Left edge in element user units.
        y: Top edge in element user units.
        width: Width in element user units.
        height: Height in element user units.
        cols: Number of output dots along X.
        rows: Number of output dots along Y.
        source: Left, top, right and bottom pixels to use, or None for all.
    """

    x: float
    y: float
    width: float
    height: float
    cols: int
    rows: int
    source: Optional[Tuple[float, float, float, float]] = None

    def point(
        self, col_edge: Coordinate, row_center: Coordinate
    ) -> Tuple[Coordinate, Coordinate]:
        """Return the user-space point at a fractional dot position.

        Args:
            col_edge: Position along X in dots (0 … cols).
            row_center: Position along Y in dots (0 … rows).

        Returns:
            ``(x, y)`` in element user units.
        """
        return (
            self.x + col_edge * self.width / self.cols,
            self.y + row_center * self.height / self.rows,
        )


class RasterProcessor:
    """Processes ``<image>`` SVG elements into scan-line path segments.

    Each scan line is a ``PathSegment`` with ``powers`` set (one value per
    point; ``powers[i]`` is the power of the move ending at ``points[i]``).

    Attributes:
        dpi: Output resolution in dots per inch.
        direction: Scan direction — ``"horizontal"`` or ``"vertical"``.
    """

    def __init__(self, dpi: int = 300, direction: str = "horizontal") -> None:
        """Initialize raster processor.

        Args:
            dpi: Scan resolution.
            direction: ``"horizontal"`` or ``"vertical"``.
        """
        self.dpi = max(1, dpi)
        self.direction = direction

    def process_image_element(
        self,
        element: SvgImage,
        machine_transform: Transform,
        job: Job,
    ) -> Lines:
        """Convert an ``<image>`` element to scan-line segments.

        Args:
            element: SVG ``<image>`` element.
            machine_transform: Document user units → machine millimetres.
            job: Job supplying ``power_min`` / ``power_max``.

        Returns:
            One open ``PathSegment`` per scan line that is not blank.

        Raises:
            UnreadableImageError: If the bitmap cannot be read.
        """
        if Image is None:
            logger.error("Pillow not installed — cannot process raster job")
            return []

        if min(_length_or(element, "width", 1.0), _length_or(element, "height", 1.0)) <= 0:
            logger.warning("Image %s has a zero size; skipped", element.get("id"))
            return []
        opacity = effective_opacity(element)
        if opacity <= 0.0:
            return []
        img = open_bitmap(element)

        transform = machine_transform @ element.composed_transform()
        geometry = self._geometry(element, img.width, img.height, transform)
        return self._bitmap_lines(img, geometry, transform, job, opacity)

    def process_page(
        self, img: "Image.Image", page_width: float, page_height: float, job: Job
    ) -> Lines:
        """Convert a bitmap covering the whole page to scan-line segments.

        Args:
            img: ``RGBA`` image, transparent where nothing is engraved.
            page_width: Page width in mm.
            page_height: Page height in mm.
            job: Job supplying the power range and the rendering options.

        Returns:
            One open ``PathSegment`` per scan line that is not blank.
        """
        box = img.getchannel("A").getbbox()
        if box is None:
            return []
        left, top, right, bottom = box
        step_x, step_y = page_width / img.width, page_height / img.height
        geometry = _ImageGeometry(
            x=left * step_x,
            y=top * step_y,
            width=(right - left) * step_x,
            height=(bottom - top) * step_y,
            cols=right - left,
            rows=bottom - top,
        )
        flip = Transform(((1.0, 0.0, 0.0), (0.0, -1.0, page_height)))
        return self._bitmap_lines(img.crop(box), geometry, flip, job)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _bitmap_lines(
        self,
        img: "Image.Image",
        geometry: _ImageGeometry,
        transform: Transform,
        job: Job,
        opacity: float = 1.0,
    ) -> Lines:
        """Turn a placed bitmap into scan lines.

        Args:
            img: Decoded bitmap.
            geometry: Placement and dot grid.
            transform: Geometry units to machine millimetres.
            job: Job supplying the power range and the rendering options.
            opacity: Opacity of the image over the white background.

        Returns:
            One open ``PathSegment`` per scan line that is not blank.
        """
        gray = _to_grayscale(img, bool(job.params.get("invert", False))).resize(
            (geometry.cols, geometry.rows),
            Image.Resampling.LANCZOS,
            box=geometry.source,
        )
        if opacity < 1.0:
            gray = gray.point([round(255 - (255 - v) * opacity) for v in range(256)])
        gray = _render(
            gray,
            float(job.params.get("gamma", 1.0)),
            str(job.params.get("dither", "none")),
        )
        dots = np.asarray(gray)
        visible = _visible_dots(img, geometry)
        shown = None if visible is None else np.asarray(visible) != 0
        # Resampling and dithering can darken a clear dot: it starts from zero.
        powers = np.stack(
            [self._power_table(0.0, job), self._power_table(job.power_min, job)]
        )

        def read_line(line: int) -> NDArray[np.int64]:
            """S value of each dot of a line."""
            place = line if self.direction == "horizontal" else (slice(None), line)
            if shown is None:
                return powers[1, dots[place]]
            return powers[shown[place].astype(np.intp), dots[place]]

        return LineStream(lambda: self._scan_lines(geometry, transform, read_line))

    def _power_table(self, lowest: float, job: Job) -> NDArray[np.int64]:
        """List the S value of each gray level.

        Args:
            lowest: S value of white.
            job: Job supplying the highest power.

        Returns:
            256 values, from black to white.
        """
        return np.array(
            [
                self._pixel_to_power(gray, lowest, job.power_max - lowest)
                for gray in range(256)
            ],
            dtype=np.int64,
        )

    def _geometry(
        self,
        element: SvgImage,
        pixel_width: int,
        pixel_height: int,
        transform: Transform,
    ) -> _ImageGeometry:
        """Compute placement and output dot grid of an image.

        Args:
            element: SVG ``<image>`` element.
            pixel_width: Source bitmap width in pixels.
            pixel_height: Source bitmap height in pixels.
            transform: Element user units → machine millimetres.

        Returns:
            Image geometry with dot counts matching the requested DPI.
        """
        ratio = pixel_width / pixel_height
        if element.get("width") is None and element.get("height") is not None:
            height = _length_or(element, "height", float(pixel_height))
            width = height * ratio
        else:
            width = _length_or(element, "width", float(pixel_width))
            height = _length_or(element, "height", width / ratio)
        box = (
            element.to_dimensionless(element.get("x", "0")),
            element.to_dimensionless(element.get("y", "0")),
            width,
            height,
        )
        (x, y, width, height), source = fit_in_box(
            element, (pixel_width, pixel_height), box
        )
        mm_per_dot = 25.4 / self.dpi
        scale_x = math.hypot(transform.a, transform.b)
        scale_y = math.hypot(transform.c, transform.d)
        return _ImageGeometry(
            x=x,
            y=y,
            width=width,
            height=height,
            cols=max(1, round(width * scale_x / mm_per_dot)),
            rows=max(1, round(height * scale_y / mm_per_dot)),
            source=source,
        )

    def _pixel_to_power(
        self, pixel_value: int, power_min: float, power_range: float
    ) -> int:
        """Map a grayscale pixel value to laser power.

        White (255) → ``power_min``, Black (0) → ``power_min + power_range``.

        Args:
            pixel_value: Grayscale intensity 0–255.
            power_min: Minimum power S value.
            power_range: ``power_max`` minus ``power_min``.

        Returns:
            Computed integer S value.
        """
        return int(power_min + (1.0 - pixel_value / 255.0) * power_range)

    def _scan_lines(
        self,
        geometry: _ImageGeometry,
        transform: Transform,
        read_line: LineReader,
    ) -> Iterator[PathSegment]:
        """Generate boustrophedon scan-line segments.

        Horizontal mode iterates over rows as the outer loop; vertical
        mode iterates over columns. Every other line is reversed to
        minimise travel between lines.

        Args:
            geometry: Image placement and dot grid.
            transform: Element user units → machine millimetres.
            read_line: Gives the S value of each dot of a row or a column.

        Yields:
            Segments with ``powers`` set (one S value per vertex).
        """
        horizontal = self.direction == "horizontal"
        outer_count = geometry.rows if horizontal else geometry.cols

        for outer in range(outer_count):
            edges, powers = _power_runs(read_line(outer))
            if not powers.size:
                continue
            if outer % 2:
                edges, powers = edges[::-1], powers[::-1]
            if horizontal:
                x, y = geometry.point(edges, outer + 0.5)
            else:
                x, y = geometry.point(outer + 0.5, edges)
            yield PathSegment(
                points=_place(x, y, transform),
                element_id="raster",
                element_type="raster",
                path_type=PathType.OPEN,
                powers=[0.0, *powers.astype(np.float64).tolist()],
            )


def _place(x: Coordinate, y: Coordinate, transform: Transform) -> List[Vector2d]:
    """Transform the points of a scan line.

    The operations and their order are those of ``Transform.apply_to_point``,
    so that every coordinate is rounded in the same way.

    Args:
        x: Position of the points along X, or of all of them.
        y: Position of the points along Y, or of all of them.
        transform: Units of the points to machine millimetres.

    Returns:
        Points in machine millimetres.
    """
    turn, mirror, shift = transform.arg1, transform.arg2, transform.arg3
    xs = (turn.real * x - turn.imag * y) + (mirror.real * x - mirror.imag * -y)
    ys = (turn.real * y + turn.imag * x) + (mirror.real * -y + mirror.imag * x)
    return list(map(Vector2d, (xs + shift.real).tolist(), (ys + shift.imag).tolist()))


def _to_grayscale(img: "Image.Image", invert: bool = False) -> "Image.Image":
    """Convert a bitmap to grayscale as it looks on a white background.

    Args:
        img: Decoded bitmap in any mode, palettes included.
        invert: Swap black and white. Transparent areas stay white.

    Returns:
        Mode ``"L"`` image where transparent pixels are white.
    """
    if not img.has_transparency_data:
        gray = img.convert("L")
        return ImageOps.invert(gray) if invert else gray
    rgba = img.convert("RGBA")
    gray = rgba.convert("L")
    background = Image.new("L", rgba.size, 255)
    background.paste(
        ImageOps.invert(gray) if invert else gray, mask=rgba.getchannel("A")
    )
    return background


def _visible_dots(
    img: "Image.Image", geometry: _ImageGeometry
) -> Optional["Image.Image"]:
    """Find the dots that hold something to engrave, even white.

    Args:
        img: Decoded bitmap in any mode.
        geometry: Dot grid.

    Returns:
        Mode ``"L"`` image, 0 where every pixel of the dot is transparent, or
        ``None`` when the bitmap has no transparency.
    """
    if not img.has_transparency_data:
        return None
    alpha = img.convert("RGBA").getchannel("A")
    return alpha.point([0] + [255] * 255).resize(
        (geometry.cols, geometry.rows), Image.Resampling.BOX, box=geometry.source
    )


def _render(gray: "Image.Image", gamma: float, dither: str) -> "Image.Image":
    """Prepare the dots of a resampled image.

    Args:
        gray: Mode ``"L"`` image with one pixel per dot.
        gamma: Values above 1 lighten the mid-tones.
        dither: ``"none"``, ``"floyd"`` or ``"threshold"``.

    Returns:
        Mode ``"L"`` image, only black and white unless *dither* is ``"none"``.
    """
    if gamma != 1.0:
        gray = gray.point([round(255 * (v / 255) ** (1 / gamma)) for v in range(256)])
    if dither == "none":
        return gray
    method = (
        Image.Dither.FLOYDSTEINBERG if dither == "floyd" else Image.Dither.NONE
    )
    return gray.convert("1", dither=method).convert("L")


def _length_or(element: SvgImage, name: str, default: float) -> float:
    """Read a length attribute in user units, or *default* when absent.

    Args:
        element: SVG element.
        name: Attribute name.
        default: Value used when the attribute is missing.

    Returns:
        Length in user units (an explicit ``0`` is kept).
    """
    value = element.get(name)
    return default if value is None else element.to_dimensionless(value)


def _power_runs(
    line_powers: NDArray[np.int64],
) -> Tuple[NDArray[np.float64], NDArray[np.int64]]:
    """Group a scan line into runs of identical power.

    Leading and trailing zero-power runs are dropped since they would only
    move the head with the laser off.

    Args:
        line_powers: S value of each dot along the scan line.

    Returns:
        Edges of the runs in dot units, then the power of each run, both in
        scan order. Empty when the whole line is blank.
    """
    changes = np.flatnonzero(line_powers[1:] != line_powers[:-1]) + 1
    edges = np.concatenate(([0], changes, [len(line_powers)]))
    powers = line_powers[edges[:-1]]
    burnt = np.flatnonzero(powers > 0)
    if not burnt.size:
        return np.empty(0), powers[:0]
    first, last = burnt[0], burnt[-1] + 1
    return edges[first : last + 1].astype(np.float64), powers[first:last]
