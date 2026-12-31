"""G-code generator for InkBurn extension.

Produces compact GRBL 1.1 G-code. A modal state machine suppresses every
word the controller already knows (motion mode, unchanged coordinates,
feed rate, power, laser and air-assist state), polylines are simplified
before emission and, with GRBL laser mode (``$32=1``), the laser is
switched on once per job instead of once per shape.
"""

import io
import math
import re
import unicodedata
from datetime import datetime, timezone
from typing import List, Optional, Sequence, TextIO

from inkex.transforms import Vector2d

from constants import (
    ARC_CENTER_PRECISION,
    COORD_PRECISION,
    GCODE_SEPARATOR,
    SIMPLIFY_TOLERANCE,
)
from gcode.arcs import Arc, Point, find_arcs
from gcode.estimator import TimeEstimator
from geometry.simplify import simplify_polyline
from models.job import Job, JobType
from models.machine import AirCommand, MachineSettings
from models.path import Bounds, GCodeState, Lines, PathSegment, distance


_LETTERS = str.maketrans(
    {"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss", "ø": "o", "Ø": "O",
     "’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "×": "x"}
)
"""Characters that do not split into an ASCII letter and an accent."""


def to_ascii(text: str) -> str:
    """Write a text on one line, with ASCII characters only.

    GRBL runs some bytes above 127 as soon as it receives them, even inside
    a comment: they pause the job, or change the speed and the power.

    Args:
        text: Any text, such as the name of a layer.

    Returns:
        Text without accents; other characters become ``_``.
    """
    plain = unicodedata.normalize("NFKD", text.translate(_LETTERS))
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    printable = "".join(c if c.isprintable() else " " for c in plain)
    return "".join(c if c.isascii() else "_" for c in printable)


_REALTIME = re.compile(r" ?[!~?]")
"""Pause, resume and status report. GRBL runs these characters as soon as it
receives them, even inside a comment."""

_COMMENT = re.compile(r";.*|\([^)]*\)?")


def format_number(value: float, precision: int = COORD_PRECISION) -> str:
    """Format a number with the fewest characters at a given precision.

    Trailing zeros and a trailing decimal point are removed and negative
    zero is normalised (``-0.001`` → ``0``).

    Args:
        value: Number to format.
        precision: Number of decimals to keep.

    Returns:
        Compact textual representation.

    Raises:
        ValueError: If the value is not finite: GRBL cannot read ``Xnan``.
    """
    if not math.isfinite(value):
        raise ValueError(f"Not a G-code number: {value}")
    text = f"{value:.{precision}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


_PLAIN_LIMIT = 1e9
"""Coordinates below this size, once rounded, are written as Python shows them."""


def _format_coordinate(value: float) -> str:
    """Write a coordinate already rounded, faster than :func:`format_number`.

    Args:
        value: Coordinate rounded to the output precision.

    Returns:
        The same text as :func:`format_number`.

    Raises:
        ValueError: If the value is not finite.
    """
    if not -_PLAIN_LIMIT < value < _PLAIN_LIMIT:
        return format_number(value)
    text = repr(value)
    return text[:-2] if text.endswith(".0") else text


_JOB_MODES = ("G17", "G21", "G90", "G94", "G54")
"""XY plane for the arcs, mm, absolute, mm/min, first work coordinate system.

``M2`` leaves GRBL in these modes too, except for the units.
"""


class GCodeGenerator:
    """Generates optimized GRBL 1.1 G-code with modal state tracking.

    Attributes:
        settings: Machine-level configuration for clamping and laser mode.
        origin: Point of the page placed at the machine zero. Input geometry
            stays relative to the page corner.
        bounds: Extent of every move emitted so far, in machine coordinates.
        burn_bounds: Same, for the burning moves only.
        cleaned_comments: Comments that lost a character run by GRBL, as they
            were before, each one once.
    """

    def __init__(
        self,
        settings: Optional[MachineSettings] = None,
        out: Optional[TextIO] = None,
        origin: Optional[Vector2d] = None,
    ) -> None:
        """Initialize G-code generator.

        Args:
            settings: Machine settings. Uses defaults if not provided.
            out: Text stream receiving G-code lines. Defaults to an
                in-memory buffer readable with :meth:`get_gcode`.
            origin: Machine zero in page millimetres. Page corner if omitted.
        """
        self.settings = settings or MachineSettings()
        self._out: TextIO = out if out is not None else io.StringIO()
        self._state = GCodeState()
        self.origin = origin or Vector2d(0.0, 0.0)
        self.bounds = Bounds()
        self.burn_bounds = Bounds()
        self.cleaned_comments: List[str] = []
        self._timer = TimeEstimator(self.settings.acceleration)
        self._last_element_id: Optional[str] = None

    def reset(self) -> None:
        """Reset the modal state (does not rewind the output stream)."""
        self._state.reset()
        self._last_element_id = None

    @property
    def position(self) -> Vector2d:
        """Head position on the page; the head starts at the machine zero."""
        return self.origin + Vector2d(self._state.x or 0.0, self._state.y or 0.0)

    @property
    def duration(self) -> float:
        """Estimated duration of the moves emitted so far, in seconds."""
        return self._timer.seconds

    # ------------------------------------------------------------------
    # Output primitives
    # ------------------------------------------------------------------

    def _emit(self, *words: str) -> None:
        """Write one G-code block made of the given words.

        Args:
            *words: G-code words (e.g. ``"G1"``, ``"X10"``).
        """
        self._out.write(GCODE_SEPARATOR.join(words) + "\n")

    def add_comment(self, text: str) -> None:
        """Append a G-code comment line.

        Args:
            text: Comment text (without leading semicolon). Accents, line
                breaks and the characters that GRBL runs are removed.
        """
        self._out.write(f"; {self._clean_comment(to_ascii(text))}\n")

    def _clean_comment(self, text: str) -> str:
        """Remove the characters that GRBL runs, and remember the comment.

        Args:
            text: Comment in ASCII.

        Returns:
            Comment that GRBL ignores entirely.
        """
        cleaned = _REALTIME.sub("", text)
        if cleaned != text and text not in self.cleaned_comments:
            self.cleaned_comments.append(text)
        return cleaned

    # ------------------------------------------------------------------
    # Header / Footer
    # ------------------------------------------------------------------

    def add_header(self, document_name: str = "") -> None:
        """Add the program header (metadata comments, mm, absolute).

        The user's own lines may change any mode, so all those the jobs rely
        on are set again after them. An offset set with G92 is kept, because
        LaserGRBL uses it for the zero.

        Args:
            document_name: Name of the source SVG document.
        """
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.add_comment("Generated by Inkscape InkBurn extension")
        self.add_comment(f"Document: {document_name}")
        self.add_comment(f"Date: {now}")
        self._emit("G21")
        self._emit("G90")
        if self._add_custom_gcode("Start", self.settings.start_gcode):
            for mode in _JOB_MODES:
                self._emit(mode)
            self._emit("M5")

    def _add_custom_gcode(self, name: str, text: str) -> bool:
        """Write the user's G-code and forget the modal state.

        Args:
            name: Name of the block, for the comment.
            text: Lines of G-code, written as they are, without accents. Only
                their comments are cleaned: the rest is the choice of the user.

        Returns:
            True when there was something to write.
        """
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return False
        self.add_comment(f"{name} G-code")
        for line in lines:
            code = _COMMENT.sub(
                lambda match: self._clean_comment(match[0]), to_ascii(line)
            )
            self._out.write(code + "\n")
        self._timer.stop()
        self.reset()
        return True

    def add_footer(self) -> None:
        """Turn laser and air off, return to origin and end the program.

        ``M5`` is always written, as a safety net, even if no job ran, and
        again after the user's own lines.
        """
        self._emit("M5")
        self._state.laser = None
        self._state.power = None
        self.set_air_assist(False)
        self.move_to(self.origin, is_cutting=False)
        if self._add_custom_gcode("End", self.settings.end_gcode):
            self._emit("M5")
            self.set_air_assist(False)
        self._emit("M2")

    # ------------------------------------------------------------------
    # Machine state
    # ------------------------------------------------------------------

    def move_to(
        self,
        point: Vector2d,
        is_cutting: bool = False,
        speed: Optional[int] = None,
        power: Optional[int] = None,
    ) -> None:
        """Emit a move, omitting every word that is already modal.

        Nothing is written when the rounded target equals the current
        position.

        Args:
            point: Target position in mm from the page corner.
            is_cutting: ``True`` for a burning move (G1), ``False`` for travel (G0).
            speed: Feed rate in mm/min (G1 only).
            power: Laser S value (G1 only).
        """
        target = self._machine_point(point)
        coords = self._axis_words(target)
        if not coords:
            return
        words = self._motion_words("G1" if is_cutting else "G0")
        words.extend(coords)
        if is_cutting:
            words.extend(self._burn_words(speed, power))
        self._emit(*words)
        self._track(target, is_cutting)

    def arc_to(self, points: Sequence[Point], arc: Arc, speed: int, power: int) -> None:
        """Emit a burning arc that replaces straight moves.

        Args:
            points: Rounded machine positions followed by the arc, the first
                one being the current position.
            arc: Arc to write.
            speed: Feed rate in mm/min.
            power: Laser S value.
        """
        words = self._motion_words("G2" if arc.clockwise else "G3")
        words.extend(self._axis_words(points[-1]))
        for word, center, start in zip("IJ", arc.center, points[0]):
            offset = format_number(center - start, ARC_CENTER_PRECISION)
            if offset != "0":
                words.append(f"{word}{offset}")
        words.extend(self._burn_words(speed, power))
        self._emit(*words)
        for point in points[1:]:
            self._track(point, is_cutting=True)

    def _machine_point(self, point: Vector2d) -> Point:
        """Convert a page position to rounded machine coordinates."""
        return (
            round(point.x - self.origin.x, COORD_PRECISION) + 0.0,
            round(point.y - self.origin.y, COORD_PRECISION) + 0.0,
        )

    def _motion_words(self, command: str) -> List[str]:
        """Select a motion mode, returning the word to write if it changes."""
        if command == self._state.command:
            return []
        self._state.command = command
        return [command]

    def _axis_words(self, target: Point) -> List[str]:
        """List the coordinates that differ from the current position."""
        words: List[str] = []
        if target[0] != self._state.x:
            words.append("X" + _format_coordinate(target[0]))
        if target[1] != self._state.y:
            words.append("Y" + _format_coordinate(target[1]))
        return words

    def _burn_words(self, speed: Optional[int], power: Optional[int]) -> List[str]:
        """Update the feed rate and the power, returning the words that change."""
        words: List[str] = []
        if speed is not None and speed != self._state.speed:
            words.append(f"F{speed}")
            self._state.speed = speed
        if power is not None and power != self._state.power:
            words.append(f"S{power}")
            self._state.power = power
        return words

    def _track(self, target: Point, is_cutting: bool) -> None:
        """Record a straight move in the position, the extents and the duration.

        Args:
            target: Rounded machine position.
            is_cutting: ``True`` for a burning move.
        """
        x, y = target
        state = self._state
        last_x, last_y = state.x or 0.0, state.y or 0.0
        state.x, state.y = x, y
        self.bounds.add(x, y)
        if is_cutting and state.power:
            self.burn_bounds.add(last_x, last_y)
            self.burn_bounds.add(x, y)
        rate = state.speed if is_cutting else self.settings.travel_speed
        self._timer.add(x - last_x, y - last_y, rate or self.settings.max_speed)

    def enable_laser(self, mode: str) -> None:
        """Switch the laser on in the given mode, if not already.

        The laser is armed with ``S0``; the burning power is carried by the
        following G1 blocks so the beam never fires while stationary.

        Args:
            mode: GRBL laser command (``"M3"`` or ``"M4"``).
        """
        if self._state.laser == mode:
            return
        self._emit(mode, "S0")
        self._timer.stop()
        self._state.laser = mode
        self._state.power = 0

    def disable_laser(self) -> None:
        """Emit M5 (laser off) if the laser is on."""
        if self._state.laser is None:
            return
        self._emit("M5")
        self._timer.stop()
        self._state.laser = None
        self._state.power = None

    def set_air_assist(self, enabled: bool) -> None:
        """Switch air assist on or off (M9) only when its state changes.

        The first request is always written, since the controller state
        is unknown at program start. Nothing is written when the machine
        has no air command.

        Args:
            enabled: Desired air-assist state.
        """
        command = self.settings.air_command
        if command is AirCommand.NONE or self._state.air is enabled:
            return
        self._emit(command.value if enabled else "M9")
        self._timer.stop()
        self._state.air = enabled

    # ------------------------------------------------------------------
    # Segment / Job
    # ------------------------------------------------------------------

    def add_shape_comment(self, segment: PathSegment) -> None:
        """Add a shape identifier comment when the element changes.

        Args:
            segment: Current path segment.
        """
        if segment.element_id != self._last_element_id:
            comment = f"Shape: {segment.element_type}#{segment.element_id}"
            self.add_comment(comment[:80])
            self._last_element_id = segment.element_id

    def _segment_powers(self, segment: PathSegment, job: Job) -> List[int]:
        """Resolve the clamped S value of each move of a segment.

        Args:
            segment: Path segment.
            job: Job providing the default power.

        Returns:
            One S value per point (index 0 is the start point).
        """
        if segment.powers and len(segment.powers) == len(segment.points):
            # A line has few different powers, and up to thousands of points.
            clamped = {p: self.settings.clamp_power(p) for p in set(segment.powers)}
            return [clamped[p] for p in segment.powers]
        power = job.power_max if segment.power is None else segment.power
        return [self.settings.clamp_power(power)] * len(segment.points)

    def add_segment(self, segment: PathSegment, job: Job) -> None:
        """Add a complete path segment as G-code moves.

        Args:
            segment: Path segment to emit.
            job: Job providing speed/power parameters.
        """
        if len(segment.points) < 2:
            return

        points, powers = simplify_polyline(
            segment.points, self._segment_powers(segment, job), SIMPLIFY_TOLERANCE
        )
        speed = self.settings.clamp_speed(job.speed)

        self.add_shape_comment(segment)
        if not self.settings.laser_mode:
            self.disable_laser()
        self.move_to(points[0], is_cutting=False)
        self.enable_laser(job.laser_mode.value)
        if self.settings.arcs and job.type in (JobType.CUT, JobType.CONTOUR):
            self._add_curves(points, powers, speed)
            return
        last = len(points) - 1
        for idx in range(1, last + 1):
            rapid = (
                powers[idx] == 0
                and 1 < idx < last
                and self._crosses_blank(points[idx - 1], points[idx])
            )
            self.move_to(
                points[idx], is_cutting=not rapid, speed=speed, power=int(powers[idx])
            )

    def _add_curves(
        self, points: List[Vector2d], powers: List[float], speed: int
    ) -> None:
        """Emit the moves of a contour, with arcs where they fit.

        Args:
            points: Contour, starting at the current position.
            powers: S value of the move ending at each point.
            speed: Feed rate in mm/min.
        """
        rounded = [self._machine_point(point) for point in points]
        idx = 0
        for arc in find_arcs(rounded, powers):
            if arc is None:
                idx += 1
                self.move_to(points[idx], True, speed, int(powers[idx]))
            else:
                self.arc_to(
                    rounded[idx : arc.end + 1], arc, speed, int(powers[arc.end])
                )
                idx = arc.end

    def _crosses_blank(self, start: Vector2d, end: Vector2d) -> bool:
        """Check whether a move without power inside a line is worth a G0.

        GRBL turns the beam off during G0 only in laser mode (``$32=1``),
        and does not stop between aligned G1 and G0 moves.

        Args:
            start: Start of the move.
            end: End of the move.

        Returns:
            True when the move is longer than the threshold.
        """
        threshold = self.settings.rapid_gap
        return (
            self.settings.laser_mode
            and 0 < threshold < distance(start, end)
        )

    def add_job(
        self,
        segments: Lines,
        job: Job,
        job_index: int,
    ) -> None:
        """Add all segments for a single job, with multiple passes.

        Args:
            segments: Path segments to process.
            job: Job configuration.
            job_index: Zero-based job index for comments.
        """
        if not job.active or not segments:
            return

        passes = max(1, job.passes)
        self.add_comment(f"Job: {job.type.value} {job_index} (id={job.id})")
        self.set_air_assist(job.air_assist)

        for pass_num in range(passes):
            if passes > 1:
                self.add_comment(f"Pass {pass_num + 1}/{passes}")
            self._last_element_id = None
            for segment in segments:
                self.add_segment(segment, job)

    # ------------------------------------------------------------------
    # Output
    # ------------------------------------------------------------------

    def get_gcode(self) -> str:
        """Return the G-code written so far to the default in-memory buffer.

        Returns:
            G-code text with newline-separated blocks.

        Raises:
            TypeError: If the generator writes to an external stream.
        """
        if not isinstance(self._out, io.StringIO):
            raise TypeError("get_gcode() is only available with the in-memory buffer")
        return self._out.getvalue()
