"""Rendering of a whole layer to a bitmap by Inkscape."""

import copy
from pathlib import Path

import inkex
from inkex.command import inkscape, write_svg
from lxml import etree
from PIL import Image

from svg_layers import is_layer

# The bitmap comes from Inkscape, not from an unknown source.
Image.MAX_IMAGE_PIXELS = None


def render_layer(
    document: etree._ElementTree, layer_id: str, dpi: int, directory: str
) -> Image.Image:
    """Render one layer, without its sublayers, on the area of the page.

    Clips, masks, texts, strokes and effects look as they do in Inkscape.

    Args:
        document: SVG document, left unchanged.
        layer_id: Id of the layer.
        dpi: Resolution in dots per inch.
        directory: Folder for the temporary files.

    Returns:
        ``RGBA`` image covering the page, transparent where nothing is drawn.

    Raises:
        inkex.command.ProgramRunError: If Inkscape fails.
    """
    root = copy.deepcopy(document).getroot()
    layer = root.getElementById(layer_id)
    for child in layer.iterdescendants():
        if isinstance(child, inkex.BaseElement) and is_layer(child):
            child.style["display"] = "none"
    source = Path(directory) / "layer.svg"
    target = Path(directory) / "layer.png"
    target.unlink(missing_ok=True)
    write_svg(root, str(source))
    inkscape(
        str(source),
        export_id=layer_id,
        export_id_only=True,
        export_area_page=True,
        export_dpi=dpi,
        export_background_opacity=0,
        export_filename=str(target),
    )
    with Image.open(target) as image:
        return image.convert("RGBA")
