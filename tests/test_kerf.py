"""Tests for the kerf compensation."""

import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from inkex.command import ProgramRunError, inkscape, is_inkscape_available

import export_layers
import export_prepare
from export_layers import ExportGCode
from geometry import offset as offset_module
from geometry.extractor import flatten_path
from models.job import Job
from models.machine import DebugLevel, MachineSettings

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="100mm" viewBox="0 0 100 100">
  <g inkscape:groupmode="layer" id="L" inkscape:label="Part"
   data-job-0='{job}'>{content}</g></svg>"""
OUTLINE = '<path id="outline" d="M 10 50 H 50 V 90 H 10 Z"/>'
HOLE = '<path id="hole" d="M 20 60 H 40 V 80 H 20 Z"/>'
COMPOUND = '<path id="ring" d="M 10 50 H 50 V 90 H 10 Z M 20 60 H 40 V 80 H 20 Z"/>'


def _fake_inkscape(svg_file: str, actions_file: str) -> None:
    """Offset rectangles like Inkscape does, and drop those that vanish."""
    document = inkex.load_svg(Path(svg_file).read_bytes())
    root = document.getroot()
    pairs = re.findall(
        r"select-by-id:(f\d+),(s\d+);path-(union|difference)",
        Path(actions_file).read_text(encoding="utf-8"),
    )
    for fill_id, stroke_id, operation in pairs:
        fill, stroke = root.getElementById(fill_id), root.getElementById(stroke_id)
        grow = float(stroke.style["stroke-width"]) / 2
        grow = grow if operation == "union" else -grow
        box = fill.path.bounding_box()
        stroke.delete()
        if box.width + 2 * grow <= 0:
            fill.delete()
            continue
        left, right = box.left - grow, box.right + grow
        top, bottom = box.top - grow, box.bottom + grow
        fill.set("d", f"M {left} {top} H {right} V {bottom} H {left} Z")
    document.write(svg_file)


def _export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: str,
    job: str = '{"type":"cut"}',
    run: object = _fake_inkscape,
    **settings: object,
) -> tuple[dict[str, tuple[float, float]], list[str]]:
    """Export a document with a stand-in for Inkscape.

    Returns:
        X range of each shape in the G-code, and the warnings.
    """
    messages: list[str] = []

    def record(_settings: MachineSettings, message: str, level: DebugLevel) -> None:
        """Keep the messages shown at the default level."""
        if level is not DebugLevel.INFO:
            messages.append(message)

    monkeypatch.setattr(export_layers, "debug_output", record)
    monkeypatch.setattr(export_prepare, "debug_output", record)
    monkeypatch.setattr(offset_module, "inkscape", run)
    exporter = ExportGCode()
    exporter._settings = MachineSettings(**settings)
    exporter.tempdir = str(tmp_path)
    exporter.document = inkex.load_svg(SVG.format(job=job, content=content).encode())
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    gcode = (tmp_path / "d.nc").read_text(encoding="utf-8").split("M5")[0]
    ranges = {}
    for block in gcode.split("; Shape: path#")[1:]:
        xs = [float(x) for x in re.findall(r"X([\d.]+)", block)]
        name = block.split()[0]
        ranges.setdefault(name, []).append((min(xs), max(xs)))
    return ranges, messages


def _refuse(*_args: object, **_kwargs: object) -> None:
    """Fail when Inkscape is called without need."""
    raise AssertionError("Inkscape must not run")


def test_outline_grows_and_separate_hole_shrinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each side moves by half the kerf, away from the part."""
    ranges, _ = _export(tmp_path, monkeypatch, OUTLINE + HOLE, kerf_width=0.2)
    assert ranges == {"hole": [(20.1, 39.9)], "outline": [(9.9, 50.1)]}


def test_compound_path_and_island(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part inside a hole grows again; subpaths are told apart."""
    island = '<path id="island" d="M 25 65 H 35 V 75 H 25 Z"/>'
    ranges, _ = _export(tmp_path, monkeypatch, COMPOUND + island, kerf_width=0.2)
    assert ranges["island"] == [(24.9, 35.1)]
    svg = (tmp_path / "d.nc").read_text(encoding="utf-8")
    assert all(x in svg for x in ("X20.1", "X39.9", "X9.9", "X50.1"))


@pytest.mark.parametrize(
    ("job", "kerf", "expected"),
    [
        ('{"type":"cut","offset":0.3}', 0.0, (9.7, 50.3)),
        ('{"type":"cut","offset":0.3}', 0.2, (9.6, 50.4)),
        ('{"type":"cut","offset":-0.3}', 0.2, (10.2, 49.8)),
        ('{"type":"cut","offset":0.3,"params":{"kerf":false}}', 0.2, (9.7, 50.3)),
    ],
)
def test_job_offset_adds_to_kerf(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    job: str,
    kerf: float,
    expected: tuple[float, float],
) -> None:
    """The job offset is signed and independent from the kerf option."""
    ranges, _ = _export(tmp_path, monkeypatch, OUTLINE, job, kerf_width=kerf)
    assert ranges == {"outline": [expected]}


@pytest.mark.parametrize(
    ("job", "kerf"),
    [
        ('{"type":"cut"}', 0.0),
        ('{"type":"cut"}', 0.01),
        ('{"type":"cut","params":{"kerf":false}}', 0.2),
        ('{"type":"cut","active":false}', 0.2),
        ('{"type":"fill"}', 0.2),
    ],
)
def test_inkscape_is_not_run_without_need(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, job: str, kerf: float
) -> None:
    """No kerf, a negligible one, or another job type changes nothing."""
    _export(tmp_path, monkeypatch, OUTLINE, job, _refuse, kerf_width=kerf)


def test_open_path_stays_on_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An open path has no inside to compensate."""
    line = '<path id="line" d="M 10 10 H 50 V 20"/>'
    ranges, _ = _export(tmp_path, monkeypatch, line, run=_refuse, kerf_width=0.2)
    assert ranges == {"line": [(10, 50)]}


def test_tiny_hole_is_cut_on_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hole narrower than the kerf is kept, with a warning."""
    tiny = '<path id="tiny" d="M 20 60 H 20.1 V 60.1 H 20 Z"/>'
    ranges, messages = _export(tmp_path, monkeypatch, OUTLINE + tiny, kerf_width=0.2)
    assert ranges["tiny"] == [(20, 20.1)]
    assert any("tiny" in m and "too small" in m for m in messages)


def test_inkscape_works_on_an_enlarged_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inkscape 1.4.3 drops finely traced contours at 1 unit per mm."""
    widths: list[float] = []

    def run(svg_file: str, actions_file: str) -> None:
        """Record the size of the filled contour."""
        root = inkex.load_svg(Path(svg_file).read_bytes()).getroot()
        widths.append(root.getElementById("f0").path.bounding_box().width)
        _fake_inkscape(svg_file, actions_file)

    ranges, _ = _export(tmp_path, monkeypatch, OUTLINE, run=run, kerf_width=0.2)
    assert widths == [4000]
    assert ranges == {"outline": [(9.9, 50.1)]}


def test_contours_are_shared_between_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One run for all of them took 25 minutes for 22000 contours."""
    files: list[str] = []

    def run(svg_file: str, actions_file: str) -> None:
        """Finish the first runs last."""
        files.append(svg_file)
        time.sleep(0.1 if svg_file.endswith("-0.svg") else 0)
        _fake_inkscape(svg_file, actions_file)

    monkeypatch.setattr(offset_module, "_RUN_SIZE", 2)
    boxes = "".join(
        f'<path id="b{i}" d="M {10 * i + 1} 1 h 5 v 5 h -5 Z"/>' for i in range(7)
    )
    ranges, _ = _export(tmp_path, monkeypatch, boxes, run=run, kerf_width=0.2)
    assert len(set(files)) == 4
    assert ranges == {
        f"b{i}": [(pytest.approx(10 * i + 0.9), pytest.approx(10 * i + 6.1))]
        for i in range(7)
    }


def test_inkscape_failure_aborts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No G-code is written with uncompensated contours."""

    def crash(*_args: object, **_kwargs: object) -> None:
        """Fail like a crashed Inkscape."""
        raise ProgramRunError("inkscape", 139, b"boom", b"", [])

    with pytest.raises(inkex.AbortExtension):
        _export(tmp_path, monkeypatch, OUTLINE, run=crash, kerf_width=0.2)
    assert not (tmp_path / "d.nc").exists()


def test_saved_cut_job_gets_kerf_option() -> None:
    """Jobs saved before the option existed are compensated."""
    assert Job.from_dict({"type": "cut", "params": {}}).params["kerf"] is True


@pytest.mark.parametrize(("own", "left"), [(0.4, 9.8), (0, 9.9)])
def test_kerf_of_the_material(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, own: float, left: float
) -> None:
    """The kerf of the job wins over the default one of the machine."""
    job = f'{{"type":"cut","params":{{"kerf_width":{own}}}}}'
    ranges, _ = _export(tmp_path, monkeypatch, OUTLINE, job, kerf_width=0.2)
    assert ranges["outline"][0][0] == pytest.approx(left)


@pytest.mark.skipif(not is_inkscape_available(), reason="needs Inkscape")
def test_export_with_the_real_inkscape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outline, hole and island each move the right way, in one piece."""
    content = COMPOUND + (
        '<path id="island" d="M 25 65 H 35 V 75 H 25 Z"/>'
        '<path id="disc" d="M 98 50 A 23 23 0 1 1 52 50 A 23 23 0 1 1 98 50 Z"/>'
        '<path id="tiny" d="M 75.04 50 A 0.04 0.04 0 1 1 74.96 50 '
        'A 0.04 0.04 0 1 1 75.04 50 Z"/>'
    )
    ranges, messages = _export(
        tmp_path, monkeypatch, content, run=inkscape, kerf_width=0.1
    )
    assert ranges["ring"] == [(9.95, 50.05)]
    assert ranges["island"] == [(24.95, 35.05)]
    assert ranges["disc"] == [(51.95, 98.05)]
    assert ranges["tiny"] == [(74.96, 75.04)]
    assert any("tiny" in m and "too small" in m for m in messages)


@pytest.mark.skipif(not is_inkscape_available(), reason="needs Inkscape")
def test_part_in_a_notch_is_not_a_hole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It grows, even when most of its vertices are in the other part."""
    curve = " ".join(f"{38 + y * (4 - y)},{25 + y}" for y in (i / 15 for i in range(61)))
    content = (
        '<path id="u" d="M 10 10 H 50 V 50 H 40 V 20 H 20 V 50 H 10 Z"/>'
        f'<path id="part" d="M 22 22 H 38 L {curve} L 38 45 H 22 Z"/>'
    )
    ranges, _ = _export(tmp_path, monkeypatch, content, run=inkscape, kerf_width=0.2)
    assert ranges["part"][0][0] == pytest.approx(21.9)


def test_invisible_object_is_not_compensated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Around the part, it would have turned the outline into a hole."""
    frame = '<path id="frame" d="M 5 45 H 95 V 95 H 5 Z" fill="none"/>'
    ranges, _ = _export(tmp_path, monkeypatch, frame + OUTLINE, kerf_width=0.2)
    assert ranges == {"outline": [(9.9, 50.1)]}


@pytest.mark.parametrize(
    ("depth", "distance", "uncut"),
    [(5.0, 0.1, True), (0.7, 0.1, True), (0.3, 0.1, False), (5.0, 2.0, False)],
)
def test_vanished_slot(depth: float, distance: float, uncut: bool) -> None:
    """Its length counts, compared with the offset for the largest ones."""
    drawn = f"M 0 0 H 20 V 9.95 H {20 - depth} V 10.05 H 20 V 20 H 0 Z"
    low, high = -distance, 20 + distance
    (source,) = flatten_path(inkex.Path(drawn), "", "path", 0.01)
    cut = flatten_path(
        inkex.Path(f"M {low} {low} H {high} V {high} H {low} Z"), "", "path", 0.01
    )
    assert offset_module.has_uncut_part(source, cut, distance) is uncut


@pytest.mark.skipif(not is_inkscape_available(), reason="needs Inkscape")
def test_export_names_the_objects_cut_in_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A slot narrower than the kerf used to vanish without a word."""
    slot = '<path id="slot" d="M 60 10 H 90 V 19.95 H 70 V 20.05 H 90 V 40 H 60 Z"/>'
    _, messages = _export(
        tmp_path, monkeypatch, COMPOUND + slot, run=inkscape, kerf_width=0.2
    )
    (message,) = [text for text in messages if "is not cut" in text]
    assert "slot" in message and "ring" not in message and "'Part'" in message
