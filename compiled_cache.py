"""Folder where Python keeps the compiled form of the libraries.

Inkscape is usually installed where the user cannot write, so Python would
compile inkex and GTK again each time a command starts, which takes seconds.
This module only imports what Python has already loaded.
"""

import os
import sys
from typing import Mapping


def cache_folder(environment: Mapping[str, str], home: str) -> str:
    """Choose a folder that the user can write to.

    Args:
        environment: Environment variables.
        home: Home folder, used when no variable names a cache folder.

    Returns:
        Folder reserved for InkBurn. It can be deleted at any time.
    """
    base = (
        environment.get("LOCALAPPDATA")
        or environment.get("XDG_CACHE_HOME")
        or os.path.join(home, ".cache")
    )
    return os.path.join(base, "InkBurn", "cache")


def use_compiled_cache() -> None:
    """Keep compiled files between runs; call it before the other imports.

    Python checks the date and size of each source, so an update of Inkscape
    or InkBurn is compiled again. A folder chosen by the user is respected.
    """
    if sys.pycache_prefix is None:
        sys.pycache_prefix = cache_folder(os.environ, os.path.expanduser("~"))
