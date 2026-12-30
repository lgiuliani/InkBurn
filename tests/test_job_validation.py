"""Tests for the check of the jobs saved in a drawing."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest

import export_layers
from models.grid import GRID_SETTINGS
from models.job import JOB_PARAM_SPECS, Job, JobParamSpec, JobType
from models.machine import DebugLevel, MachineSettings
from persistence.svg_io import load_layers, save_layers

_FIELDS = [(kind, spec) for kind, specs in JOB_PARAM_SPECS.items() for spec in specs]
_NUMBERS = [(k, s) for k, s in _FIELDS if s.value_type in (int, float)]
_OTHERS = [(k, s) for k, s in _FIELDS if s.value_type in (bool, str)]


def _name(value: object) -> str | None:
    """Name the parametrized cases after their field."""
    return value.name if isinstance(value, JobParamSpec) else None


def _saved(kind: JobType, spec: JobParamSpec, value: object) -> str:
    """Text of a job whose only setting is *value*."""
    data: dict[str, object] = {"type": kind.value}
    data.update({"params": {spec.name: value}} if spec.storage == "params" else {spec.name: value})
    return json.dumps(data)


def _drawing(*jobs: str) -> str:
    """Drawing with one layer named Plate."""
    layer = inkex.Layer.new("Plate")
    for idx, job in enumerate(jobs):
        layer.set(f"data-job-{idx}", job)
    svg = inkex.SvgDocumentElement()
    svg.append(layer)
    return svg.tostring().decode()


@pytest.mark.parametrize("kind, spec", _NUMBERS, ids=_name)
def test_impossible_number(kind: JobType, spec: JobParamSpec) -> None:
    """The message names the field."""
    wrong = [float("nan"), float("inf"), float("-inf"), 10**400, "5", None, True, [1]]
    for value in (*wrong, spec.min_v - 1, spec.max_v + 1):
        with pytest.raises(ValueError, match=spec.name):
            Job.from_json(_saved(kind, spec, value))


@pytest.mark.parametrize("kind, spec", _NUMBERS, ids=_name)
def test_bounds_are_accepted(kind: JobType, spec: JobParamSpec) -> None:
    """Every value that the windows offer loads."""
    for value in (spec.min_v, spec.max_v):
        job = Job.from_json(_saved(kind, spec, value))
        read = job.params[spec.name] if spec.storage == "params" else getattr(job, spec.name)
        assert read == value and type(read) is spec.value_type


@pytest.mark.parametrize("kind, spec", _OTHERS, ids=_name)
def test_wrong_choice(kind: JobType, spec: JobParamSpec) -> None:
    """A text is not a check box, and an unknown choice is not ignored."""
    for value in ("false", 1, None):
        with pytest.raises(ValueError, match=spec.name):
            Job.from_json(_saved(kind, spec, value))


@pytest.mark.parametrize(
    "raw",
    [
        '{"type":"laser"}', '{"laser_mode":"M5"}', '{"active":"false"}', '{"air_assist":0}',
        '{"id":5}', '{"passes":2.5}', '{"params":null}', '{"params":[]}', "[1]", "null",
        '{"type":"cut"', "", '{"type":"cut","power_min":NaN}', '{"type":"raster","passes":0}',
    ],
)
def test_malformed_job(raw: str) -> None:
    """Every defect ends with the same kind of error."""
    with pytest.raises(ValueError):
        Job.from_json(raw)


def test_unknown_settings_are_kept() -> None:
    """A drawing can come from another version."""
    job = Job.from_json('{"type":"cut","new":1,"params":{"spacing":"?","later":[2]}}')
    assert (job.params["spacing"], job.params["later"]) == ("?", [2])


def test_test_grids_stay_within_the_ranges() -> None:
    """InkBurn reads the squares that it draws, whatever the machine."""
    for specs in JOB_PARAM_SPECS.values():
        for spec in specs:
            if grid := GRID_SETTINGS.get(spec.name):
                assert spec.min_v <= grid.minimum and grid.maximum <= spec.max_v


_WRONG = '{"type":"cut","speed":NaN}'


def test_wrong_job_is_left_out() -> None:
    """The jobs around it stay, and the message tells where it was."""
    svg = _drawing('{"type":"fill"}', _WRONG, "[1]", '{"type":"contour"}')
    (layer,), _elements = load_layers(inkex.load_svg(svg).getroot())
    assert [job.type for job in layer.jobs] == [JobType.FILL, JobType.CONTOUR]
    assert len(layer.rejected) == 2
    for text in ("Plate", "2", "speed", "NaN"):
        assert text in layer.rejected[0]


def test_saving_removes_the_wrong_job() -> None:
    """The next opening has nothing to report."""
    root = inkex.load_svg(_drawing(_WRONG, '{"type":"contour"}')).getroot()
    layers, elements = load_layers(root)
    save_layers(layers, elements)
    (layer,), _elements = load_layers(root)
    assert [job.type for job in layer.jobs] == [JobType.CONTOUR]
    assert layer.rejected == []


@pytest.mark.parametrize("visible", [True, False])
def test_export_skips_the_wrong_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, visible: bool
) -> None:
    """A wrong speed used to be written as F1, with the beam on."""
    root = inkex.load_svg(_drawing(_WRONG, '{"type":"contour","speed":700}')).getroot()
    root.set("viewBox", "0 0 50 50")
    layer = root.findone("svg:g")
    layer.append(inkex.PathElement.new("M 10 10 H 20"))
    if not visible:
        layer.style["display"] = "none"
    messages: list[tuple[str, DebugLevel]] = []
    monkeypatch.setattr(
        export_layers, "debug_output", lambda _s, text, level: messages.append((text, level))
    )
    exporter = export_layers.ExportGCode()
    exporter._settings = MachineSettings()
    exporter.document = root.getroottree()
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    gcode = (tmp_path / "d.nc").read_text(encoding="utf-8")
    assert "F1\n" not in gcode and ("F700" in gcode) is visible
    shown = [text for text, level in messages if level is DebugLevel.CRITICAL]
    assert len([text for text in shown if "speed" in text]) == visible
