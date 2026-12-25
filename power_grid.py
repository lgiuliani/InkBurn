"""Inkscape extension entry point — power / speed test grid.

Adds ordinary layers to the document: one square per power and speed pair,
each with its own job, and a layer of labels. The grid is then exported like
any other drawing.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

from argparse import ArgumentParser
from typing import List

import inkex
from inkex.transforms import Transform

from geometry.units import document_to_machine
from models.job import Job, JobType, LaserMode
from models.machine import MachineSettings
from persistence.preferences import load_machine_settings

_MARGIN = 10.0
"""Distance from the page corner to the labels, in mm."""

_LABEL_SPACE = 14.0
_FONT_SIZE = 3.0


def spread(lowest: int, highest: int, steps: int) -> List[int]:
    """Share values evenly between two bounds, both included.

    Args:
        lowest: First value.
        highest: Last value.
        steps: Number of values; the highest one is used when there is one.

    Returns:
        Rounded values in rising order.
    """
    if steps == 1:
        return [highest]
    return [
        round(lowest + (highest - lowest) * idx / (steps - 1)) for idx in range(steps)
    ]


class PowerSpeedGrid(inkex.EffectExtension):
    """Inkscape effect that draws a material test grid."""

    def add_arguments(self, pars: ArgumentParser) -> None:
        """Declare the options of the dialog.

        Args:
            pars: Argument parser of the extension.
        """
        pars.add_argument("--job_type", type=JobType, default=JobType.FILL)
        pars.add_argument("--laser_mode", type=LaserMode, default=LaserMode.M4)
        for name, default in (
            ("power_min", 200), ("power_max", 1000), ("power_steps", 5),
            ("speed_min", 1000), ("speed_max", 5000), ("speed_steps", 5),
            ("passes", 1), ("label_power", 300), ("label_speed", 1000),
        ):
            pars.add_argument(f"--{name}", type=int, default=default)
        for name, size in (("spacing", 0.1), ("cell", 8.0), ("gap", 3.0)):
            pars.add_argument(f"--{name}", type=float, default=size)

    def effect(self) -> None:
        """Add the grid to the document."""
        options = self.options
        self._check_limits(load_machine_settings())
        powers = spread(options.power_min, options.power_max, options.power_steps)
        speeds = spread(options.speed_min, options.speed_max, options.speed_steps)

        grid = inkex.Layer.new("Test grid")
        grid.set("id", self.svg.get_unique_id("test-grid"))
        grid.transform = self._page_millimetres()
        self.svg.append(grid)
        # The topmost layer runs first: labels, then the lightest squares.
        for column, power in reversed(list(enumerate(powers))):
            for row, speed in enumerate(speeds):
                grid.append(self._square(column, row, power, speed))
        grid.append(self._labels(powers, speeds))

        pitch = options.cell + options.gap
        width = _MARGIN + _LABEL_SPACE + pitch * len(powers)
        height = _MARGIN + _LABEL_SPACE + pitch * len(speeds)
        page_width = self.svg.to_dimensional(self.svg.viewport_width, "mm")
        page_height = self.svg.to_dimensional(self.svg.viewport_height, "mm")
        if width > page_width or height > page_height:
            inkex.errormsg(
                f"The grid needs {width:.0f} x {height:.0f} mm and leaves the page."
            )

    def _check_limits(self, settings: MachineSettings) -> None:
        """Refuse values that the export would clamp.

        Args:
            settings: Machine limits.

        Raises:
            inkex.AbortExtension: If a value is above a limit or a range is
                reversed.
        """
        options = self.options
        if max(options.power_max, options.label_power) > settings.max_power:
            raise inkex.AbortExtension(
                f"The highest power is above the machine limit (S{settings.max_power})."
            )
        if max(options.speed_max, options.label_speed) > settings.max_speed:
            raise inkex.AbortExtension(
                "The highest speed is above the machine limit "
                f"({settings.max_speed} mm/min)."
            )
        if (
            options.power_min > options.power_max
            or options.speed_min > options.speed_max
        ):
            raise inkex.AbortExtension("The lowest value is above the highest one.")

    def _page_millimetres(self) -> Transform:
        """Transform from page millimetres (Y down) to document units."""
        to_machine = document_to_machine(self.svg)
        height = self.svg.to_dimensional(self.svg.viewport_height, "mm")
        flip = Transform(((1.0, 0.0, 0.0), (0.0, -1.0, height)))
        return -(flip @ to_machine)

    def _new_layer(self, label: str, job: Job) -> inkex.Layer:
        """Create a layer that runs one job.

        Args:
            label: Layer name.
            job: Job of the layer.

        Returns:
            New layer, not attached yet.
        """
        layer = inkex.Layer.new(label)
        layer.set("id", self.svg.get_unique_id("test-cell"))
        layer.set("data-job-0", job.to_json())
        return layer

    def _square(self, column: int, row: int, power: int, speed: int) -> inkex.Layer:
        """Draw one test square in its own layer.

        Args:
            column: Position along X.
            row: Position along Y.
            power: S value.
            speed: Feed rate in mm/min.

        Returns:
            Layer holding the square.
        """
        options = self.options
        job = Job.create_default(options.job_type)
        job.laser_mode = options.laser_mode
        job.speed, job.power_max, job.passes = speed, power, options.passes
        if options.job_type is JobType.FILL:
            job.params.update({"spacing": options.spacing, "angle": 0.0})
            style = "fill:#000000;stroke:none"
        else:
            if options.job_type is JobType.CUT:
                job.params["kerf"] = False
            style = "fill:none;stroke:#000000;stroke-width:0.1"
        layer = self._new_layer(f"S{power} F{speed}", job)
        start = _MARGIN + _LABEL_SPACE
        pitch = options.cell + options.gap
        square = inkex.Rectangle.new(
            start + column * pitch, start + row * pitch, options.cell, options.cell
        )
        square.set("style", style)
        layer.append(square)
        return layer

    def _labels(self, powers: List[int], speeds: List[int]) -> inkex.Layer:
        """Write the powers above the columns and the speeds beside the rows.

        Args:
            powers: S value of each column.
            speeds: Feed rate of each row.

        Returns:
            Layer of labels, drawn on the line at low power.
        """
        options = self.options
        job = Job.create_default(JobType.CONTOUR)
        job.speed, job.power_max = options.label_speed, options.label_power
        layer = self._new_layer("Labels", job)
        start = _MARGIN + _LABEL_SPACE
        pitch = options.cell + options.gap
        for column, power in enumerate(powers):
            x = start + column * pitch + options.cell / 2.0
            layer.append(_text(f"S{power}", x, start - 2.0, "middle"))
        for row, speed in enumerate(speeds):
            y = start + row * pitch + (options.cell + _FONT_SIZE * 0.7) / 2.0
            layer.append(_text(f"F{speed}", start - 2.0, y, "end"))
        return layer


def _text(text: str, x: float, y: float, anchor: str) -> inkex.TextElement:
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


if __name__ == "__main__":
    PowerSpeedGrid().run()
