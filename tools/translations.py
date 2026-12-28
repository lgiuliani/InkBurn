"""Extract the texts to translate and compile the catalogs.

Development tool: it needs Babel (``pip install babel``), InkBurn does not.
Run it from any folder after changing a text or a translation:

    python tools/translations.py          # update and compile every language
    python tools/translations.py de       # the same, and add German
"""

import argparse
import io
import logging
import sys
from pathlib import Path
from typing import Iterator, List, Tuple
from xml.etree import ElementTree

from babel.messages.catalog import Catalog
from babel.messages.extract import extract_from_file
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po, write_po

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
LOCALE = ROOT / "locale"
TEMPLATE = LOCALE / "inkburn.pot"

_IGNORED = ("tests", "tools", "examples")
_KEYWORDS = {"_": None, "N_": None, "ngettext": (1, 2)}
_INX = "{http://www.inkscape.org/namespace/inkscape/extension}"
_INX_TEXTS = ("name", "menu-tip", "filetypename", "filetypetooltip")

Text = str | Tuple[str, ...]


def _python_texts(path: Path) -> Iterator[Text]:
    """List the marked texts of a Python file."""
    options = {"encoding": "utf-8"}
    for _line, text, _comments, _context in extract_from_file(
        "python", path, keywords=_KEYWORDS, options=options
    ):
        yield text


def _inx_texts(path: Path) -> Iterator[Text]:
    """List the texts of an ``.inx`` file that Inkscape translates."""
    root = ElementTree.parse(path).getroot()
    if root.get("translationdomain") != "inkburn":
        return
    for node in root.iter():
        if node.get("translatable") == "no":
            continue
        if node.tag == f"{_INX}submenu":
            yield node.attrib["name"]
        elif node.tag.removeprefix(_INX) in _INX_TEXTS and node.text:
            yield node.text


def _sources() -> List[Path]:
    """List the files of the extension, hidden folders excluded."""
    found = [*ROOT.rglob("*.py"), *ROOT.rglob("*.inx")]
    return sorted(
        path
        for path in found
        if not path.relative_to(ROOT).parts[0].startswith((".", *_IGNORED))
    )


def build_template() -> Catalog:
    """Collect every text to translate.

    Returns:
        Catalog without translations.
    """
    catalog = Catalog(project="InkBurn", version="1", charset="utf-8", fuzzy=False)
    for path in _sources():
        texts = _python_texts(path) if path.suffix == ".py" else _inx_texts(path)
        for text in texts:
            catalog.add(text, locations=[(path.relative_to(ROOT).as_posix(), 0)])
    return catalog


def _write(path: Path, catalog: Catalog) -> None:
    """Write a catalog, unless only its dates would change."""
    buffer = io.BytesIO()
    write_po(buffer, catalog, width=88, include_lineno=False, sort_output=True)
    content = buffer.getvalue()
    if path.exists() and _undated(path.read_bytes()) == _undated(content):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _undated(content: bytes) -> List[bytes]:
    """Lines of a catalog without the dates written by Babel."""
    return [line for line in content.splitlines() if b"-Date: " not in line]


def _update(language: str, template: Catalog) -> None:
    """Add the new texts to a language, then compile it.

    Args:
        language: Code of the language, such as ``fr``.
        template: Texts to translate.
    """
    path = LOCALE / language / "LC_MESSAGES" / "inkburn.po"
    catalog = Catalog(locale=language, project="InkBurn", fuzzy=False)
    if path.exists():
        with path.open("rb") as source:
            catalog = read_po(source, locale=language)
    # A text that changed is translated again rather than guessed.
    catalog.update(template, no_fuzzy_matching=True)
    catalog.obsolete.clear()
    _write(path, catalog)
    # Compiled from the saved file, whose dates only change with its texts.
    with path.open("rb") as source:
        catalog = read_po(source, locale=language)
    with path.with_suffix(".mo").open("wb") as target:
        write_mo(target, catalog)
    missing = sum(1 for message in catalog if message.id and not _is_done(message.string))
    logger.info("%s: %d texts, %d to translate", language, len(catalog), missing)


def _is_done(translation: Text) -> bool:
    """Tell whether a text, with all its plurals, is translated."""
    forms = translation if isinstance(translation, tuple) else (translation,)
    return all(forms)


def main() -> int:
    """Update the template and every language.

    Returns:
        Exit code.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Update the translations.")
    parser.add_argument("new", nargs="*", help="languages to add, such as de")
    template = build_template()
    _write(TEMPLATE, template)
    known = {path.parent.parent.name for path in LOCALE.glob("*/LC_MESSAGES/*.po")}
    for language in sorted(known | set(parser.parse_args().new)):
        _update(language, template)
    return 0


if __name__ == "__main__":
    sys.exit(main())
