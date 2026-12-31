"""Job duration estimate based on the GRBL 1.1 motion planner."""

import math
from itertools import accumulate, repeat
from typing import List, Tuple

JUNCTION_DEVIATION = 0.01
"""GRBL default for ``$11``, in mm."""

LOOK_AHEAD = 15
"""Moves GRBL can plan ahead; it must be able to stop after the last one."""

_CHUNK = 4096

Move = Tuple[float, float, float, float]


class TimeEstimator:
    """Accumulates the duration of a sequence of moves.

    Speeds follow the GRBL planner: constant acceleration, corner speed from
    the junction deviation and a limited look-ahead. Memory use is bounded.

    Attributes:
        acceleration: Acceleration in mm/s², 0 to ignore it.
    """

    def __init__(self, acceleration: float) -> None:
        """Initialize the estimator at standstill.

        Args:
            acceleration: Acceleration in mm/s², 0 when unknown.
        """
        self.acceleration = acceleration
        self._seconds = 0.0
        self._entry_square = 0.0
        self._moves: List[Move] = []

    def add(self, dx: float, dy: float, speed: float) -> None:
        """Queue a straight move.

        Args:
            dx: Displacement along X in mm.
            dy: Displacement along Y in mm.
            speed: Requested speed in mm/min.
        """
        length = math.hypot(dx, dy)
        if length == 0:
            return
        rate = speed / 60.0
        if self.acceleration <= 0:
            self._seconds += length / rate
            return
        self._moves.append((dx / length, dy / length, length, rate))
        if len(self._moves) >= _CHUNK:
            self._plan(len(self._moves) - LOOK_AHEAD - 1)

    def stop(self) -> None:
        """Bring the head to a halt, as GRBL does for M3, M4, M5, M7 to M9."""
        self._plan(len(self._moves))
        self._entry_square = 0.0

    @property
    def seconds(self) -> float:
        """Duration so far, the head being stopped at the end."""
        self.stop()
        return self._seconds

    def _plan(self, count: int) -> None:
        """Compute and drop the first queued moves.

        Args:
            count: Number of moves whose duration is final.
        """
        moves, accel = self._moves, self.acceleration
        if not moves:
            return
        # Squared speeds: a move of length d changes them by 2 a d at most.
        squares = [self._entry_square, *map(self._corner_square, moves, moves[1:]), 0.0]
        gains = [2.0 * accel * move[2] for move in moves]
        travelled = [0.0, *accumulate(gains)]
        ahead = [*travelled[LOOK_AHEAD:], *repeat(travelled[-1], LOOK_AHEAD)]
        after = 0.0
        for i in range(len(moves) - 1, 0, -1):
            after = min(squares[i], ahead[i] - travelled[i], after + gains[i])
            squares[i] = after
        start_sq = self._entry_square
        start = math.sqrt(start_sq)
        for i in range(count):
            _ux, _uy, length, rate = moves[i]
            end_sq = min(squares[i + 1], start_sq + gains[i])
            end = math.sqrt(end_sq)
            peak_sq = min(rate * rate, (gains[i] + start_sq + end_sq) / 2.0)
            peak = max(math.sqrt(peak_sq), start, end)
            ramps = (2.0 * peak * peak - start_sq - end_sq) / (2.0 * accel)
            self._seconds += (2.0 * peak - start - end) / accel
            if length > ramps:
                self._seconds += (length - ramps) / peak
            start, start_sq = end, end_sq
        self._entry_square = start_sq
        self._moves = moves[count:]

    def _corner_square(self, before: Move, after: Move) -> float:
        """Square of the highest speed allowed between two moves.

        Args:
            before: Move ending at the corner.
            after: Move starting at the corner.

        Returns:
            Square of a speed in mm/s.
        """
        slowest = min(before[3], after[3])
        cos_turn = before[0] * after[0] + before[1] * after[1]
        half = math.sqrt(max(0.0, 0.5 * (1.0 + cos_turn)))
        if half > 0.999999:
            return slowest * slowest
        limit = self.acceleration * JUNCTION_DEVIATION * half / (1.0 - half)
        return min(slowest * slowest, limit)


def format_duration(seconds: float) -> str:
    """Write a duration for the user.

    Args:
        seconds: Duration in seconds.

    Returns:
        Text such as ``"1 h 05 min"``, ``"12 min 30 s"`` or ``"8 s"``.
    """
    total = round(seconds)
    if total >= 3600:
        return f"{total // 3600} h {total % 3600 // 60:02d} min"
    if total >= 60:
        return f"{total // 60} min {total % 60:02d} s"
    return f"{total} s"
