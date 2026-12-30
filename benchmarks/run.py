"""Measures the export of the benchmark drawings.

Each export runs in a new process, once without any timer for the total time and
the memory, then once with the timers of :mod:`benchmarks.probe`.
"""

import argparse
import hashlib
import json
import logging
import os
import platform
import statistics
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import inkex  # noqa: E402
from inkex.command import is_inkscape_available  # noqa: E402

from benchmarks.drawings import SCENARIOS  # noqa: E402
from benchmarks.probe import Probe  # noqa: E402
from export_layers import ExportGCode  # noqa: E402
from gcode.generator import GCodeGenerator  # noqa: E402
from models.job import Job  # noqa: E402
from models.machine import MachineSettings  # noqa: E402
from models.path import PathSegment  # noqa: E402

logger = logging.getLogger("benchmarks")

_ACCELERATION = 500.0
"""Arbitrary value in mm/s², so that overscan and time planning do their work."""

_SHOWN = 8
"""Functions listed for each drawing in the summary."""


@dataclass(slots=True)
class Counts:
    """Size of the work done by an export.

    Attributes:
        segments: Polylines given to the G-code generator, once per job.
        points: Points of these polylines.
        gcode_lines: Lines of the file.
        gcode_bytes: Size of the file.
        gcode_hash: SHA-256 of the file without its date. The same hash means
            that a faster version writes the same G-code.
    """

    segments: int = 0
    points: int = 0
    gcode_lines: int = 0
    gcode_bytes: int = 0
    gcode_hash: str = ""


def _peak_memory() -> float | None:
    """Read the highest memory used by this process, in MB (Linux only)."""
    status = Path("/proc/self/status")
    if not status.exists():
        return None
    line = next(x for x in status.read_text().splitlines() if x.startswith("VmHWM"))
    return int(line.split()[1]) / 1024.0


def _count_jobs(counts: Counts) -> None:
    """Count what each job gives to the generator, before it is written."""
    original = GCodeGenerator.add_job

    def add_job(
        self: GCodeGenerator, segments: list[PathSegment], job: Job, job_index: int
    ) -> None:
        """Count, then write the job."""
        counts.segments += len(segments)
        counts.points += sum(len(segment.points) for segment in segments)
        original(self, segments, job, job_index)

    GCodeGenerator.add_job = add_job  # type: ignore[method-assign]


def export_once(name: str, drawing: Path, timed: bool, preprocess: bool) -> dict[str, object]:
    """Export one drawing in this process.

    Args:
        name: Name of the scenario.
        drawing: SVG file already written.
        timed: Whether to measure the functions; the total is then a bit longer.
        preprocess: Whether Inkscape converts the objects to paths first. The
            drawings only hold paths, so the G-code is the same without it.

    Returns:
        Measures that JSON can hold.
    """
    counts, probe = Counts(), Probe()
    if timed:
        probe.install()
    _count_jobs(counts)
    at_rest = _peak_memory()
    exporter = ExportGCode()
    exporter.options.input_file = str(drawing)
    exporter._settings = MachineSettings(
        **{"acceleration": _ACCELERATION, **SCENARIOS[name].settings}
    )
    if not preprocess:
        exporter.preprocess = lambda: None  # type: ignore[method-assign]
    with tempfile.TemporaryDirectory() as folder:
        exporter.tempdir = folder
        output = Path(folder) / "output.nc"
        start = perf_counter()
        with drawing.open("rb") as stream:
            exporter.document = inkex.load_svg(stream)
        exporter.svg = exporter.document.getroot()
        loaded = perf_counter()
        exporter.write_gcode(output, name)
        end = perf_counter()
        digest = hashlib.sha256()
        with output.open("rb") as lines:
            for line in lines:
                counts.gcode_lines += 1
                counts.gcode_bytes += len(line)
                if not line.startswith(b"; Date:"):
                    digest.update(line)
        counts.gcode_hash = digest.hexdigest()
    return {
        "seconds": end - start,
        "load_seconds": loaded - start,
        "memory_at_rest_mb": at_rest,
        "peak_memory_mb": _peak_memory(),
        "counts": asdict(counts),
        "functions": {
            key: asdict(value) for key, value in probe.timings.items() if value.calls
        },
    }


def _run_child(arguments: list[str]) -> str:
    """Run this script in a new process and return what it writes.

    Raises:
        RuntimeError: If it fails, with its messages.
    """
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), *arguments],
        check=False, capture_output=True, text=True,
        env={**os.environ, "PYTHONHASHSEED": "0"},
    )
    if result.returncode:
        raise RuntimeError(f"{' '.join(arguments)} failed:\n{result.stderr}")
    return result.stdout


def measure(
    name: str, folder: Path, repeats: int | None, preprocess: bool
) -> dict[str, object]:
    """Measure one scenario.

    Args:
        name: Name of the scenario.
        folder: Folder for the drawing.
        repeats: Exports timed, the number of the scenario if omitted.
        preprocess: Whether Inkscape prepares the drawing.

    Returns:
        Median of the timed exports, and the time of each function.

    Raises:
        RuntimeError: If two exports of the same drawing differ.
    """
    drawing = folder / f"{name}.svg"
    # Made elsewhere, so that a large image does not count in the memory.
    _run_child(["--draw", name, str(drawing)])
    child = ["--export", name, str(drawing)] + ["--preprocess"] * preprocess
    runs = [
        json.loads(_run_child(child))
        for _ in range(repeats or SCENARIOS[name].repeats)
    ]
    timed = json.loads(_run_child([*child, "--timers"]))
    if any(run["counts"] != timed["counts"] for run in runs):
        raise RuntimeError(f"{name}: the output changes from one run to another")
    seconds = [run["seconds"] for run in runs]
    memory = [run["peak_memory_mb"] for run in runs if run["peak_memory_mb"]]
    return {
        "summary": SCENARIOS[name].summary,
        "seconds": statistics.median(seconds),
        "all_seconds": seconds,
        "load_seconds": statistics.median(run["load_seconds"] for run in runs),
        "peak_memory_mb": max(memory, default=None),
        "memory_at_rest_mb": runs[0]["memory_at_rest_mb"],
        "drawing_hash": hashlib.sha256(drawing.read_bytes()).hexdigest(),
        "drawing_bytes": drawing.stat().st_size,
        "counts": timed["counts"],
        "seconds_with_timers": timed["seconds"],
        "functions": timed["functions"],
    }


def _environment() -> dict[str, object]:
    """Describe the computer and the versions behind the measures."""
    cpuinfo = Path("/proc/cpuinfo")
    models = (
        [x for x in cpuinfo.read_text().splitlines() if x.startswith("model name")]
        if cpuinfo.exists()
        else []
    )
    commit = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=_ROOT, check=False, capture_output=True, text=True,
    ).stdout.strip()
    return {
        "commit": commit,
        "system": platform.platform(),
        "processor": models[0].partition(": ")[2] if models else platform.processor(),
        "cores": os.cpu_count(),
        "python": platform.python_version(),
        **{name: version(name) for name in ("inkex", "lxml", "numpy", "pillow")},
    }


def summary_table(report: dict[str, dict]) -> str:
    """Write the measures as Markdown.

    Args:
        report: Content of the JSON file.

    Returns:
        One table for the totals, then one for the functions of each drawing.
    """
    lines = [
        "| Drawing | Time (s) | Peak memory (MB) | Segments | Points | G-code lines |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, result in report["results"].items():
        counts, memory = result["counts"], result["peak_memory_mb"]
        lines.append(
            f"| {name} | {result['seconds']:.2f} | "
            f"{'-' if memory is None else f'{memory:.0f}'} | {counts['segments']} | "
            f"{counts['points']} | {counts['gcode_lines']} |"
        )
    for name, result in report["results"].items():
        total = result["seconds_with_timers"]
        ranked = sorted(result["functions"].items(), key=lambda item: -item[1]["own"])
        lines += [
            "",
            f"### {name}: {result['summary']}",
            "",
            "| Function | Calls | Own time (s) | Share | With its calls (s) |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        lines += [
            f"| `{function}` | {timing['calls']} | {timing['own']:.3f} | "
            f"{timing['own'] / total:.0%} | {timing['total']:.3f} |"
            for function, timing in ranked[:_SHOWN]
        ]
    return "\n".join(lines) + "\n"


def _parse_arguments() -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", metavar="scenario", help="all if omitted")
    parser.add_argument("--list", action="store_true", help="list the scenarios")
    parser.add_argument("--repeats", type=int, help="exports timed per drawing")
    parser.add_argument(
        "--preprocess", action="store_true",
        help="include the conversion to paths by Inkscape",
    )
    parser.add_argument("--output", type=Path, help="JSON file; a .md goes next to it")
    parser.add_argument("--draw", nargs=2, help=argparse.SUPPRESS)
    parser.add_argument("--export", nargs=2, help=argparse.SUPPRESS)
    parser.add_argument("--timers", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    unknown = set(arguments.names) - set(SCENARIOS)
    if unknown:
        parser.error(f"unknown scenario: {', '.join(sorted(unknown))}")
    return arguments


def _measure_all(arguments: argparse.Namespace) -> None:
    """Measure the scenarios asked for and save the report after each one.

    The other results of the output file are kept if nothing around changed.
    """
    has_inkscape = is_inkscape_available()
    report: dict[str, dict] = {"environment": _environment(), "results": {}}
    if arguments.output and arguments.output.exists():
        former = json.loads(arguments.output.read_text(encoding="utf-8"))
        if former["environment"] == report["environment"]:
            report = former
    with tempfile.TemporaryDirectory() as folder:
        for name in arguments.names or SCENARIOS:
            if SCENARIOS[name].needs_inkscape and not has_inkscape:
                logger.warning("%s: skipped, Inkscape was not found", name)
                continue
            result = measure(
                name, Path(folder), arguments.repeats, arguments.preprocess
            )
            report["results"][name] = result
            logger.info("%s: %.2f s", name, result["seconds"])
            if arguments.output:
                arguments.output.write_text(
                    json.dumps(report, indent=1) + "\n", encoding="utf-8"
                )
                arguments.output.with_suffix(".md").write_text(
                    summary_table(report), encoding="utf-8"
                )
    if not arguments.output:
        sys.stdout.write(summary_table(report))


def main() -> None:
    """Run the command line."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    arguments = _parse_arguments()
    if arguments.draw:
        name, target = arguments.draw
        Path(target).write_text(SCENARIOS[name].build(), encoding="utf-8")
    elif arguments.export:
        name, drawing = arguments.export
        measures = export_once(
            name, Path(drawing), arguments.timers, arguments.preprocess
        )
        sys.stdout.write(json.dumps(measures))
    elif arguments.list:
        for name, scenario in SCENARIOS.items():
            sys.stdout.write(f"{name}: {scenario.summary}\n")
    else:
        _measure_all(arguments)


if __name__ == "__main__":
    main()
