"""Tests for the operations behind the material library window."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path

import pytest

from models.job import Job, JobType
from models.library import (
    MACHINE_SPECS,
    MATERIAL_SPECS,
    EntryKey,
    Library,
    MachineId,
    format_value,
    parse_value,
)
from persistence.materials import load_library, save_library

A = MachineId("Maker", "A")
B = MachineId("Maker", "B")
FIELDS = {spec.name: spec for spec in (*MACHINE_SPECS, *MATERIAL_SPECS[JobType.RASTER])}


def _library() -> Library:
    """Two machines with different power scales; one material on the first."""
    library = Library(machines={A: {"max_power": 1000}, B: {"max_power": 255}})
    library.put(EntryKey(A, "Bois", JobType.CUT), {"speed": 300.0, "power_max": 800.0})
    library.put(EntryKey(A, "Bois", JobType.FILL), {"power_max": 500.0})
    return library


def test_copy_keeps_the_percentage_and_never_replaces() -> None:
    """Settings already tested on the target are kept."""
    library = _library()
    library.put(EntryKey(B, "Bois", JobType.FILL), {"power_max": 1.0})
    assert library.copy_material(A, "Bois", B) == 1
    assert library.entries[EntryKey(B, "Bois", JobType.CUT)] == {
        "speed": 300, "power_max": 204,
    }
    assert library.entries[EntryKey(B, "Bois", JobType.FILL)] == {"power_max": 1}
    assert library.entries[EntryKey(A, "Bois", JobType.CUT)]["power_max"] == 800


def test_copy_without_known_maximum_keeps_the_value() -> None:
    """No scale can be computed."""
    library = _library()
    library.machines[B] = {}
    library.copy_material(A, "Bois", B)
    assert library.entries[EntryKey(B, "Bois", JobType.CUT)]["power_max"] == 800


def test_rename_machine() -> None:
    """Materials follow; a name in use, whatever its case, is refused."""
    library = _library()
    new = MachineId("Maker", "A2")
    assert library.rename_machine(A, new)
    assert library.materials(new) == ["Bois"]
    assert not library.rename_machine(new, MachineId("maker", "b"))
    assert not library.rename_machine(new, MachineId())
    assert library.rename_machine(new, MachineId("MAKER", "A2"))


def test_rename_material() -> None:
    """All the actions follow; two materials are never merged."""
    library = _library()
    library.put(EntryKey(A, "Liège", JobType.CUT), {})
    assert library.rename_material(A, "Bois", "Hêtre")
    assert library.materials(A) == ["Hêtre", "Liège"]
    assert len(library.entries) == 3
    assert not library.rename_material(A, "Hêtre", "Liège")


def test_remove_machine() -> None:
    """Its materials go with it."""
    library = _library()
    library.remove_machine(A)
    assert (list(library.machines), library.entries) == ([B], {})


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        ("speed", "1200,5", 1200.5),
        ("max_power", "1000", 1000),
        ("air_assist", "no", False),
        ("air_command", "M8", "M8"),
        ("scan_offsets", "6000:0,1;3000:0.05", "3000:0.05; 6000:0.1"),
        ("dither", "Black and white, no dots", "threshold"),
        ("gamma", " ", None),
        ("start_gcode", "G4 P1 | ; pause", "G4 P1\n; pause"),
    ],
)
def test_parse(name: str, text: str, value: object) -> None:
    """Typed texts are read back the same."""
    assert parse_value(FIELDS[name], text) == value
    assert parse_value(FIELDS[name], format_value(FIELDS[name], value)) == value


@pytest.mark.parametrize(
    ("name", "text"),
    [("max_power", "0"), ("max_power", "10.5"), ("speed", "fast"), ("speed", "nan"),
     ("scan_offsets", "3000")],
)
def test_refused_values(name: str, text: str) -> None:
    """Impossible values are not stored."""
    with pytest.raises(ValueError):
        parse_value(FIELDS[name], text)


def test_comment_follows_its_material(tmp_path: Path) -> None:
    """It is saved, renamed, copied and removed with the material."""
    library = _library()
    source, other = list(library.machines)[:2]
    name = library.materials(source)[0]
    library.set_comment(source, name, "  Fumée épaisse ")
    library.set_comment(source, "unknown", "lost")
    path = tmp_path / "materials.json"
    save_library(library, path)
    library = load_library(path)
    assert library.comments == {(source, name): "Fumée épaisse"}

    library.copy_material(source, name, other)
    assert library.comment(other, name) == "Fumée épaisse"
    library.set_comment(other, name, "Mine")
    library.copy_material(source, name, other)
    assert library.comment(other, name) == "Mine"

    renamed = MachineId("New", "Name")
    assert library.rename_material(source, name, "Renamed")
    assert library.rename_machine(source, renamed)
    assert library.comment(renamed, "Renamed") == "Fumée épaisse"
    for key in [k for k in library.entries if k.machine == renamed]:
        if key.material == "Renamed":
            assert library.comment(renamed, "Renamed")
            library.remove_entry(key)
    library.remove_machine(other)
    assert not library.comments


def test_comment_joins_the_chosen_machine() -> None:
    """Materials without a machine keep their comment when they get one."""
    library = Library()
    nobody, machine = MachineId(), MachineId("Maker", "A")
    library.store_jobs(nobody, "m", [Job.create_default(JobType.CUT)])
    library.set_comment(nobody, "m", "note")
    library.set_machine(machine, {})
    assert library.comments == {(machine, "m"): "note"}
