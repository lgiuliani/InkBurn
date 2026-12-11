"""Document-to-machine coordinate conversion for InkBurn.

SVG user units are mapped to machine millimetres using the document's
``viewBox`` and ``width``/``height`` attributes, and the Y axis is flipped
so that the machine origin sits at the bottom-left corner of the page.
"""

from inkex import SvgDocumentElement
from inkex.transforms import Transform


def document_to_machine(svg: SvgDocumentElement) -> Transform:
    """Build the affine transform from SVG user units to machine millimetres.

    The result maps ``(x, y)`` in user units to
    ``((x - vb_x) * s, (vb_y + vb_h - y) * s)`` where ``s`` is the number of
    millimetres per user unit derived from the document settings.

    Args:
        svg: Root ``<svg>`` element of the document.

    Returns:
        Transform to compose (on the left) with element transforms.
    """
    vb_x, vb_y, _vb_w, _vb_h = svg.get_viewbox()
    vb_h = svg.viewbox_height
    mm_per_uu = svg.unit_to_viewport(1.0, "mm")
    return Transform(
        (
            (mm_per_uu, 0.0, -vb_x * mm_per_uu),
            (0.0, -mm_per_uu, (vb_y + vb_h) * mm_per_uu),
        )
    )

