"""Tests for the folder of compiled files."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import subprocess
from pathlib import Path

import pytest

import compiled_cache

_ROOT = Path(__file__).parent.parent
_COMMANDS = (
    "config_global", "config_layers", "config_library", "export_layers", "output_gcode",
    "power_grid", "kerf_pattern", "scan_offset_pattern",
)


def test_folder_follows_the_system() -> None:
    """Windows, then Linux conventions, then the home folder."""
    end = os.path.join("InkBurn", "cache")
    choose = compiled_cache.cache_folder
    both = {"LOCALAPPDATA": "local", "XDG_CACHE_HOME": "xdg"}
    assert choose(both, "home") == os.path.join("local", end)
    assert choose({"XDG_CACHE_HOME": "xdg"}, "home") == os.path.join("xdg", end)
    assert choose({}, "home") == os.path.join("home", ".cache", end)


def test_folder_chosen_by_the_user_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """PYTHONPYCACHEPREFIX has priority."""
    monkeypatch.setattr(sys, "pycache_prefix", "mine")
    compiled_cache.use_compiled_cache()
    assert sys.pycache_prefix == "mine"


@pytest.mark.parametrize("command", _COMMANDS)
def test_cache_is_set_before_any_other_import(command: str) -> None:
    """Whatever is imported earlier would be compiled at each start."""
    source = (_ROOT / f"{command}.py").read_text(encoding="utf-8")
    first = next(line for line in source.splitlines() if "import " in line)
    assert first.strip() == "from compiled_cache import use_compiled_cache"


def test_a_command_fills_the_folder(tmp_path: Path) -> None:
    """The compiled files go to the folder, those of inkex included."""
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")
    }
    environment["LOCALAPPDATA"] = str(tmp_path)
    subprocess.run(
        [sys.executable, str(_ROOT / "export_layers.py"), "--help"],
        env=environment,
        check=True,
        capture_output=True,
    )
    names = {path.name.split(".")[0] for path in tmp_path.rglob("*.pyc")}
    assert {"job", "extensions"} <= names
