"""Tests for machine settings persistence."""

import sys
import os
import tempfile
from pathlib import Path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest

import export_layers
from models.machine import AirCommand, DebugLevel, MachineSettings
from persistence.preferences import load_machine_settings, save_machine_settings


class TestMachineSettings:
    """Machine settings model tests."""

    def test_default_values(self) -> None:
        """Default settings have sensible values."""
        s = MachineSettings()
        assert s.max_power == 1000
        assert s.max_speed == 6000
        assert s.debug_level == DebugLevel.WARNING

    def test_clamp_power_over_max(self) -> None:
        """Power above max is clamped."""
        s = MachineSettings(max_power=500)
        assert s.clamp_power(800) == 500

    def test_clamp_power_under_zero(self) -> None:
        """Negative power is clamped to zero."""
        s = MachineSettings()
        assert s.clamp_power(-50) == 0

    def test_clamp_speed(self) -> None:
        """Speed above max is clamped."""
        s = MachineSettings(max_speed=3000)
        assert s.clamp_speed(5000) == 3000


class TestMachineSettingsPersistence:
    """INI file round-trip tests."""

    def test_round_trip(self) -> None:
        """Settings survive save→load cycle."""
        with tempfile.NamedTemporaryFile(suffix=".ini", delete=False) as f:
            path = f.name

        try:
            settings = MachineSettings(
                max_power=800,
                max_speed=4000,
                travel_speed=3000,
                resolution=0.05,
                kerf_width=0.1,
                laser_mode=True,
                debug_level=DebugLevel.INFO,
                path_optimization=False,
                direction_optimization=False,
                autolaunch=True,
            )
            save_machine_settings(settings, path=path)
            loaded = load_machine_settings(path=path)

            assert loaded.max_power == 800
            assert loaded.max_speed == 4000
            assert loaded.travel_speed == 3000
            assert loaded.resolution == pytest.approx(0.05)
            assert loaded.kerf_width == pytest.approx(0.1)
            assert loaded.laser_mode is True
            assert loaded.debug_level == DebugLevel.INFO
            assert loaded.path_optimization is False
            assert loaded.direction_optimization is False
            assert loaded.autolaunch is True
        finally:
            os.unlink(path)

    def test_missing_file_returns_defaults(self) -> None:
        """Missing INI file produces default settings."""
        settings = load_machine_settings(path="/nonexistent/path.ini")
        assert settings.max_power == 1000

    @pytest.mark.parametrize("command", list(AirCommand))
    def test_air_command_round_trip(
        self, tmp_path: Path, command: AirCommand
    ) -> None:
        """Every air command survives a save and load cycle."""
        path = str(tmp_path / "inkburn.ini")
        save_machine_settings(MachineSettings(air_command=command), path=path)
        assert load_machine_settings(path=path).air_command is command

    def test_old_file_without_air_command(self, tmp_path: Path) -> None:
        """A file written before the setting existed loads and uses M7."""
        path = tmp_path / "inkburn.ini"
        path.write_text(
            "[InkBurn]\nmax_power = 800\nlaser_mode = true\n", encoding="utf-8"
        )
        settings = load_machine_settings(path=str(path))
        assert settings.max_power == 800
        assert settings.air_command is AirCommand.M7


_NUMBERS = (
    "acceleration", "resolution", "kerf_width", "work_width", "work_height",
    "rapid_gap", "module_power",
)


@pytest.mark.parametrize("name", _NUMBERS)
@pytest.mark.parametrize("text", ["nan", "inf", "-inf", "1e999", "-0.2", "fast"])
def test_impossible_number_in_the_file(tmp_path: Path, name: str, text: str) -> None:
    """The message names the file, and the default value is not used silently."""
    path = tmp_path / "inkburn.ini"
    path.write_text(f"[InkBurn]\n{name} = {text}\n", encoding="utf-8")
    with pytest.raises(inkex.AbortExtension) as error:
        load_machine_settings(str(path))
    assert str(path) in str(error.value)
    assert (name if text != "fast" else text) in str(error.value)


@pytest.mark.parametrize("name", ["max_power", "max_speed", "travel_speed"])
@pytest.mark.parametrize("text", ["-5", "nan", "0"])
def test_impossible_limit_in_the_file(tmp_path: Path, name: str, text: str) -> None:
    """No power and no speed are refused; the travel speed may be unknown."""
    path = tmp_path / "inkburn.ini"
    path.write_text(f"[InkBurn]\n{name} = {text}\n", encoding="utf-8")
    if (name, text) == ("travel_speed", "0"):
        assert load_machine_settings(str(path)).travel_speed == 0
        return
    with pytest.raises(inkex.AbortExtension):
        load_machine_settings(str(path))


def test_file_that_is_not_an_ini(tmp_path: Path) -> None:
    """A damaged file gets the same message."""
    path = tmp_path / "inkburn.ini"
    path.write_text("max_power = 5\n", encoding="utf-8")
    with pytest.raises(inkex.AbortExtension):
        load_machine_settings(str(path))


def test_values_out_of_the_windows_still_load(tmp_path: Path) -> None:
    """Files edited by hand keep working, and 0 means unknown."""
    path = tmp_path / "inkburn.ini"
    lines = [f"{name} = 0" for name in _NUMBERS] + ["max_speed = 90000"]
    path.write_text("[InkBurn]\n" + "\n".join(lines), encoding="utf-8")
    settings = load_machine_settings(str(path))
    assert [getattr(settings, name) for name in _NUMBERS] == [0] * len(_NUMBERS)
    assert settings.max_speed == 90000


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1.0])
def test_settings_built_without_a_file(value: float) -> None:
    """The library and the windows go through the same check."""
    with pytest.raises(ValueError, match="kerf_width"):
        MachineSettings(kerf_width=value)
    with pytest.raises(ValueError, match="max_power"):
        MachineSettings(max_power=value)
    for table in (((3000.0, float("nan")),), ((value, 0.1),)):
        with pytest.raises(ValueError):
            MachineSettings(scan_offsets=table)


def test_export_shows_the_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The user reads a sentence, not the trace of a crash."""
    path = tmp_path / "inkburn.ini"
    path.write_text("[InkBurn]\nkerf_width = nan\n", encoding="utf-8")
    drawing = tmp_path / "d.svg"
    drawing.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    monkeypatch.setattr(
        export_layers, "load_machine_settings", lambda: load_machine_settings(str(path))
    )
    with pytest.raises(SystemExit):
        export_layers.ExportGCode().run([str(drawing)])
    shown = capsys.readouterr().err
    assert "kerf_width" in shown and "Traceback" not in shown
    assert not (tmp_path / "d.nc").exists()
