"""Tests for layer ownership, visibility, units and extraction."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import numpy as np
import pytest

from geometry.extractor import PathExtractor
from geometry.units import document_to_machine
from raster.processor import _power_runs
from svg_layers import iter_visible_shapes

SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
  width="100mm" height="50mm" viewBox="0 0 200 100">
  <g inkscape:groupmode="layer" id="A">
    <rect id="a1" x="0" y="0" width="10" height="10"/>
    <!-- a comment -->
    <rect id="a2" x="20" y="0" width="10" height="10" display="none"/>
    <rect id="a3" x="40" y="0" width="10" height="10" style="visibility:hidden"/>
    <g id="hg" style="visibility:hidden">
      <rect id="a4" x="0" y="20" width="5" height="5" style="visibility:visible"/>
      <rect id="a5" x="10" y="20" width="5" height="5"/>
    </g>
    <g inkscape:groupmode="layer" id="A_sub">
      <rect id="s1" x="60" y="0" width="10" height="10"/>
    </g>
  </g>
  <g inkscape:groupmode="layer" id="B">
    <circle id="b1" cx="50" cy="50" r="5"/>
    <path id="b2" d="M 0 0 L 10 10"/>
  </g>
</svg>"""


@pytest.fixture()
def svg() -> inkex.SvgDocumentElement:
    """Parsed test document."""
    return inkex.load_svg(SVG.encode()).getroot()


def _ids(layer: inkex.BaseElement) -> list[str]:
    """Ids of the shapes yielded for a layer."""
    return [e.get("id") for e in iter_visible_shapes(layer)]


def test_sublayer_shapes_not_owned_by_parent(svg: inkex.SvgDocumentElement) -> None:
    """Sub-layer content belongs only to the sub-layer; hidden shapes are skipped."""
    assert _ids(svg.getElementById("A")) == ["a1", "a4"]
    assert _ids(svg.getElementById("A_sub")) == ["s1"]


def test_units_converted_to_mm(svg: inkex.SvgDocumentElement) -> None:
    """User units are scaled to mm and Y is flipped."""
    transform = document_to_machine(svg)
    point = transform.apply_to_point((200, 0))
    assert (point.x, point.y) == pytest.approx((100, 50))


def test_extractor_cache_never_mixes_layers(svg: inkex.SvgDocumentElement) -> None:
    """Each element always gets its own geometry, across repeated layer scans."""
    extractor = PathExtractor(document_to_machine(svg))
    for _ in range(5):
        for layer_id in ("A", "B", "A_sub"):
            for shape in iter_visible_shapes(svg.getElementById(layer_id)):
                segments = extractor.extract_from_element(shape)
                assert segments[0].element_id == shape.get("id")


def test_power_runs_trim_and_merge() -> None:
    """Runs of equal power merge; blank margins are dropped."""
    edges, powers = _power_runs(np.array([0, 0, 5, 5, 0, 7, 0]))
    assert (edges.tolist(), powers.tolist()) == ([2, 4, 5, 6], [5, 0, 7])
    edges, powers = _power_runs(np.array([0, 0, 0]))
    assert (edges.tolist(), powers.tolist()) == ([], [])


def test_viewbox_aspect_ratio_is_centered() -> None:
    """Default preserveAspectRatio fits and centres a mismatched viewBox."""
    doc = inkex.load_svg(
        b'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" '
        b'viewBox="0 0 200 200"/>'
    ).getroot()
    transform = document_to_machine(doc)
    top_left = transform.apply_to_point((0, 0))
    bottom_right = transform.apply_to_point((200, 200))
    assert (top_left.x, top_left.y) == pytest.approx((25, 50))
    assert (bottom_right.x, bottom_right.y) == pytest.approx((75, 0))


def test_malformed_data_uri_is_explained() -> None:
    """A data URI without a comma is not a crash."""
    from raster.source import UnreadableImageError, open_bitmap

    image = inkex.Image()
    image.set("href", "data:image/png;base64")
    with pytest.raises(UnreadableImageError, match="format is unknown"):
        open_bitmap(image)


def test_zero_size_image_is_skipped() -> None:
    """An image with an explicit zero width produces no raster lines."""
    from models.job import Job, JobType
    from raster.processor import RasterProcessor

    image = inkex.Image()
    image.set("width", "0")
    image.set("height", "10")
    image.set("href", "data:image/png;base64,AAAA")
    job = Job.create_default(JobType.RASTER)
    assert RasterProcessor().process_image_element(image, inkex.Transform(), job) == []
