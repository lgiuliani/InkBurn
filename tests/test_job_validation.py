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
from models.machine import MachineSettings
from persistence.svg_io import load_layers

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


def test_message_names_the_layer_and_the_job() -> None:
    """The user knows where to look."""
    root = inkex.load_svg(_drawing('{"type":"cut"}', '{"type":"cut","speed":NaN}')).getroot()
    with pytest.raises(inkex.AbortExtension) as error:
        load_layers(root)
    for text in ("Plate", "2", "speed", "NaN", "data-job-1"):
        assert text in str(error.value)


def test_export_stops_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A wrong speed used to be written as F1, with the beam on."""
    drawing = tmp_path / "d.svg"
    drawing.write_text(_drawing('{"type":"cut","speed":NaN}'), encoding="utf-8")
    monkeypatch.setattr(export_layers, "load_machine_settings", MachineSettings)
    monkeypatch.setattr(export_layers.ExportGCode, "preprocess", lambda self: None)
    monkeypatch.setattr(
        export_layers.ExportGCode, "document_path", lambda self: str(drawing)
    )
    with pytest.raises(SystemExit):
        export_layers.ExportGCode().run([str(drawing)])
    shown = capsys.readouterr().err
    assert "Plate" in shown and "Traceback" not in shown
    assert not list(tmp_path.glob("*.nc"))
