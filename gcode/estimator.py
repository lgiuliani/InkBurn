"""Job duration estimate based on the GRBL 1.1 motion planner."""

import math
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
        self._entry = 0.0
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
        self._entry = 0.0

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
        entries = [self._entry, *map(self._corner_speed, moves, moves[1:]), 0.0]
        travelled = [0.0]
        for move in moves:
            travelled.append(travelled[-1] + move[2])
        for i in range(len(moves) - 1, 0, -1):
            reach = travelled[min(i + LOOK_AHEAD, len(moves))] - travelled[i]
            entries[i] = min(
                entries[i],
                math.sqrt(2.0 * accel * reach),
                math.sqrt(entries[i + 1] ** 2 + 2.0 * accel * moves[i][2]),
            )
        for i in range(count):
            _ux, _uy, length, rate = moves[i]
            start = entries[i]
            end = min(entries[i + 1], math.sqrt(start**2 + 2.0 * accel * length))
            entries[i + 1] = end
            peak_sq = min(rate**2, accel * length + (start**2 + end**2) / 2.0)
            peak = max(math.sqrt(peak_sq), start, end)
            ramps = (2.0 * peak**2 - start**2 - end**2) / (2.0 * accel)
            self._seconds += (2.0 * peak - start - end) / accel
            self._seconds += max(0.0, length - ramps) / peak
        self._entry = entries[count]
        self._moves = moves[count:]

    def _corner_speed(self, before: Move, after: Move) -> float:
        """Highest speed allowed between two moves.

        Args:
            before: Move ending at the corner.
            after: Move starting at the corner.

        Returns:
            Speed in mm/s.
        """
        slowest = min(before[3], after[3])
        cos_turn = before[0] * after[0] + before[1] * after[1]
        half = math.sqrt(max(0.0, 0.5 * (1.0 + cos_turn)))
        if half > 0.999999:
            return slowest
        limit = self.acceleration * JUNCTION_DEVIATION * half / (1.0 - half)
        return min(slowest, math.sqrt(limit))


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
