"""Tests for the version of InkBurn written in the drawing."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path

import inkex
import pytest

pytest.importorskip("gi")

import pattern_command
from constants import VERSION
from kerf_pattern import KerfTest
from persistence.svg_io import has_jobs

_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/'
    'namespaces/inkscape" width="200mm" height="200mm" viewBox="0 0 200 200"{version}>'
    '<g id="a" inkscape:groupmode="layer"{job}/></svg>'
)
_JOB = """ data-job-0='{"type":"cut"}'"""


@pytest.mark.parametrize(
    ("job", "written", "expected"),
    [("", "", VERSION), (_JOB, "", None), (_JOB, "0.9", "0.9"), ("", "0.9", VERSION)],
)
def test_material_test_keeps_the_version_of_older_jobs(
    monkeypatch: pytest.MonkeyPatch, job: str, written: str, expected: str | None
) -> None:
    """A new version there would hide that the other jobs need a conversion."""
    test = KerfTest()
    windows = []

    def open_window(*args: object) -> object:
        """Keep the window to confirm it."""
        windows.append(KerfTest.open_window(test, *args))
        return windows[-1]

    monkeypatch.setattr(test, "open_window", open_window)
    monkeypatch.setattr(pattern_command.Gtk, "main", lambda: windows[-1]._confirm())
    monkeypatch.setattr(pattern_command.Gtk, "main_quit", lambda *_: None)
    version = f' data-inkburn-version="{written}"' if written else ""
    test.document = inkex.load_svg(_SVG.format(version=version, job=job).encode())
    test.svg = test.document.getroot()
    test.effect()
    assert has_jobs(test.svg)
    assert test.svg.get("data-inkburn-version") == expected


def test_documents_give_the_same_version() -> None:
    """They are changed together at each release."""
    folder = Path(__file__).parent.parent
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert f"**Version**: {VERSION} (" in readme.splitlines()[-1]
    changes = (folder / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
    assert next(line for line in changes if line.startswith("## ")) == f"## {VERSION}"
