"""Tests for the material library."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex

from models.job import Job, JobType, LaserMode
from models.library import (
    EntryKey,
    Library,
    MachineId,
    machine_values,
    material_values,
    with_machine_values,
)
from models.machine import AirCommand, MachineSettings
from persistence.materials import load_library, save_library
from persistence.preferences import load_machine_settings, save_machine_settings
from persistence.svg_io import load_layers, save_layers

S10 = MachineId("Sculpfun", "S10")
S30 = MachineId("Sculpfun", "S30")


def _fill() -> Job:
    """Fill job with unusual settings."""
    job = Job.create_default(JobType.FILL)
    job.speed, job.power_max, job.laser_mode = 2500.0, 420.0, LaserMode.M3
    job.params["spacing"] = 0.12
    return job


def test_apply_changes_only_what_depends_on_the_material() -> None:
    """Identity and drawing options stay, the rest follows the material."""
    library = Library()
    source = Job.create_default(JobType.CUT)
    source.speed, source.offset = 300.0, 2.0
    source.params.update({"kerf_width": 0.18, "tabs": 9, "merge_lines": True})
    library.store_jobs(S10, "Érable", [source, _fill()])
    cut, fill = Job.create_default(JobType.CUT), Job.create_default(JobType.FILL)
    cut.active, cut.offset = False, 0.1
    cut.params["tabs"] = 3
    fill.params["angle"] = 10.0
    new_cut, new_fill, raster = library.apply(
        S10, "Érable", [cut, fill, Job.create_default(JobType.RASTER)]
    )
    assert (new_cut.id, new_cut.active, new_cut.offset) == (cut.id, False, 0.1)
    assert (new_cut.speed, new_cut.params["kerf_width"]) == (300, 0.18)
    assert (new_cut.params["tabs"], new_cut.params["merge_lines"]) == (3, False)
    assert (new_fill.power_max, new_fill.laser_mode) == (420, LaserMode.M3)
    assert (new_fill.params["spacing"], new_fill.params["angle"]) == (0.12, 10)
    assert raster.speed == 800


def test_materials_belong_to_one_machine() -> None:
    """The same name can have other settings on another machine."""
    library = Library()
    library.store_jobs(S10, "Hêtre", [_fill()])
    assert library.materials(S10) == ["Hêtre"]
    assert library.materials(S30) == []
    job = Job.create_default(JobType.FILL)
    assert library.apply(S30, "Hêtre", [job]) == [job]
    library.store_jobs(S30, "Hêtre", [job])
    library.remove_material(S10, "Hêtre")
    assert library.materials(S30) == ["Hêtre"]


def test_saving_a_layer_keeps_the_other_types() -> None:
    """The first job of a type is saved; a missing type is not erased."""
    first, second = Job.create_default(JobType.CUT), Job.create_default(JobType.CUT)
    first.speed, second.speed = 100.0, 200.0
    library = Library()
    library.store_jobs(S10, "m", [_fill()])
    library.store_jobs(S10, "m", [first, second])
    speeds = {key.job_type: v["speed"] for key, v in library.entries.items()}
    assert speeds == {JobType.FILL: 2500, JobType.CUT: 100}


def test_file_round_trip(tmp_path: Path) -> None:
    """Machines without materials are kept; a missing file is empty."""
    path = tmp_path / "materials.json"
    assert load_library(path) == Library()
    library = Library()
    library.store_jobs(S10, "Érable 3 mm", [Job.create_default(t) for t in JobType])
    library.machines[S10] = machine_values(MachineSettings(scan_offsets=((3000, 0.1),)))
    library.machines[S30] = {"max_power": 1000}
    save_library(library, path)
    assert load_library(path) == library
    assert "Érable" in path.read_text(encoding="utf-8")


def test_first_version_joins_the_chosen_machine(tmp_path: Path) -> None:
    """Older files have no machine: the first one configured receives them."""
    job = _fill().to_dict()
    settings = {k: v for k, v in job.items() if k not in ("id", "active", "type")}
    path = tmp_path / "materials.json"
    path.write_text(
        json.dumps({"materials": [{"name": "t", "type": "fill", "settings": settings}]}),
        encoding="utf-8",
    )
    library = load_library(path)
    assert library.entries == {
        EntryKey(MachineId(), "t", JobType.FILL): material_values(_fill())
    }
    library.set_machine(S10, {"max_power": 1000})
    assert library.materials(S10) == ["t"]
    assert list(library.machines) == [S10]


def test_machine_characteristics() -> None:
    """They replace those of the settings, not the working preferences."""
    values = machine_values(
        MachineSettings(
            max_power=255, air_command=AirCommand.M8, scan_offsets=((3000.0, 0.1),)
        )
    )
    json.dumps(values)
    result = with_machine_values(MachineSettings(cut_last=True), values)
    assert (result.max_power, result.air_command) == (255, AirCommand.M8)
    assert result.scan_offsets == ((3000.0, 0.1),)
    assert result.cut_last is True


def test_machine_brings_its_gcode_arcs_and_module() -> None:
    """Nothing of the previous machine stays when another one is loaded."""
    values = machine_values(
        MachineSettings(module_power=10.0, arcs=True, start_gcode="G4 P1\nG0 X5")
    )
    loaded = with_machine_values(MachineSettings(), values)
    assert (loaded.module_power, loaded.arcs) == (10, True)
    assert loaded.start_gcode == "G4 P1\nG0 X5"
    other = with_machine_values(loaded, machine_values(MachineSettings()))
    assert (other.arcs, other.start_gcode) == (False, "")


def test_machine_names_ignore_case() -> None:
    """Typing the name differently does not create a second machine."""
    library = Library(machines={S10: {}})
    assert library.find_machine(" sculpfun", "s10 ") == S10
    assert library.find_machine("Sculpfun", "S30") == S30


def test_machine_is_saved_in_the_settings(tmp_path: Path) -> None:
    """Older settings have no machine."""
    path = str(tmp_path / "inkburn.ini")
    assert load_machine_settings(path).model == ""
    save_machine_settings(
        MachineSettings(manufacturer="Sculpfun", model="S10", module_power=10.0), path
    )
    loaded = load_machine_settings(path)
    assert loaded.module_power == 10
    assert (loaded.manufacturer, loaded.model) == S10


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
