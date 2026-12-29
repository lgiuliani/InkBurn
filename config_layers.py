"""Inkscape extension entry point — Layer & Job Configuration.

Opens a GTK 3.24 dialog where users can manage multiple laser jobs
per SVG layer: add/remove/reorder jobs, toggle active state, and
edit per-job parameters. The settings of the whole drawing are there too.
"""

if __name__ == "__main__":
    from compiled_cache import use_compiled_cache

    use_compiled_cache()

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

import inkex

from models.document import DocumentSettings
from persistence.preferences import load_machine_settings
from persistence.svg_io import (
    load_document_settings,
    load_layers,
    save_document_settings,
    save_layers,
    save_version,
)
from config_core.ui import UIManager
from translation import _


class LayerConfigDialog(inkex.EffectExtension):
    """Inkscape effect extension opening the layer/job editor."""

    def effect(self) -> None:
        """Run the effect: load layers, show dialog, save back."""
        svg_root = self.document.getroot()

        layers, elements = load_layers(svg_root)
        if not layers:
            inkex.errormsg(_("No layers found in document."))
            return

        settings = load_machine_settings()
        document = load_document_settings(
            svg_root, DocumentSettings.defaults(settings)
        )
        manager = UIManager(layers, elements, settings, document)

        manager.window.show_all()
        manager.window.connect("destroy", Gtk.main_quit)
        Gtk.main()

        if manager.saved:
            save_layers(layers, elements)
            save_document_settings(svg_root, manager.document)
            save_version(svg_root)


if __name__ == "__main__":
    LayerConfigDialog().run()
