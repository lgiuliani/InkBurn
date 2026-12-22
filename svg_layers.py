"""SVG layer and shape helpers for InkBurn.

Layer discovery, visibility checks, and per-layer element filtering
used by the export pipeline, SVG optimization, and persistence.
"""

from collections.abc import Iterator
from typing import List

import inkex
from lxml import etree

from constants import NS, inkscape_qname

_NON_RENDERED_CONTAINERS = (
    inkex.Defs,
    inkex.ClipPath,
    inkex.elements.Mask,
    inkex.elements.Marker,
    inkex.elements.Pattern,
    inkex.elements.Symbol,
)


def list_layers(svg: etree._Element) -> List[etree._Element]:
    """Get all layers (including sub-layers) from the SVG document.

    Args:
        svg: Root ``<svg>`` element.

    Returns:
        Layers in the order shown by Inkscape's Layers panel, topmost
        first (i.e. reversed XML document order).
    """
    layers = svg.xpath('//svg:g[@inkscape:groupmode="layer"]', namespaces=NS)
    return list(reversed(layers))


def get_layer_name(layer: etree._Element) -> str:
    """Get the human-readable name of a layer element.

    Args:
        layer: Layer ``<g>`` element.

    Returns:
        Label string, falling back to ``id`` or ``"Unnamed Layer"``.
    """
    return layer.get(inkscape_qname("label")) or layer.get("id") or "Unnamed Layer"


def get_object_name(elem: etree._Element) -> str:
    """Get the name of an object as shown in Inkscape's Objects panel.

    Args:
        elem: SVG element.

    Returns:
        Label, falling back to ``id`` or the tag name.
    """
    return elem.get(inkscape_qname("label")) or elem.get("id") or elem.tag_name


def iter_clip_owners(elem: etree._Element) -> Iterator[etree._Element]:
    """Yield the elements whose clip or mask applies to an element.

    Args:
        elem: SVG element.

    Yields:
        *elem* itself then its ancestors, when they carry a ``clip-path``
        or a ``mask``.
    """
    for candidate in (elem, *elem.iterancestors()):
        style = candidate.cascaded_style()
        if any("url(" in (style.get(name) or "") for name in ("clip-path", "mask")):
            yield candidate


def is_layer(elem: etree._Element) -> bool:
    """Detect Inkscape layer groups.

    Args:
        elem: An SVG element.

    Returns:
        True if *elem* is an ``inkscape:groupmode="layer"`` group.
    """
    return elem.get(inkscape_qname("groupmode")) == "layer"


def is_visible(elem: etree._Element) -> bool:
    """Check whether an element and all its ancestors are rendered.

    Delegates to inkex, which honours ``display``, ``visibility`` and
    ``opacity`` from inline style, presentation attributes and CSS.

    Args:
        elem: SVG element.

    Returns:
        True if the element is displayed.
    """
    return isinstance(elem, inkex.BaseElement) and elem.is_visible()


def is_shape_element(elem: etree._Element) -> bool:
    """Check if an element is a drawable, path-convertible shape.

    Args:
        elem: SVG element.

    Returns:
        True for shapes (path, rect, circle, …); False for groups,
        images, text containers, comments and non-SVG nodes.
    """
    return (
        isinstance(elem, inkex.ShapeElement)
        and not isinstance(elem, (inkex.Group, inkex.Image, inkex.TextElement))
        and hasattr(elem, "path")
    )


def _iter_layer_content(layer: etree._Element) -> Iterator[etree._Element]:
    """Yield descendants owned by *layer*, in document order.

    Sub-layers, ``display:none`` subtrees and non-rendered containers
    (defs, clip paths, masks, …) are pruned, so every element is attributed
    to exactly one layer. Other hidden elements are skipped but their
    children are still visited, since a descendant may override
    ``visibility``.

    Args:
        layer: Layer ``<g>`` element.

    Yields:
        Visible descendant elements belonging to this layer.
    """
    for child in layer:
        if not isinstance(child, inkex.BaseElement):
            continue
        if is_layer(child) or isinstance(child, _NON_RENDERED_CONTAINERS):
            continue
        if child.cascaded_style().get("display") == "none":
            continue
        if child.is_visible():
            yield child
        yield from _iter_layer_content(child)


def iter_visible_shapes(layer: etree._Element) -> Iterator[etree._Element]:
    """Yield visible shapes belonging strictly to this layer.

    Args:
        layer: Layer ``<g>`` element.

    Yields:
        Shape elements in document (paint) order.
    """
    return (elem for elem in _iter_layer_content(layer) if is_shape_element(elem))


def get_image_elements(layer: etree._Element) -> List[etree._Element]:
    """Collect visible ``<image>`` elements belonging strictly to a layer.

    Args:
        layer: Layer ``<g>`` element.

    Returns:
        List of ``<image>`` elements in document order.
    """
    return [
        elem for elem in _iter_layer_content(layer) if isinstance(elem, inkex.Image)
    ]
