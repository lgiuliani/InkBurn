"""Tests for the material library."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from models.job import Job, JobType, LaserMode
from persistence.materials import (
    Material,
    load_materials,
    remove_material,
    save_materials,
    store_material,
)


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
