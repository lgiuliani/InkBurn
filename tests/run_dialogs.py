"""Run the dialog tests with Inkscape's Python, the only one with GTK.

Usage, from the root of the project:

    "C:/Program Files/Inkscape/bin/python.exe" tests/run_dialogs.py

Pytest comes from ``.venv``. Its folders are searched last, so that inkex and
numpy stay those of Inkscape.
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_INKEX_PATHS = (
    Path(sys.prefix) / "share" / "inkscape" / "extensions",
    Path("/usr/share/inkscape/extensions"),
)


def main() -> int:
    """Run every ``test_*_dialog.py`` file.

    Returns:
        Exit code of pytest.
    """
    sys.path[:0] = [str(path) for path in _INKEX_PATHS if path.is_dir()]
    for pattern in ("Lib/site-packages", "lib/python*/site-packages"):
        sys.path += [str(path) for path in (_ROOT / ".venv").glob(pattern)]
    import pytest

    files = sorted(str(path) for path in (_ROOT / "tests").glob("test_*_dialog.py"))
    return int(pytest.main(["-q", *files, *sys.argv[1:]]))


if __name__ == "__main__":
    sys.exit(main())
