"""SVG style and paint helpers for InkBurn export.

This module resolves fill visibility, fill rules, solid paint colors, and
gradient sampling so the exporter can stay focused on job orchestration.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import List, Optional, Tuple

import inkex
from inkex.colors import ColorError
from inkex.transforms import Transform, Vector2d

from models.job import Job
from models.path import PathSegment

RGBColor = Tuple[float, float, float]
RGBAColor = Tuple[float, float, float, float]
BBox = Tuple[float, float, float, float]

_URL_RE = re.compile(r"url\(\s*['\"]?#([^'\")\s]+)['\"]?\s*\)")


def _parse_opacity(value: Optional[str]) -> Optional[float]:
    """Parse an SVG opacity value, returning None when it is not numeric."""
    if value is None:
        return None

    value = value.strip()
    try:
        if value.endswith("%"):
            return float(value[:-1]) / 100.0
        return float(value)
    except ValueError:
        return None


def _is_transparent_paint(value: str) -> bool:
    """Return True when an SVG paint value represents no visible paint."""
    normalized = value.strip().lower().replace(" ", "")
    if normalized in {"none", "transparent"}:
        return True
    if normalized.startswith("#") and len(normalized) in {5, 9}:
        alpha = normalized[4:] if len(normalized) == 5 else normalized[7:]
        return not alpha.strip("0")
    if normalized.startswith(
        ("rgb(", "rgba(", "hsl(", "hsla(")
    ) and normalized.endswith(")"):
        body = normalized.split("(", 1)[1][:-1]
        if "/" in body:
            alpha = body.rsplit("/", 1)[-1]
        elif normalized.startswith(("rgba(", "hsla(")):
            alpha = body.rsplit(",", 1)[-1]
        else:
            return False
        return _parse_opacity(alpha) == 0
    return False


def _clamp_color_channel(value: float) -> float:
    """Clamp one RGB channel to the CSS 0..255 range."""
    return max(0.0, min(value, 255.0))


def _parse_color_channel(value: str) -> Optional[float]:
    """Parse an RGB color channel from a number or percentage."""
    value = value.strip()
    try:
        if value.endswith("%"):
            return _clamp_color_channel(float(value[:-1]) * 2.55)
        return _clamp_color_channel(float(value))
    except ValueError:
        return None


def _parse_rgb_function(value: str) -> Optional[RGBColor]:
    """Parse ``rgb(...)`` or ``rgba(...)`` CSS color syntax."""
    body = value.split("(", 1)[1].rsplit(")", 1)[0]
    parts = body.replace(",", " ").replace("/", " ").split()
    if len(parts) < 3:
        return None

    channels: List[float] = []
    for part in parts[:3]:
        channel = _parse_color_channel(part)
        if channel is None:
            return None
        channels.append(channel)
    return channels[0], channels[1], channels[2]


# WORKAROUND for an inkex bug, present from Inkscape 1.4 up to 1.4.4.
#
# inkex.Color("hsl(120, 100%, 50%)").to_rgb() gives (0, 254, 209) instead of
# (0, 255, 0): the hue goes from 0 to 360, but inkex divides it by 255 like the
# other channels. _parse_hue, _hue_to_rgb and _parse_hsl_function replace it.
#
# Inkscape 1.5 alpha converts hsl() correctly, but still refuses the CSS 4
# syntax read here, such as "hsl(120deg 100% 50% / .5)". Before removing these
# functions, require Inkscape 1.5 and check that syntax.


def _parse_hue(value: str) -> Optional[float]:
    """Parse a CSS hue value and return degrees."""
    value = value.strip()
    try:
        if value.endswith("deg"):
            return float(value[:-3])
        if value.endswith("turn"):
            return float(value[:-4]) * 360.0
        if value.endswith("rad"):
            return math.degrees(float(value[:-3]))
        return float(value)
    except ValueError:
        return None


def _parse_percentage(value: str) -> Optional[float]:
    """Parse a CSS percentage into a 0..1 ratio."""
    value = value.strip()
    try:
        if value.endswith("%"):
            return max(0.0, min(float(value[:-1]) / 100.0, 1.0))
        return max(0.0, min(float(value), 1.0))
    except ValueError:
        return None


def _hue_to_rgb(p: float, q: float, t: float) -> float:
    """Convert one HSL hue component to an RGB ratio."""
    if t < 0:
        t += 1
    if t > 1:
        t -= 1
    if t < 1 / 6:
        return p + (q - p) * 6 * t
    if t < 1 / 2:
        return q
    if t < 2 / 3:
        return p + (q - p) * (2 / 3 - t) * 6
    return p


def _parse_hsl_function(value: str) -> Optional[RGBColor]:
    """Parse ``hsl(...)`` or ``hsla(...)`` CSS color syntax.

    Workaround for an inkex bug, see the comment above ``_parse_hue``.
    """
    body = value.split("(", 1)[1].rsplit(")", 1)[0]
    parts = body.replace(",", " ").replace("/", " ").split()
    if len(parts) < 3:
        return None

    hue = _parse_hue(parts[0])
    saturation = _parse_percentage(parts[1])
    lightness = _parse_percentage(parts[2])
    if hue is None or saturation is None or lightness is None:
        return None

    hue = (hue % 360.0) / 360.0
    if saturation == 0:
        gray = lightness * 255.0
        return gray, gray, gray

    q = (
        lightness * (1 + saturation)
        if lightness < 0.5
        else lightness + saturation - lightness * saturation
    )
    p = 2 * lightness - q
    return (
        _hue_to_rgb(p, q, hue + 1 / 3) * 255.0,
        _hue_to_rgb(p, q, hue) * 255.0,
        _hue_to_rgb(p, q, hue - 1 / 3) * 255.0,
    )


def _parse_hex_color(value: str) -> Optional[RGBColor]:
    """Parse CSS hexadecimal color syntax."""
    digits = value[1:]
    if len(digits) in {3, 4}:
        digits = "".join(char * 2 for char in digits[:3])
    elif len(digits) in {6, 8}:
        digits = digits[:6]
    else:
        return None

    try:
        return (
            float(int(digits[0:2], 16)),
            float(int(digits[2:4], 16)),
            float(int(digits[4:6], 16)),
        )
    except ValueError:
        return None


def _parse_named_color(value: str) -> Optional[RGBColor]:
    """Let inkex read a color name.

    It is not used for the other notations: inkex refuses the CSS 4 syntax,
    and converts ``hsl()`` wrongly up to Inkscape 1.4.4 (see the workaround
    above).
    """
    try:
        red, green, blue = inkex.Color(value).to_rgb()
    except ColorError:
        return None
    return float(red), float(green), float(blue)


def _parse_css_color(value: str) -> Optional[RGBColor]:
    """Parse a simple SVG/CSS color into RGB channels."""
    normalized = value.strip().lower()
    if normalized.startswith("#"):
        return _parse_hex_color(normalized)
    if normalized.startswith(("rgb(", "rgba(")) and normalized.endswith(")"):
        return _parse_rgb_function(normalized)
    if normalized.startswith(("hsl(", "hsla(")) and normalized.endswith(")"):
        return _parse_hsl_function(normalized)
    if normalized in {"none", "transparent"}:
        return None
    return _parse_named_color(normalized)


def _paint_fallback(value: str) -> Optional[str]:
    """Return a direct paint color or the fallback color after ``url(...)``."""
    paint = value.strip()
    if not paint.lower().startswith("url("):
        return paint

    end = paint.find(")")
    if end < 0:
        return None
    fallback = paint[end + 1 :].strip()
    return fallback or None


def _paint_url_id(value: str) -> Optional[str]:
    """Return the target id from ``url(#id)`` paint syntax."""
    match = _URL_RE.search(value.strip())
    return match.group(1) if match else None


def _gradient_chain(gradient: inkex.Gradient) -> List[inkex.Gradient]:
    """Return a gradient followed by its inherited href chain."""
    chain: List[inkex.Gradient] = []
    current: Optional[inkex.BaseElement] = gradient
    while isinstance(current, inkex.Gradient) and current not in chain:
        chain.append(current)
        current = current.href
    return chain


def _gradient_attr(
    chain: List[inkex.Gradient],
    name: str,
    default: str,
) -> str:
    """Resolve a gradient attribute through its href chain."""
    for gradient in chain:
        value = gradient.get(name)
        if value is not None:
            return value
    return default


def _gradient_stop_elements(chain: List[inkex.Gradient]) -> List[inkex.Stop]:
    """Return the first direct stop list found in a gradient chain."""
    for gradient in chain:
        stops = [child for child in gradient if isinstance(child, inkex.Stop)]
        if stops:
            return stops
    return []


_LEAST_OPACITY = 0.5 / 255.0
"""Below it, a color is transparent in a bitmap, thus for raster jobs too."""


def _parse_offset(value: Optional[str]) -> float:
    """Parse and clamp an SVG gradient stop offset."""
    if value is None:
        return 0.0
    try:
        if value.strip().endswith("%"):
            return max(0.0, min(float(value.strip()[:-1]) / 100.0, 1.0))
        return max(0.0, min(float(value), 1.0))
    except ValueError:
        return 0.0


def _blend_over_white(rgb: RGBColor, alpha: float) -> RGBColor:
    """Composite an RGB color over white using alpha."""
    alpha = max(0.0, min(alpha, 1.0))
    red, green, blue = (channel * alpha + 255.0 * (1.0 - alpha) for channel in rgb)
    return red, green, blue


def effective_opacity(elem: inkex.BaseElement) -> float:
    """Multiply the opacity of an element by those of its ancestors.

    Args:
        elem: SVG element.

    Returns:
        Value between 0 and 1.
    """
    alpha = 1.0
    for current in (elem, *elem.iterancestors()):
        opacity = _parse_opacity(current.cascaded_style().get("opacity"))
        alpha *= 1.0 if opacity is None else opacity
    return max(0.0, min(alpha, 1.0))


def _fill_opacity(elem: inkex.BaseElement) -> float:
    """Combine the opacity of the fill with the one of the element."""
    opacity = _parse_opacity(elem.specified_style().get("fill-opacity"))
    alpha = effective_opacity(elem) * (1.0 if opacity is None else opacity)
    return max(0.0, min(alpha, 1.0))


def _stop_rgba(stop: inkex.Stop) -> RGBAColor:
    """Resolve a gradient stop color and opacity."""
    style = stop.specified_style()
    color_value = style.get("stop-color") or "black"
    if color_value.strip().lower() == "currentcolor":
        color_value = style.get("color") or "black"

    rgb = _parse_css_color(color_value) or (0.0, 0.0, 0.0)
    opacity = _parse_opacity(style.get("stop-opacity"))
    alpha = 1.0 if opacity is None else opacity
    return rgb[0], rgb[1], rgb[2], max(0.0, min(alpha, 1.0))


def _gradient_stops(chain: List[inkex.Gradient]) -> List[Tuple[float, RGBAColor]]:
    """Resolve sorted color stops for a gradient."""
    stops = [
        (_parse_offset(stop.get("offset")), _stop_rgba(stop))
        for stop in _gradient_stop_elements(chain)
    ]
    if not stops:
        return [(0.0, (0.0, 0.0, 0.0, 1.0)), (1.0, (0.0, 0.0, 0.0, 1.0))]
    return sorted(stops, key=lambda stop: stop[0])


def _interpolate_stops(stops: List[Tuple[float, RGBAColor]], t: float) -> RGBAColor:
    """Interpolate a gradient stop list at a normalized position."""
    t = max(0.0, min(t, 1.0))
    if t <= stops[0][0]:
        return stops[0][1]

    for (left_offset, left), (right_offset, right) in zip(stops, stops[1:]):
        if t > right_offset:
            continue
        span = right_offset - left_offset
        ratio = 0.0 if span <= 0 else (t - left_offset) / span
        return (
            left[0] + (right[0] - left[0]) * ratio,
            left[1] + (right[1] - left[1]) * ratio,
            left[2] + (right[2] - left[2]) * ratio,
            left[3] + (right[3] - left[3]) * ratio,
        )

    return stops[-1][1]


def _parse_length(value: Optional[str], reference: float, default: float) -> float:
    """Parse an SVG length or percentage."""
    if value is None:
        return default
    value = value.strip()
    try:
        if value.endswith("%"):
            return float(value[:-1]) / 100.0 * reference
        return float(value)
    except ValueError:
        return default


def _bbox_size(bbox: BBox) -> Tuple[float, float]:
    """Return non-zero bbox dimensions."""
    min_x, min_y, max_x, max_y = bbox
    return max(max_x - min_x, 1e-9), max(max_y - min_y, 1e-9)


def _gradient_position(
    chain: List[inkex.Gradient], width: float, height: float
) -> Callable[[float, float], float]:
    """Build the function giving the position along a gradient.

    Args:
        chain: Gradient and the ones it links to.
        width: Length that 100% stands for along X.
        height: Same along Y.

    Returns:
        Function of a point in gradient space, 0 at the first stop and 1 at
        the last one.
    """
    if isinstance(chain[0], inkex.RadialGradient):
        size = math.sqrt((width**2 + height**2) / 2.0)
        cx = _parse_length(_gradient_attr(chain, "cx", "50%"), width, width / 2)
        cy = _parse_length(_gradient_attr(chain, "cy", "50%"), height, height / 2)
        radius = _parse_length(_gradient_attr(chain, "r", "50%"), size, size / 2)
        if radius <= 1e-12:
            return lambda x, y: 1.0
        return lambda x, y: math.hypot(x - cx, y - cy) / radius

    x1 = _parse_length(_gradient_attr(chain, "x1", "0%"), width, 0.0)
    y1 = _parse_length(_gradient_attr(chain, "y1", "0%"), height, 0.0)
    dx = _parse_length(_gradient_attr(chain, "x2", "100%"), width, width) - x1
    dy = _parse_length(_gradient_attr(chain, "y2", "0%"), height, 0.0) - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-12:
        return lambda x, y: 1.0
    return lambda x, y: ((x - x1) * dx + (y - y1) * dy) / denom


def _apply_spread(t: float, spread: str) -> float:
    """Apply SVG spreadMethod behavior to a gradient position."""
    if spread == "repeat":
        return t % 1.0
    if spread == "reflect":
        t = abs(t) % 2.0
        return t if t <= 1.0 else 2.0 - t
    return max(0.0, min(t, 1.0))


@dataclass(frozen=True, slots=True)
class _Gradient:
    """Gradient of one shape, read once and sampled at many points.

    Attributes:
        stops: Sorted color stops.
        spread: SVG ``spreadMethod``.
        to_gradient: User space of the shape to gradient space.
        position: Position along the gradient of a point in gradient space.
    """

    stops: List[Tuple[float, RGBAColor]]
    spread: str
    to_gradient: Transform
    position: Callable[[float, float], float]

    def rgba_at(self, point: Vector2d) -> RGBAColor:
        """Get the color and opacity at a point of the user space of the shape."""
        local = self.to_gradient.apply_to_point(point)
        t = _apply_spread(self.position(local.x, local.y), self.spread)
        return _interpolate_stops(self.stops, t)


def _read_gradient(gradient: inkex.Gradient, bbox: BBox) -> _Gradient:
    """Resolve a linear or radial gradient for a shape.

    Args:
        gradient: Gradient used by the shape.
        bbox: Bounding box of the shape in its user space.

    Returns:
        Gradient ready to be sampled.
    """
    chain = _gradient_chain(gradient)
    placement = Transform(_gradient_attr(chain, "gradientTransform", ""))
    width = height = 1.0
    if _gradient_attr(chain, "gradientUnits", "objectBoundingBox") == "userSpaceOnUse":
        _x, _y, width, height = gradient.root.get_viewbox()
    else:
        box_width, box_height = _bbox_size(bbox)
        placement = (
            Transform(((box_width, 0.0, bbox[0]), (0.0, box_height, bbox[1])))
            @ placement
        )
    if abs(placement.a * placement.d - placement.b * placement.c) < 1e-12:
        placement = Transform()
    return _Gradient(
        stops=_gradient_stops(chain),
        spread=_gradient_attr(chain, "spreadMethod", "pad"),
        to_gradient=-placement,
        position=_gradient_position(chain, width, height),
    )


@dataclass(frozen=True, slots=True)
class Fill:
    """Paint inside a shape.

    Attributes:
        opacity: Opacity of the fill, ancestors included.
        color: Uniform color, or None when it cannot be read.
        gradient: Gradient that replaces the color, if any.
    """

    opacity: float
    color: Optional[RGBColor] = None
    gradient: Optional[_Gradient] = None

    def power(self, job: Job, point: Optional[Vector2d] = None) -> float:
        """Map the color to the power range of a job.

        Args:
            job: Fill job.
            point: Point in the user space of the shape, for a gradient.

        Returns:
            S value: the highest one for black or an unknown color, the
            lowest one for white, none where the fill is transparent.
        """
        rgb, alpha = self.color, 1.0
        if self.gradient is not None and point is not None:
            *channels, alpha = self.gradient.rgba_at(point)
            rgb = (channels[0], channels[1], channels[2])
        if rgb is None:
            return job.power_max
        red, green, blue = _blend_over_white(
            _blend_over_white(rgb, alpha), self.opacity
        )
        luminance = 0.299 * red + 0.587 * green + 0.114 * blue
        lowest = job.power_min if alpha * self.opacity >= _LEAST_OPACITY else 0.0
        return lowest + (1.0 - luminance / 255.0) * (job.power_max - lowest)

    @property
    def has_clear_part(self) -> bool:
        """Whether the gradient can be transparent somewhere."""
        return self.gradient is not None and any(
            color[3] * self.opacity < _LEAST_OPACITY for _, color in self.gradient.stops
        )

    def is_clear(self, point: Vector2d) -> bool:
        """Tell whether the gradient is transparent at a point of the shape."""
        return (
            self.gradient is not None
            and self.gradient.rgba_at(point)[3] * self.opacity < _LEAST_OPACITY
        )


def read_fill(elem: inkex.BaseElement, bbox: BBox) -> Fill:
    """Resolve the fill of a shape, with its style sheets and its parents.

    Args:
        elem: Shape.
        bbox: Bounding box of the shape in its user space.

    Returns:
        Fill to use for every line of the shape.
    """
    style = elem.specified_style()
    paint = (style.get("fill") or "black").strip()
    opacity = _fill_opacity(elem)
    gradient_id = _paint_url_id(paint)
    if gradient_id is not None:
        target = elem.root.getElementById(gradient_id)
        if isinstance(target, (inkex.LinearGradient, inkex.RadialGradient)):
            return Fill(opacity, gradient=_read_gradient(target, bbox))

    color = _paint_fallback(paint)
    if color is None:
        return Fill(opacity)
    if color.lower() == "currentcolor":
        color = style.get("color") or "black"
    return Fill(opacity, _parse_css_color(color))


def polygons_svg_bbox(
    polygons: List[List[Vector2d]],
    to_shape: Transform,
) -> BBox:
    """Calculate the bbox of machine-space polygons in the space of the shape.

    Args:
        polygons: Contours in machine millimetres.
        to_shape: Machine millimetres to the user space of the shape, where
            SVG places gradients.

    Returns:
        Left, top, right and bottom.
    """
    shape_points = [
        to_shape.apply_to_point(point) for polygon in polygons for point in polygon
    ]
    xs = [point.x for point in shape_points]
    ys = [point.y for point in shape_points]
    return min(xs), min(ys), max(xs), max(ys)


def _subdivide_points(points: List[Vector2d], max_step: float) -> List[Vector2d]:
    """Subdivide line segments so gradient power can change along them."""
    if len(points) < 2 or max_step <= 0:
        return points

    subdivided = [points[0]]
    for start, end in zip(points, points[1:]):
        length = math.hypot(end.x - start.x, end.y - start.y)
        steps = max(1, int(math.ceil(length / max_step)))
        for idx in range(1, steps + 1):
            ratio = idx / steps
            subdivided.append(
                Vector2d(
                    start.x + (end.x - start.x) * ratio,
                    start.y + (end.y - start.y) * ratio,
                )
            )
    return subdivided


def apply_fill_power_to_hatch(
    hatch: PathSegment,
    fill: Fill,
    job: Job,
    to_shape: Transform,
    gradient_sample_step: float,
) -> None:
    """Assign constant or per-point fill power to one hatch segment.

    Args:
        hatch: Line in machine millimetres, updated in place.
        fill: Fill of the shape.
        job: Fill job.
        to_shape: Machine millimetres to the user space of the shape.
        gradient_sample_step: Shortest distance in mm between two powers.
    """
    if fill.gradient is None:
        hatch.power, hatch.powers = fill.power(job), None
        return
    hatch.points = _subdivide_points(hatch.points, gradient_sample_step)
    hatch.power = None
    hatch.powers = [
        fill.power(job, to_shape.apply_to_point(point)) for point in hatch.points
    ]


def _shows_nothing(elem: inkex.BaseElement, paint: str) -> bool:
    """Tell whether a paint is transparent for an element.

    Args:
        elem: Shape.
        paint: Value of its fill or stroke.

    Returns:
        True also for a gradient that is missing or transparent everywhere.
    """
    target_id = _paint_url_id(paint)
    if target_id is None:
        return _is_transparent_paint(paint)
    target = elem.root.getElementById(target_id)
    if target is None:
        fallback = _paint_fallback(paint)
        return fallback is None or _is_transparent_paint(fallback)
    if not isinstance(target, (inkex.LinearGradient, inkex.RadialGradient)):
        return False
    stops = _gradient_stops(_gradient_chain(target))
    return all(color[3] < _LEAST_OPACITY for _, color in stops)


def has_visible_fill(elem: inkex.BaseElement) -> bool:
    """Check whether an element has a fill color visible enough to hatch."""
    paint = elem.specified_style().get("fill")
    if paint is not None and _shows_nothing(elem, paint):
        return False
    return _fill_opacity(elem) > 0.0


def _has_visible_stroke(elem: inkex.BaseElement) -> bool:
    """Check whether the outline of an element is drawn.

    Args:
        elem: Shape.

    Returns:
        True also when the width cannot be read, not to lose a cut.
    """
    style = elem.specified_style()
    paint = style.get("stroke")
    if paint is None or _shows_nothing(elem, paint):
        return False
    opacity = _parse_opacity(style.get("stroke-opacity"))
    if effective_opacity(elem) * (1.0 if opacity is None else opacity) <= 0.0:
        return False
    # inkex does not know that this property is inherited.
    if any(
        owner.cascaded_style().get("-inkscape-stroke") == "hairline"
        for owner in (elem, *elem.iterancestors())
    ):
        return True
    width = re.match(r"\s*([-+.\deE]+)", style.get("stroke-width") or "1")
    return width is None or _parse_opacity(width[1]) != 0.0


def is_painted(elem: inkex.BaseElement) -> bool:
    """Check whether an element shows a fill or an outline.

    Drawings often hold frames without any of them, left by icons and
    imported files. They cannot be seen in Inkscape.

    Args:
        elem: Shape.
    """
    return has_visible_fill(elem) or _has_visible_stroke(elem)


def fill_rule(elem: inkex.BaseElement) -> str:
    """Resolve the SVG fill rule used to hatch a filled element."""
    value = elem.specified_style().get("fill-rule") or "nonzero"
    normalized = value.strip().lower().replace("-", "")
    return "evenodd" if normalized == "evenodd" else "nonzero"
