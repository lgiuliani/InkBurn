"""Tests for the text written in the G-code."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from gcode.generator import GCodeGenerator, to_ascii
from models.machine import MachineSettings


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Découpe à l’air", "Decoupe a l'air"),
        ("Œuvre Ä – 3×2", "OEuvre A - 3x2"),
        ("a\nM3 S1000\r\tb", "a M3 S1000  b"),
        ("日本 😀", "?? ?"),
        ("plain ; text (1)", "plain ; text (1)"),
    ],
)
def test_to_ascii(text: str, expected: str) -> None:
    """One line, readable, without a byte above 127."""
    assert to_ascii(text) == expected


def test_layer_name_cannot_add_a_command() -> None:
    """Every line made from a name is a comment."""
    generator = GCodeGenerator(MachineSettings(start_gcode="G4 P1 ; début"))
    generator.add_header("pièce")
    generator.add_comment("Layer: é\nM3 S1000")
    generator.add_footer()
    text = generator.get_gcode()
    assert text.isascii()
    assert "G4 P1 ; debut\n" in text
    assert not any(line.startswith("M3") for line in text.splitlines())
