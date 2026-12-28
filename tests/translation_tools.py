"""Helpers for the tests that need a translated interface."""

from pathlib import Path

import pytest

import translation

LOCALE = Path(__file__).resolve().parent.parent / "locale"


def use_french(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the script what Inkscape gives it when its interface is in French.

    Args:
        monkeypatch: Fixture that restores English after the test.
    """
    monkeypatch.setattr(translation.localization, "GETTEXT_DOMAIN", "inkburn")
    monkeypatch.setattr(translation.localization, "GETTEXT_DIRECTORY", str(LOCALE))
    monkeypatch.setenv("LANGUAGE", "fr")
    # A new cache for the test only, so that the others keep theirs.
    monkeypatch.setattr(
        translation, "_catalog", translation.cache(translation._catalog.__wrapped__)
    )
