"""Document-to-machine coordinate conversion for InkBurn.

SVG user units are mapped to machine millimetres with the root viewport
transform (``width``/``height``, ``viewBox`` and ``preserveAspectRatio``,
per SVG 2), then the Y axis is flipped so that the machine origin sits at
the bottom-left corner of the page.
"""

from inkex import SvgDocumentElement
from inkex.transforms import Transform

_ALIGN_FACTORS = {"min": 0.0, "mid": 0.5, "max": 1.0}


def _viewport_transform(
    svg: SvgDocumentElement, page_width: float, page_height: float
) -> Transform:
    """Compute the SVG 2 viewport transform from user units to page mm.

    Args:
        svg: Root ``<svg>`` element of the document.
        page_width: Page width in mm.
        page_height: Page height in mm.

    Returns:
        Transform from user units to page millimetres (Y down).
    """
    vb_x, vb_y, vb_w, vb_h = svg.get_viewbox()
    if vb_w <= 0 or vb_h <= 0:
        scale = svg.to_dimensional(1.0, "mm")
        return Transform(((scale, 0.0, 0.0), (0.0, scale, 0.0)))

    scale_x, scale_y = page_width / vb_w, page_height / vb_h
    parts = (svg.get("preserveAspectRatio") or "xMidYMid meet").split()
    align = parts[0]
    if align != "none":
        fit = max if len(parts) > 1 and parts[1] == "slice" else min
        scale_x = scale_y = fit(scale_x, scale_y)
        align_x = _ALIGN_FACTORS.get(align[1:4].lower(), 0.5)
        align_y = _ALIGN_FACTORS.get(align[5:8].lower(), 0.5)
    else:
        align_x = align_y = 0.0

    tx = -vb_x * scale_x + align_x * (page_width - vb_w * scale_x)
    ty = -vb_y * scale_y + align_y * (page_height - vb_h * scale_y)
    return Transform(((scale_x, 0.0, tx), (0.0, scale_y, ty)))


def document_to_machine(svg: SvgDocumentElement) -> Transform:
    """Build the affine transform from SVG user units to machine millimetres.

    Args:
        svg: Root ``<svg>`` element of the document.

    Returns:
        Transform to compose (on the left) with element transforms.
    """
    page_width = svg.to_dimensional(svg.viewport_width, "mm")
    page_height = svg.to_dimensional(svg.viewport_height, "mm")
    flip = Transform(((1.0, 0.0, 0.0), (0.0, -1.0, page_height)))
    return flip @ _viewport_transform(svg, page_width, page_height)
