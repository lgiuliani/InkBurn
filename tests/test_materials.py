"""Tests for the material library."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex

from models.job import Job, JobType, LaserMode
from persistence.materials import (
    Material,
    apply_to_jobs,
    load_materials,
    remove_material,
    save_materials,
    store_jobs,
    store_material,
)
from persistence.svg_io import load_layers, save_layers


def _fill() -> Job:
    """Fill job with unusual settings."""
    job = Job.create_default(JobType.FILL)
    job.speed, job.power_max, job.laser_mode = 2500.0, 420.0, LaserMode.M3
    job.params["spacing"] = 0.12
    return job


def test_apply_keeps_the_identity_of_the_job() -> None:
    """Settings are copied; the id and the active state are not."""
    target = Job.create_default(JobType.FILL)
    target.active = False
    result = Material.from_job("Érable 3 mm", _fill()).apply(target)
    assert (result.id, result.active) == (target.id, False)
    assert (result.speed, result.power_max) == (2500, 420)
    assert result.laser_mode is LaserMode.M3
    assert result.params["spacing"] == 0.12


def test_options_missing_from_the_library_are_kept() -> None:
    """Entries saved by an older version leave newer options alone."""
    target = _fill()
    target.params["overscan"] = False
    old = Material("m", JobType.FILL, {"speed": 100.0, "params": {"angle": 10.0}})
    result = old.apply(target)
    assert result.params["overscan"] is False
    assert (result.speed, result.params["angle"]) == (100, 10)
    assert result.power_max == 420


def test_file_round_trip(tmp_path: Path) -> None:
    """Names keep their accents; a missing file is an empty library."""
    path = tmp_path / "materials.json"
    assert load_materials(path) == []
    materials = [Material.from_job(name, _fill()) for name in ("noyer", "Érable")]
    save_materials(materials, path)
    assert sorted(m.name for m in load_materials(path)) == ["noyer", "Érable"]
    assert "Érable" in path.read_text(encoding="utf-8")


def test_store_replaces_and_remove_is_per_type() -> None:
    """The same name can hold a cut and a fill."""
    fill = Material.from_job("Carton", _fill())
    cut = Material.from_job("Carton", Job.create_default(JobType.CUT))
    newer = Material("Carton", JobType.FILL, {"speed": 1.0})
    materials = store_material(store_material([fill], cut), newer)
    assert materials == [cut, newer]
    assert remove_material(materials, "Carton", JobType.CUT) == [newer]


def test_material_applies_to_every_job_of_the_layer() -> None:
    """Each job gets the settings of its type; other types are unchanged."""
    cut = Job.create_default(JobType.CUT)
    cut.speed = 300.0
    materials = store_jobs([], "Hêtre", [cut, _fill()])
    jobs = [Job.create_default(t) for t in (JobType.FILL, JobType.CUT, JobType.RASTER)]
    result = apply_to_jobs(materials, "Hêtre", jobs)
    assert [job.id for job in result] == [job.id for job in jobs]
    assert [job.speed for job in result] == [2500, 300, 800]
    assert apply_to_jobs(materials, "inconnu", jobs) == jobs


def test_saving_a_layer_keeps_the_other_types() -> None:
    """The first job of a type is saved; a missing type is not erased."""
    first, second = Job.create_default(JobType.CUT), Job.create_default(JobType.CUT)
    first.speed, second.speed = 100.0, 200.0
    materials = store_jobs([Material.from_job("m", _fill())], "m", [first, second])
    assert {m.job_type: m.settings["speed"] for m in materials} == {
        JobType.FILL: 2500, JobType.CUT: 100,
    }
    assert remove_material(materials, "m") == []


def test_layer_remembers_its_material() -> None:
    """The name survives saving and reopening, and can be cleared."""
    root = inkex.load_svg(
        b'<svg xmlns="http://www.w3.org/2000/svg" '
        b'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape">'
        b'<g id="L" inkscape:groupmode="layer"/></svg>'
    ).getroot()
    layers, elements = load_layers(root)
    assert layers[0].material == ""
    layers[0].material = "Érable 3 mm"
    save_layers(layers, elements)
    layers, elements = load_layers(root)
    assert layers[0].material == "Érable 3 mm"
    layers[0].material = ""
    save_layers(layers, elements)
    assert elements["L"].get("data-material") is None
