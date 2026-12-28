"""Tests for the translated texts and their catalogs."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib.util
from pathlib import Path
from string import Formatter
from types import ModuleType
from typing import Set

import pytest

import translation
from models.machine import parse_scan_offsets
from translation_tools import LOCALE, use_french

_ROOT = LOCALE.parent
_CATALOGS = sorted(LOCALE.glob("*/LC_MESSAGES/inkburn.po"))
_LANGUAGES = [path.parent.parent.name for path in _CATALOGS]


def _tool() -> ModuleType:
    """Load the development script, which needs Babel."""
    pytest.importorskip("babel")
    path = _ROOT / "tools" / "translations.py"
    spec = importlib.util.spec_from_file_location("translations_tool", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fields(text: str) -> Set[str]:
    """Names between braces in a text."""
    return {name for _, name, _, _ in Formatter().parse(text) if name is not None}


def test_english_without_a_catalog() -> None:
    """The tests, like a missing language, show the texts of the code."""
    assert translation._("Settings") == "Settings"
    assert translation.ngettext("{n} job", "{n} jobs", 1) == "{n} job"
    assert translation.ngettext("{n} job", "{n} jobs", 2) == "{n} jobs"
    with pytest.raises(ValueError, match="Expected speed:offset, got '3000'"):
        parse_scan_offsets("3000")


def test_unknown_language_falls_back_to_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inkscape can pass the folder without a catalog for its language."""
    use_french(monkeypatch)
    monkeypatch.setenv("LANGUAGE", "eo")
    assert translation._("Settings") == "Settings"


def test_other_domain_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """The catalog of Inkscape itself is never used."""
    use_french(monkeypatch)
    monkeypatch.setattr(translation.localization, "GETTEXT_DOMAIN", "inkscape")
    assert translation._("Settings") == "Settings"


def test_messages_in_french(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fields are filled after the translation."""
    use_french(monkeypatch)
    assert translation._("Settings") == "Paramètres"
    with pytest.raises(ValueError, match="Format attendu.*3000"):
        parse_scan_offsets("3000")
    with pytest.raises(ValueError, match="Deux nombres.*a:1"):
        parse_scan_offsets("a:1")


def test_template_is_up_to_date() -> None:
    """Run ``python tools/translations.py`` when this fails."""
    tool = _tool()
    with tool.TEMPLATE.open("rb") as source:
        saved = tool.read_po(source)
    assert {m.id for m in saved} == {m.id for m in tool.build_template()}


@pytest.mark.parametrize("language", _LANGUAGES)
def test_catalog_is_consistent(language: str) -> None:
    """Same fields as in English, and a compiled file that matches."""
    tool = _tool()
    path = LOCALE / language / "LC_MESSAGES" / "inkburn.po"
    with path.open("rb") as source:
        catalog = tool.read_po(source, locale=language)
    with path.with_suffix(".mo").open("rb") as source:
        compiled = translation.gettext.GNUTranslations(source)
    for message in catalog:
        if not message.id or not tool._is_done(message.string):
            continue
        if isinstance(message.id, tuple):
            english, forms = set.union(*map(_fields, message.id)), message.string
            assert all(_fields(form) <= english for form in forms), message.id
            continue
        assert _fields(message.string) == _fields(message.id), message.id
        assert compiled.gettext(message.id) == message.string


def test_french_is_complete() -> None:
    """Every text of the template has a French translation."""
    tool = _tool()
    path = LOCALE / "fr" / "LC_MESSAGES" / "inkburn.po"
    with path.open("rb") as source:
        catalog = tool.read_po(source, locale="fr")
    missing = [
        message.id
        for message in tool.build_template()
        if message.id
        and not (message.id in catalog and tool._is_done(catalog[message.id].string))
    ]
    assert not missing
