"""SVG I/O for layer, job and document data.

Reads and writes ``data-job-X`` JSON attributes and ``data-material`` on SVG
layer ``<g>`` elements, and the document settings on ``<svg>``. Also handles cleaning stale attributes when jobs are removed.
"""

import logging
import re
from typing import Dict, List, Tuple

from lxml import etree

from svg_layers import get_layer_name, list_layers, is_visible
from models.document import DocumentSettings
from models.layer import MATERIAL_ATTRIBUTE, Layer
from models.machine import Origin

logger = logging.getLogger(__name__)

_ORIGIN_ATTRIBUTE = "data-inkburn-origin"
_CUT_LAST_ATTRIBUTE = "data-inkburn-cut-last"

_DATA_JOB_RE = re.compile(r"^data-job-(\d+)$")


def load_layers(
    svg_root: etree._Element,
) -> Tuple[List[Layer], Dict[str, etree._Element]]:
    """Load all layers and their jobs from an SVG root element.

    Layers are returned topmost first, as listed in Inkscape's Layers panel.

    Args:
        svg_root: Root ``<svg>`` element.

    Returns:
        Tuple of (ordered list of Layer models, mapping of layer_id → element).
    """
    layers: List[Layer] = []
    elements: Dict[str, etree._Element] = {}

    for elem in list_layers(svg_root):
        layer_id = elem.get("id", "")
        label = get_layer_name(elem)
        visible = is_visible(elem)
        attrs = dict(elem.attrib)

        layer = Layer.from_svg_attributes(
            layer_id,
            label,
            visible,
            attrs,
        )
        layers.append(layer)
        elements[layer_id] = elem

    return layers, elements


def save_layers(
    layers: List[Layer],
    elements: Dict[str, etree._Element],
) -> int:
    """Write layer/job data back to SVG elements.

    First cleans any stale ``data-job-X`` attributes, then writes
    the current job list.

    Args:
        layers: Layer models to persist.
        elements: Mapping of layer_id → SVG ``<g>`` element.

    Returns:
        Number of layers saved.
    """
    count = 0
    for layer in layers:
        elem = elements.get(layer.layer_id)
        if elem is None:
            continue
        clean_stale_job_attrs(elem)
        elem.attrib.pop(MATERIAL_ATTRIBUTE, None)
        for key, value in layer.to_svg_attributes().items():
            elem.set(key, value)
        count += 1
    return count


def clean_stale_job_attrs(elem: etree._Element) -> None:
    """Remove all existing ``data-job-X`` attributes from an element.

    Args:
        elem: SVG element to clean.
    """
    keys_to_remove = [k for k in elem.attrib if _DATA_JOB_RE.match(k)]
    for key in keys_to_remove:
        del elem.attrib[key]


def load_document_settings(
    svg_root: etree._Element, defaults: DocumentSettings
) -> DocumentSettings:
    """Read the settings of the drawing.

    Args:
        svg_root: Root ``<svg>`` element.
        defaults: Value of each setting that the drawing does not have.

    Returns:
        Settings to use for this drawing.
    """
    origin = svg_root.get(_ORIGIN_ATTRIBUTE)
    cut_last = svg_root.get(_CUT_LAST_ATTRIBUTE)
    return DocumentSettings(
        origin=defaults.origin if origin is None else Origin(origin),
        cut_last=defaults.cut_last if cut_last is None else cut_last == "true",
    )


def save_document_settings(
    svg_root: etree._Element, settings: DocumentSettings
) -> None:
    """Write the settings of the drawing.

    Args:
        svg_root: Root ``<svg>`` element.
        settings: Settings to write.
    """
    svg_root.set(_ORIGIN_ATTRIBUTE, settings.origin.value)
    svg_root.set(_CUT_LAST_ATTRIBUTE, str(settings.cut_last).lower())
