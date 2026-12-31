"""Motion adjustments for back-and-forth engraving lines.

Fast scan lines (raster rows and fill hatches) need two corrections:

* overscan, so that the head reaches its feed rate before the first burnt
  dot and only brakes after the last one;
* a line shift, because the beam reacts with a delay that moves forward and
  backward lines in opposite directions.
"""

import math
from collections.abc import Sequence
from typing import List

import numpy as np
from inkex.transforms import Vector2d

from models.path import PathSegment, distance


def overscan_distance(speed: float, acceleration: float) -> float:
    """Distance needed to reach a feed rate from standstill.

    Args:
        speed: Feed rate in mm/min.
        acceleration: Machine acceleration in mm/s², 0 when unknown.

    Returns:
        ``v² / (2a)`` in mm, or 0 when the acceleration is unknown.
    """
    if acceleration <= 0:
        return 0.0
    return (speed / 60.0) ** 2 / (2.0 * acceleration)


def scan_offset(table: Sequence[tuple[float, float]], speed: float) -> float:
    """Look up the gap between forward and backward lines at a feed rate.

    Values are interpolated linearly, starting from no gap at standstill.
    Above the last entry, its value is kept.

    Args:
        table: ``(speed, offset)`` pairs in mm/min and mm, by rising speed.
        speed: Feed rate in mm/min.

    Returns:
        Gap in mm (0 when the table is empty).

    Raises:
        ValueError: If the table holds a value that is not finite.
    """
    if not all(math.isfinite(value) for entry in table for value in entry):
        raise ValueError(f"Scan offsets must be finite: {table}")
    speeds, offsets = zip((0.0, 0.0), *table)
    return float(np.interp(speed, speeds, offsets))


def adjust_scan_line(
    segment: PathSegment, power: float, overscan: float, offset: float
) -> PathSegment:
    """Apply the line shift and the overscan to one straight scan line.

    The line moves back by half of *offset* against its own direction, so
    forward and backward lines meet in the middle. Overscan moves are added
    at both ends with zero power.

    Args:
        segment: Straight open segment in machine millimetres.
        power: S value used when the segment carries none.
        overscan: Length added at each end in mm.
        offset: Gap between forward and backward lines in mm.

    Returns:
        New segment with per-point powers, or *segment* itself when there is
        nothing to change.

    Raises:
        ValueError: If *overscan* or *offset* is not finite.
    """
    if not (math.isfinite(overscan) and math.isfinite(offset)):
        raise ValueError(f"Overscan and offset must be finite: {overscan}, {offset}")
    length = distance(segment.start_point, segment.end_point)
    if length == 0 or (overscan == 0 and offset == 0):
        return segment

    direction = (segment.end_point - segment.start_point) * (1.0 / length)
    points: List[Vector2d] = list(segment.points)
    if offset:
        shift = direction * (offset / 2.0)
        points = [point - shift for point in points]
    line_power = power if segment.power is None else segment.power
    powers = list(segment.powers or [line_power] * len(points))
    if overscan > 0:
        points = [
            points[0] - direction * overscan,
            *points,
            points[-1] + direction * overscan,
        ]
        powers = [0.0, 0.0, *powers[1:], 0.0]
    return PathSegment(
        points=points,
        element_id=segment.element_id,
        element_type=segment.element_type,
        path_type=segment.path_type,
        powers=powers,
    )
