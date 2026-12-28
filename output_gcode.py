"""Inkscape extension entry point — G-code format of the File menu.

Used by "Save a Copy" and "Export". Inkscape chooses the file and writes in it
what this script sends to the standard output.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

from pathlib import Path
from typing import BinaryIO

from export_layers import ExportGCode


class OutputGCode(ExportGCode):
    """Inkscape output extension that sends the G-code to Inkscape."""

    def save(self, stream: BinaryIO) -> None:
        """Generate the G-code, then send it at once.

        Inkscape keeps what it has received even when the script fails, and a
        program cut short would leave the laser on. Nothing is therefore sent
        before the end.

        Args:
            stream: Binary standard output, read by Inkscape.
        """
        complete = Path(self.tempdir) / "output.nc"
        self.write_gcode(complete, Path(self.document_path() or "").stem or "untitled")
        stream.write(complete.read_bytes())


if __name__ == "__main__":
    OutputGCode().run()
