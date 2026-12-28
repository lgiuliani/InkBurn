"""Drawing of a test grid in the document.

The grid is made of ordinary layers: one square per layer, each with its own
job, and a layer of labels. It is then exported like any other drawing.
"""

from typing import List, Tuple

import inkex
from inkex.transforms import Transform

from geometry.units import document_to_machine
from models.grid import GRID_SETTINGS, Axis, GridPlan
from models.job import Job, JobType
from models.layer import MATERIAL_ATTRIBUTE

MARGIN = 10.0
"""Distance from the page corner to the labels, in mm."""

_LABEL_SPACE = 14.0
_START = MARGIN + _LABEL_SPACE
_FONT_SIZE = 3.0
LINE_HEIGHT = 4.5
"""Distance between two lines of a title, in mm."""


def draw_grid(svg: inkex.SvgDocumentElement, plan: GridPlan) -> None:
    """Add a test grid to a document.

    Args:
        svg: Document to complete.
        plan: Grid to draw.
    """
    grid = inkex.Layer.new("Test grid")
    grid.set("id", svg.get_unique_id("test-grid"))
    grid.transform = page_millimetres(svg)
    svg.append(grid)
    # The topmost layer runs first: labels, then the lightest squares.
    for column, column_value in heaviest_first(plan.columns):
        for row, row_value in heaviest_first(plan.rows):
            layer = new_layer(
                svg,
                f"{GRID_SETTINGS[plan.columns.name].full_text(column_value)} "
                f"{GRID_SETTINGS[plan.rows.name].full_text(row_value)}",
                plan.job_at(column_value, row_value),
            )
            if plan.material:
                layer.set(MATERIAL_ATTRIBUTE, plan.material)
            layer.append(_square(plan, column, row))
            grid.append(layer)
    if plan.label_job is not None:
        labels = new_layer(svg, "Labels", plan.label_job)
        labels.extend(_title(plan) + _axis_labels(plan))
        grid.append(labels)


def grid_size(plan: GridPlan) -> Tuple[float, float]:
    """Measure a grid from the corner of the page.

    Args:
        plan: Grid to measure.

    Returns:
        Width and height in mm.
    """
    pitch = plan.cell + plan.gap
    return (
        _START + pitch * len(plan.columns.values()) - plan.gap,
        _START + pitch * len(plan.rows.values()) - plan.gap,
    )


def heaviest_first(axis: Axis) -> List[Tuple[int, float]]:
    """List the values of an axis, those that burn the most first.

    Args:
        axis: Columns or rows.

    Returns:
        Position and value of each column or row.
    """
    values = list(enumerate(axis.values()))
    return values[::-1] if GRID_SETTINGS[axis.name].burns_more else values


def page_millimetres(svg: inkex.SvgDocumentElement) -> Transform:
    """Transform from page millimetres (Y down) to document units."""
    height = svg.to_dimensional(svg.viewport_height, "mm")
    flip = Transform(((1.0, 0.0, 0.0), (0.0, -1.0, height)))
    return -(flip @ document_to_machine(svg))


def new_layer(svg: inkex.SvgDocumentElement, label: str, job: Job) -> inkex.Layer:
    """Create a layer that runs one job.

    Args:
        svg: Document, for a free id.
        label: Layer name.
        job: Job of the layer.

    Returns:
        New layer, not attached yet.
    """
    layer = inkex.Layer.new(label)
    layer.set("id", svg.get_unique_id("test-cell"))
    layer.set("data-job-0", job.to_json())
    return layer


def _square(plan: GridPlan, column: int, row: int) -> inkex.Rectangle:
    """Draw one test square.

    Args:
        plan: Grid to draw.
        column: Position along X.
        row: Position along Y.

    Returns:
        Square, filled for an engraving and outlined otherwise.
    """
    pitch = plan.cell + plan.gap
    square = inkex.Rectangle.new(
        _START + column * pitch, _START + row * pitch, plan.cell, plan.cell
    )
    square.set(
        "style",
        "fill:#000000;stroke:none"
        if plan.job.type is JobType.FILL
        else "fill:none;stroke:#000000;stroke-width:0.1",
    )
    return square


def _axis_labels(plan: GridPlan) -> List[inkex.TextElement]:
    """Write the values above the columns and beside the rows.

    Args:
        plan: Grid to draw.

    Returns:
        New text elements.
    """
    pitch = plan.cell + plan.gap
    columns, rows = GRID_SETTINGS[plan.columns.name], GRID_SETTINGS[plan.rows.name]
    return [
        text_line(
            columns.text(value),
            _START + column * pitch + plan.cell / 2.0,
            _START - 2.0,
            "middle",
        )
        for column, value in enumerate(plan.columns.values())
    ] + [
        text_line(
            rows.text(value),
            _START - 2.0,
            _START + row * pitch + (plan.cell + _FONT_SIZE * 0.7) / 2.0,
            "end",
        )
        for row, value in enumerate(plan.rows.values())
    ]


def _title(plan: GridPlan) -> List[inkex.TextElement]:
    """Write the title above the labels of the columns.

    Args:
        plan: Grid to draw.

    Returns:
        One text element per line.
    """
    return [
        text_line(line, MARGIN, _START - 2.0 - LINE_HEIGHT * position, "start")
        for position, line in enumerate(reversed(plan.title()), start=1)
    ]


def text_line(text: str, x: float, y: float, anchor: str) -> inkex.TextElement:
    """Create a label.

    Args:
        text: Content.
        x: Anchor position in mm.
        y: Baseline position in mm.
        anchor: SVG ``text-anchor`` value.

    Returns:
        New text element.
    """
    element = inkex.TextElement(x=str(x), y=str(y))
    element.set(
        "style",
        f"font-size:{_FONT_SIZE}px;font-family:sans-serif;text-anchor:{anchor};"
        "fill:#000000",
    )
    element.text = text
    return element
