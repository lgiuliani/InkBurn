"""Drawing of the kerf and scan offset tests in the document.

Like the test grid, they are ordinary layers with their own jobs.
"""

from typing import List, Tuple

import inkex

from models.calibration import LINE_SPACING, KerfPlan, ScanOffsetPlan
from models.grid import GRID_SETTINGS
from models.layer import MATERIAL_ATTRIBUTE
from svg_grid import (
    LINE_HEIGHT,
    MARGIN,
    heaviest_first,
    new_layer,
    page_millimetres,
    text_line,
)

_TEXT_GAP = 3.0
_LABEL_SPACE = 14.0
_BLOCK_GAP = 4.0


def draw_kerf_test(
    svg: inkex.SvgDocumentElement, plan: KerfPlan
) -> Tuple[float, float]:
    """Add a kerf test to a document.

    The inner lines and the outline are separate paths, so that each line is
    cut once. The export cuts the inside first: the strips cannot move.

    Args:
        svg: Document to complete.
        plan: Test to draw.

    Returns:
        Width and height needed from the corner of the page, in mm.
    """
    group = _new_group(svg, "Kerf test")
    top = _top(plan.title() if plan.label_job else [])
    width = plan.strips * plan.strip_width
    layer = new_layer(svg, "Kerf", plan.cut_job())
    if plan.material:
        layer.set(MATERIAL_ATTRIBUTE, plan.material)
    shapes: List[inkex.ShapeElement] = [
        inkex.PathElement.new(
            f"M {MARGIN + index * plan.strip_width:g} {top:g} v {plan.height:g}"
        )
        for index in range(1, plan.strips)
    ]
    shapes.append(inkex.Rectangle.new(MARGIN, top, width, plan.height))
    for shape in shapes:
        shape.set("style", "fill:none;stroke:#000000;stroke-width:0.1")
        layer.append(shape)
    group.append(layer)
    if plan.label_job:
        labels = new_layer(svg, "Labels", plan.label_job)
        labels.extend(_title(plan.title()))
        group.append(labels)
    return MARGIN + width, top + plan.height


def draw_scan_offset_test(
    svg: inkex.SvgDocumentElement, plan: ScanOffsetPlan
) -> Tuple[float, float]:
    """Add a scan offset test to a document.

    Args:
        svg: Document to complete.
        plan: Test to draw.

    Returns:
        Width and height needed from the corner of the page, in mm.
    """
    group = _new_group(svg, "Scan offset test")
    top = _top(plan.title() if plan.label_job else [])
    left = MARGIN + _LABEL_SPACE
    height = plan.lines * LINE_SPACING
    texts = _title(plan.title())
    # The topmost layer runs first: labels, then the fastest block.
    for row, speed in heaviest_first(plan.speeds):
        name = GRID_SETTINGS["speed"].text(speed)
        y = top + row * (height + _BLOCK_GAP)
        block = inkex.Rectangle.new(left, y, plan.length, height)
        block.set("style", "fill:#000000;stroke:none")
        layer = new_layer(svg, name, plan.block_job(speed))
        layer.append(block)
        group.append(layer)
        texts.append(text_line(name, left - 2.0, y + height / 2.0 + 1.0, "end"))
    if plan.label_job:
        labels = new_layer(svg, "Labels", plan.label_job)
        labels.extend(texts)
        group.append(labels)
    count = len(plan.speeds.values())
    return left + plan.length, top + count * (height + _BLOCK_GAP) - _BLOCK_GAP


def _new_group(svg: inkex.SvgDocumentElement, name: str) -> inkex.Layer:
    """Add an empty layer drawn in page millimetres."""
    group = inkex.Layer.new(name)
    group.set("id", svg.get_unique_id("material-test"))
    group.transform = page_millimetres(svg)
    svg.append(group)
    return group


def _top(title: List[str]) -> float:
    """Top of the pattern in mm, under its title."""
    return MARGIN + LINE_HEIGHT * len(title) + (_TEXT_GAP if title else 0.0)


def _title(lines: List[str]) -> List[inkex.TextElement]:
    """Write the title in the corner of the page."""
    return [
        text_line(line, MARGIN, MARGIN + LINE_HEIGHT * position, "start")
        for position, line in enumerate(lines, start=1)
    ]
