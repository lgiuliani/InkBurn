"""Removal of lines cut twice, such as the common edge of two parts."""

import math
from itertools import groupby
from operator import itemgetter
from typing import Dict, Iterable, Iterator, List, Set, Tuple

from inkex.transforms import Vector2d

from models.path import PathSegment, PathType, distance

SHARED_TOLERANCE = 0.02
"""Lines up to this distance apart, in mm, are the same cut."""

_ROUNDING = 1e-6
"""Margin in mm that keeps lines right at the tolerance on the same side,
wherever they are on the page."""

_DOT_LENGTH = 10.0 * SHARED_TOLERANCE
"""Shorter contours, in mm, are not compared with themselves: their opposite
sides are the same cut, and they would disappear."""

_CELL = 1.0

Line = Tuple[float, float, float, float]
Interval = Tuple[float, float]
Move = Tuple[Vector2d, Vector2d, float]
Cell = Tuple[int, int]


class _EdgeIndex:
    """Grid of straight moves, to find those that overlap another one.

    Works on plain floats: vector objects are too slow for large drawings.
    """

    def __init__(self) -> None:
        """Start with an empty grid."""
        self._cells: Dict[Cell, List[Line]] = {}

    def add(self, start: Vector2d, end: Vector2d) -> None:
        """Store a move.

        Args:
            start: Start of the move.
            end: End of the move, different from the start.
        """
        line = (start.x, start.y, end.x, end.y)
        for cell in _crossed(line):
            self._cells.setdefault(cell, []).append(line)

    def update(self, other: "_EdgeIndex") -> None:
        """Store the moves of another grid.

        Args:
            other: Grid to copy.
        """
        for cell, lines in other._cells.items():
            self._cells.setdefault(cell, []).extend(lines)

    def overlaps(self, start: Vector2d, end: Vector2d) -> List[Interval]:
        """Find the parts of a move that follow a stored one.

        Args:
            start: Start of the move.
            end: End of the move, different from the start.

        Returns:
            Distances from the start, as ``(from, to)`` pairs.
        """
        if not self._cells:
            return []
        line = (start.x, start.y, end.x, end.y)
        near = {
            (x + dx, y + dy)
            for x, y in _crossed(line)
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
        }
        found = {other for cell in near for other in self._cells.get(cell, ())}
        return _overlaps(line, found)


def _crossed(line: Line) -> Set[Cell]:
    """List the cells met by points spread along a move.

    Args:
        line: Start and end coordinates.

    Returns:
        Grid cells; the points are at most half a cell apart.
    """
    x1, y1, x2, y2 = line
    steps = math.ceil(math.hypot(x2 - x1, y2 - y1) / (_CELL / 2.0))
    return {
        (
            math.floor((x1 + (x2 - x1) * k / steps) / _CELL),
            math.floor((y1 + (y2 - y1) * k / steps) / _CELL),
        )
        for k in range(steps + 1)
    }


def _overlaps(line: Line, others: Iterable[Line]) -> List[Interval]:
    """Find where a move lies on other ones.

    Args:
        line: Start and end coordinates of the move.
        others: Moves to compare with.

    Returns:
        Distances from the start of *line*, as sorted ``(from, to)`` pairs
        that do not touch.
    """
    x, y, end_x, end_y = line
    length = math.hypot(end_x - x, end_y - y)
    ux, uy = (end_x - x) / length, (end_y - y) / length
    limit = SHARED_TOLERANCE + _ROUNDING
    found: List[Interval] = []
    for x1, y1, x2, y2 in others:
        low_gap = (y1 - y) * ux - (x1 - x) * uy
        high_gap = (y2 - y) * ux - (x2 - x) * uy
        if (low_gap > limit and high_gap > limit) or (
            low_gap < -limit and high_gap < -limit
        ):
            continue
        low = (x1 - x) * ux + (y1 - y) * uy
        high = (x2 - x) * ux + (y2 - y) * uy
        if high < low:
            low, high, low_gap, high_gap = high, low, high_gap, low_gap
        first, last = max(0.0, low), min(length, high)
        # Moves that only meet, or cross, have almost no common length.
        if last - first <= min(limit, length / 2.0, (high - low) / 2.0):
            continue
        slope = (high_gap - low_gap) / (high - low)
        if (
            abs(low_gap + (first - low) * slope) <= limit
            and abs(low_gap + (last - low) * slope) <= limit
        ):
            found.append((first, last))
    return _join(found, length)


def _join(intervals: List[Interval], length: float) -> List[Interval]:
    """Join the intervals separated by less than the tolerance.

    Args:
        intervals: ``(from, to)`` pairs along a move.
        length: Length of the move; intervals that nearly reach an end are
            extended to it.

    Returns:
        Sorted pairs that do not touch.
    """
    joined: List[Interval] = []
    for first, last in sorted(intervals):
        if first <= SHARED_TOLERANCE:
            first = 0.0
        if length - last <= SHARED_TOLERANCE:
            last = length
        if joined and first - joined[-1][1] <= SHARED_TOLERANCE:
            joined[-1] = (joined[-1][0], max(joined[-1][1], last))
        else:
            joined.append((first, last))
    return joined


def merge_shared_lines(
    segments: List[PathSegment], power: float
) -> List[Tuple[int, PathSegment]]:
    """Keep a single cut where several contours follow the same line.

    A tab of any of these contours stays uncut.

    Args:
        segments: Contours in cutting preference order.
        power: S value of contours without their own powers.

    Returns:
        ``(index of the source contour, piece)`` pairs. Contours that share
        nothing are returned as they are.
    """
    tabs, burnt = _EdgeIndex(), _EdgeIndex()
    for segment in segments:
        for start, end, value in _moves(segment, power):
            if value == 0:
                tabs.add(start, end)
    return [
        (idx, piece)
        for idx, segment in enumerate(segments)
        for piece in _unshared(segment, power, tabs, burnt)
    ]


def drop_duplicates(segments: List[PathSegment]) -> List[int]:
    """Find the contours to keep when some are drawn several times.

    Args:
        segments: Contours in machine millimetres.

    Returns:
        Indices of the contours that differ from every earlier one.
    """
    kept: List[int] = []
    corners = [_corners(segment) for segment in segments]
    seen: Dict[Tuple[int, int], List[int]] = {}
    for idx, segment in enumerate(segments):
        low, high = corners[idx]
        cell = (round((low.x + high.x) / 2.0), round((low.y + high.y) / 2.0))
        near = (
            other
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for other in seen.get((cell[0] + dx, cell[1] + dy), ())
        )
        if any(
            _close(corners[other], corners[idx])
            and _same(segments[other], segment)
            for other in near
        ):
            continue
        kept.append(idx)
        seen.setdefault(cell, []).append(idx)
    return kept


def _corners(segment: PathSegment) -> Tuple[Vector2d, Vector2d]:
    """Lowest and highest corners of the bounding box of a contour."""
    xs, ys = [p.x for p in segment.points], [p.y for p in segment.points]
    return Vector2d(min(xs), min(ys)), Vector2d(max(xs), max(ys))


def _close(
    first: Tuple[Vector2d, Vector2d], second: Tuple[Vector2d, Vector2d]
) -> bool:
    """Check whether two bounding boxes are the same."""
    return all(distance(a, b) <= SHARED_TOLERANCE for a, b in zip(first, second))


def _same(first: PathSegment, second: PathSegment) -> bool:
    """Check whether two contours follow the same line from end to end."""
    return all(
        {idx for idx, _piece in merge_shared_lines(pair, 1.0)} == {0}
        for pair in ([first, second], [second, first])
    )


def _moves(segment: PathSegment, power: float) -> Iterator[Move]:
    """Yield the moves of a contour that have a length."""
    powers = segment.powers or [power] * len(segment.points)
    for start, end, value in zip(segment.points, segment.points[1:], powers[1:]):
        if distance(start, end) > 0:
            yield start, end, value


def _split(
    move: Move, tabs: _EdgeIndex, burnt: _EdgeIndex
) -> Iterator[Tuple[Move, bool]]:
    """Cut a move where it starts or stops being shared.

    Args:
        move: Burning move.
        tabs: Moves left uncut.
        burnt: Moves already cut.

    Yields:
        Parts of the move, and whether each one is already cut.
    """
    start, end, power = move
    length = distance(start, end)
    done, blank = burnt.overlaps(start, end), tabs.overlaps(start, end)
    stops = sorted({0.0, length, *(at for pair in (*done, *blank) for at in pair)})
    for low, high in zip(stops, stops[1:]):
        middle = (low + high) / 2.0
        is_done = any(a <= middle <= b for a, b in done)
        is_blank = any(a <= middle <= b for a, b in blank)
        # Unchanged ends keep the exact coordinates of the contour.
        first = start if low == 0 else start + (end - start) * (low / length)
        last = end if high == length else start + (end - start) * (high / length)
        yield (first, last, 0.0 if is_blank else power), is_done


def _is_brief(moves: List[Move], length: float) -> bool:
    """Tell whether moves are too short to lift the beam over them.

    Args:
        moves: Consecutive moves already cut.
        length: Length of their contour.

    Returns:
        True for a detail of a larger contour, within the tolerance.
    """
    total = sum(distance(start, end) for start, end, _power in moves)
    return total <= SHARED_TOLERANCE < length


def _unshared(
    segment: PathSegment, power: float, tabs: _EdgeIndex, burnt: _EdgeIndex
) -> List[PathSegment]:
    """Remove from a contour what is already cut, and record the rest.

    Args:
        segment: Contour.
        power: S value of contours without their own powers.
        tabs: Moves left uncut.
        burnt: Moves already cut, updated in place.

    Returns:
        Remaining pieces, or the contour itself when nothing is shared.
    """
    parts: List[Tuple[Move, bool]] = []
    own = _EdgeIndex() if segment.length <= _DOT_LENGTH else burnt
    changed = False
    for move in _moves(segment, power):
        if move[2] == 0:
            parts.append((move, False))
            continue
        split = list(_split(move, tabs, burnt))
        changed |= len(split) > 1 or split[0][1] or split[0][0][2] == 0
        for part, is_done in split:
            if not is_done and part[2]:
                # Only what is really cut, or errors would add up.
                own.add(part[0], part[1])
        parts += split
    if own is not burnt:
        burnt.update(own)
    if not changed:
        return [segment]
    runs: List[List[Move]] = [[]]
    for is_done, group in groupby(parts, key=itemgetter(1)):
        moves = [move for move, _is_done in group]
        if is_done and _is_brief(moves, segment.length):
            is_done = False
        if is_done:
            runs.append([])
        else:
            runs[-1] += moves
    is_whole = len(runs) == 1
    if segment.path_type is PathType.CLOSED and not is_whole:
        # The contour may start in the middle of a piece.
        runs[0] = runs.pop() + runs[0]
    pieces = []
    for run in runs:
        while run and run[0][2] == 0 and not is_whole:
            run.pop(0)
        while run and run[-1][2] == 0 and not is_whole:
            run.pop()
        if sum(distance(a, b) for a, b, value in run if value) > SHARED_TOLERANCE:
            pieces.append(
                PathSegment(
                    [run[0][0], *(end for _start, end, _value in run)],
                    segment.element_id,
                    segment.element_type,
                    segment.path_type if is_whole else PathType.OPEN,
                    powers=[power, *(value for _start, _end, value in run)],
                )
            )
    return pieces
