"""SVG I/O for layer, job and document data.

Reads and writes ``data-job-X`` JSON attributes and ``data-material`` on SVG
layer ``<g>`` elements, and the document settings on ``<svg>``. Also handles cleaning stale attributes when jobs are removed.
"""

import logging
import re
from typing import Dict, List, Tuple

from lxml import etree

from constants import VERSION
from svg_layers import get_layer_name, list_layers, is_visible
from models.document import ORIGIN_LABELS, DocumentSettings
from models.layer import MATERIAL_ATTRIBUTE, Layer
from models.machine import Origin
from translation import _

logger = logging.getLogger(__name__)

_ORIGIN_ATTRIBUTE = "data-inkburn-origin"
_CUT_LAST_ATTRIBUTE = "data-inkburn-cut-last"
_VERSION_ATTRIBUTE = "data-inkburn-version"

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

        layer = Layer.from_svg_attributes(layer_id, label, visible, attrs)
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
        Settings to use for this drawing. Unknown values are replaced by their
        default and described in ``rejected``.
    """
    origin, cut_last = defaults.origin, defaults.cut_last
    rejected: List[str] = []
    saved = svg_root.get(_ORIGIN_ATTRIBUTE)
    if saved in {choice.value for choice in Origin}:
        origin = Origin(saved)
    elif saved is not None:
        rejected.append(
            _(
                "The start point saved in the drawing is unknown ('{value}'): "
                "'{default}' is used instead."
            ).format(value=saved, default=_(ORIGIN_LABELS[origin]))
        )
    saved = svg_root.get(_CUT_LAST_ATTRIBUTE)
    if saved in ("true", "false"):
        cut_last = saved == "true"
    elif saved is not None:
        rejected.append(
            _(
                "'Engrave all layers before cutting' has an unknown value in the "
                "drawing ('{value}'): '{default}' is used instead."
            ).format(value=saved, default=_("yes") if cut_last else _("no"))
        )
    return DocumentSettings(origin, cut_last, tuple(rejected))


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


def save_version(svg_root: etree._Element) -> None:
    """Write the version of InkBurn whose format the whole drawing follows.

    Call it only when every job of the drawing is written again, or when the
    drawing has none yet. Drawings without this attribute come from version 1.5
    or an earlier one.

    Args:
        svg_root: Root ``<svg>`` element.
    """
    svg_root.set(_VERSION_ATTRIBUTE, VERSION)


def has_jobs(svg_root: etree._Element) -> bool:
    """Tell whether a layer of the drawing already has a job.

    Args:
        svg_root: Root ``<svg>`` element.
    """
    return any(
        _DATA_JOB_RE.match(key) for elem in list_layers(svg_root) for key in elem.attrib
    )
