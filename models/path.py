"""Path-related data models for InkBurn extension.

Contains geometry primitives and G-code generation state used by the
path extractor, optimizer, and code generator.
"""

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional

from inkex.transforms import Vector2d

from constants import CLOSED_PATH_TOLERANCE


class PathType(Enum):
    """Whether a path segment forms a closed loop or is open."""

    CLOSED = "closed"
    OPEN = "open"


def distance(p1: Vector2d, p2: Vector2d) -> float:
    """Calculate Euclidean distance between two points.

    Args:
        p1: First point.
        p2: Second point.

    Returns:
        Distance between points.
    """
    return math.hypot(p2.x - p1.x, p2.y - p1.y)


@dataclass(slots=True)
class PathSegment:
    """Represents a continuous path segment with metadata.

    Attributes:
        points: Ordered list of 2-D vertices.
        element_id: SVG element ``id`` this segment was extracted from.
        element_type: SVG tag name (e.g. ``path``, ``rect``).
        path_type: Whether the segment is closed or open.
        power: Optional per-segment laser power override.
        powers: Optional per-point laser power values.
    """

    points: List[Vector2d]
    element_id: str
    element_type: str
    path_type: PathType = PathType.OPEN
    power: Optional[float] = None
    powers: Optional[List[float]] = None

    _length: float = field(default=-1.0, init=False, repr=False, compare=False)

    @property
    def start_point(self) -> Vector2d:
        """Get the starting point of the segment."""
        return self.points[0] if self.points else Vector2d(0, 0)

    @property
    def end_point(self) -> Vector2d:
        """Get the ending point of the segment."""
        return self.points[-1] if self.points else Vector2d(0, 0)

    @property
    def length(self) -> float:
        """Calculate total length of the segment."""
        if self._length < 0:
            if len(self.points) < 2:
                self._length = 0.0
            else:
                self._length = sum(
                    distance(a, b) for a, b in zip(self.points, self.points[1:])
                )
        return self._length

    def reverse(self) -> "PathSegment":
        """Return a reversed copy; each move keeps its power."""
        powers = self.powers
        return PathSegment(
            points=list(reversed(self.points)),
            element_id=self.element_id,
            element_type=self.element_type,
            path_type=self.path_type,
            power=self.power,
            powers=[powers[0], *reversed(powers[1:])] if powers else None,
        )

    def is_closed(self) -> bool:
        """Check if path forms a closed loop."""
        if len(self.points) < 3:
            return False
        return distance(self.start_point, self.end_point) < CLOSED_PATH_TOLERANCE


class LineStream:
    """Lines computed again each time they are read, instead of being kept.

    A large image has millions of points, which would fill the memory.
    """

    def __init__(self, read: Callable[[], Iterator[PathSegment]]) -> None:
        """Initialize the stream.

        Args:
            read: Starts a new reading of the lines, always the same ones.
        """
        self._read = read

    def __iter__(self) -> Iterator[PathSegment]:
        """Start a new reading."""
        return self._read()

    def __bool__(self) -> bool:
        """Tell whether there is a line."""
        return next(self._read(), None) is not None


Lines = List[PathSegment] | LineStream
"""Lines of a job, kept or not."""


@dataclass(slots=True)
class GCodeState:
    """Tracks the current state of G-code generation to avoid redundancy.

    Attributes:
        x: Last emitted X coordinate.
        y: Last emitted Y coordinate.
        command: Last emitted G command (``G0`` or ``G1``).
        power: Last emitted S value.
        speed: Last emitted F value.
        laser: Active laser command (``M3``/``M4``) or ``None`` when off.
        air: Air-assist state, ``None`` while unknown (controller default).
    """

    x: Optional[float] = None
    y: Optional[float] = None
    command: Optional[str] = None
    power: Optional[int] = None
    speed: Optional[int] = None
    laser: Optional[str] = None
    air: Optional[bool] = None

    def reset(self) -> None:
        """Reset all state values."""
        self.x = None
        self.y = None
        self.command = None
        self.power = None
        self.speed = None
        self.laser = None
        self.air = None


@dataclass(slots=True)
class Bounds:
    """Bounding box of the emitted moves, in machine millimetres.

    Attributes:
        x_min: Lowest X.
        y_min: Lowest Y.
        x_max: Highest X.
        y_max: Highest Y.
    """

    x_min: float = math.inf
    y_min: float = math.inf
    x_max: float = -math.inf
    y_max: float = -math.inf

    def add(self, x: float, y: float) -> None:
        """Extend the box to contain a point.

        Args:
            x: X coordinate.
            y: Y coordinate.
        """
        # Called for every move: comparisons are faster than min() and max().
        if x < self.x_min:
            self.x_min = x
        if x > self.x_max:
            self.x_max = x
        if y < self.y_min:
            self.y_min = y
        if y > self.y_max:
            self.y_max = y

    @property
    def is_empty(self) -> bool:
        """Whether no point was added."""
        return self.x_min > self.x_max

    @property
    def width(self) -> float:
        """Extent along X."""
        return self.x_max - self.x_min

    @property
    def height(self) -> float:
        """Extent along Y."""
        return self.y_max - self.y_min

    def exceeds(self, width: float, height: float) -> bool:
        """Check whether the box leaves the work area.

        Args:
            width: Work area width, 0 when unknown.
            height: Work area height, 0 when unknown.

        Returns:
            True for any negative coordinate or a known limit exceeded.
        """
        return (
            self.x_min < 0
            or self.y_min < 0
            or (width > 0 and self.x_max > width)
            or (height > 0 and self.y_max > height)
        )


@dataclass(slots=True)
class OptimizationMetrics:
    """Metrics collected during path optimization.

    Attributes:
        original_travel_distance: Travel distance before optimization.
        optimized_travel_distance: Travel distance after optimization.
        paths_reversed: Number of segments reversed for shorter travel.
    """

    original_travel_distance: float = 0.0
    optimized_travel_distance: float = 0.0
    paths_reversed: int = 0

    @property
    def travel_savings(self) -> float:
        """Calculate travel distance savings percentage."""
        if self.original_travel_distance == 0:
            return 0.0
        return (
            (self.original_travel_distance - self.optimized_travel_distance)
            / self.original_travel_distance
            * 100
        )
