"""Texts shown in the language of Inkscape.

Inkscape finds the catalog named by ``translationdomain`` in the ``.inx`` file
and passes its folder to the scripts. Without it, for example in the tests, the
texts stay in English.

Texts defined when a module is loaded are marked with :func:`N_`, then given to
:func:`_` when they are shown.
"""

import gettext
from functools import cache

from inkex import localization

DOMAIN = "inkburn"


@cache
def _catalog() -> gettext.NullTranslations:
    """Load the catalog of the language of Inkscape, once.

    Returns:
        Catalog, or one that returns the English texts when there is none.
    """
    if localization.GETTEXT_DOMAIN != DOMAIN:
        return gettext.NullTranslations()
    return gettext.translation(
        DOMAIN, localization.GETTEXT_DIRECTORY, fallback=True
    )


def _(text: str) -> str:
    """Translate a text.

    Args:
        text: English text. Fields such as ``{name}`` are filled afterwards.

    Returns:
        Text to show.
    """
    return _catalog().gettext(text)


def ngettext(singular: str, plural: str, count: int) -> str:
    """Translate a text that depends on a number.

    Args:
        singular: English text for one.
        plural: English text for the other numbers.
        count: Number that is shown.

    Returns:
        Text to show.
    """
    return _catalog().ngettext(singular, plural, count)


def N_(text: str) -> str:
    """Mark a text for translation without translating it yet.

    Args:
        text: English text.

    Returns:
        The same text.
    """
    return text
