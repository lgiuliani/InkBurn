"""Tests for linked images, their proportions, depth and opacity."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path
from typing import List

import inkex
import numpy as np
import pytest
from lxml import etree
from PIL import Image

import export_layers
from export_layers import ExportGCode
from models.job import Job, JobType
from models.machine import MachineSettings
from models.path import PathSegment
from raster.processor import RasterProcessor
from raster.source import UnreadableImageError, complete_link, open_bitmap


@pytest.fixture
def photo(tmp_path: Path) -> Path:
    """Save a black image of 4 x 2 pixels, with a space in its name."""
    path = tmp_path / "my é photo.png"
    Image.new("L", (4, 2), 0).save(path)
    return path


def _element(href: object, **attributes: str) -> inkex.Image:
    """Create an image element."""
    element = inkex.Image()
    element.set("xlink:href", str(href))
    for name, value in attributes.items():
        element.set(name, value)
    return element


def _engrave(element: inkex.Image, dpi: int = 254) -> List[PathSegment]:
    """Engrave with S0 for white and S1000 for black, one unit being 1 mm."""
    job = Job(type=JobType.RASTER, power_min=0.0, power_max=1000.0)
    return list(RasterProcessor(dpi=dpi).process_image_element(
        element, inkex.Transform(), job
    ))


def _bounds(lines: List[PathSegment]) -> List[float]:
    """Smallest and largest X, then Y, of the scan lines."""
    xs = [point.x for line in lines for point in line.points]
    ys = [point.y for line in lines for point in line.points]
    return [min(xs), max(xs), min(ys), max(ys)]


def test_every_kind_of_link_is_followed(photo: Path) -> None:
    """Inkscape writes relative, encoded and absolute links."""
    folders = [photo.parent / "missing", photo.parent]
    links = [photo, photo.as_uri(), photo.name, "my%20%C3%A9%20photo.png"]
    for link in links:
        element = _element(link)
        complete_link(element, folders)
        assert element.get("xlink:href") == photo.as_uri()
        assert open_bitmap(element).size == (4, 2), link


def test_percent_sign_in_a_file_name(tmp_path: Path) -> None:
    """A link that is not encoded is tried as it is."""
    Image.new("L", (1, 1)).save(tmp_path / "50%20.png")
    element = _element("50%20.png")
    complete_link(element, [tmp_path])
    assert open_bitmap(element).size == (1, 1)


@pytest.mark.parametrize(
    ("href", "message"),
    [
        ("gone%20away.png", "the file gone away.png does not exist"),
        ("https://example.com/a.png", "not a file of this computer"),
    ],
)
def test_missing_image_is_explained(href: str, message: str, tmp_path: Path) -> None:
    """The user learns what to fix."""
    with pytest.raises(UnreadableImageError, match=message):
        complete_link(_element(href), [tmp_path])


def test_image_without_link_is_explained() -> None:
    """The bitmap is missing, not the file."""
    with pytest.raises(UnreadableImageError, match="it has no file"):
        open_bitmap(_element(""))


@pytest.mark.parametrize("visible", [True, False])
def test_missing_image_is_left_out(
    visible: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inkscape would draw an icon, engraved by a whole layer job."""
    messages: List[str] = []
    monkeypatch.setattr(
        export_layers, "debug_output", lambda _s, text, *_: messages.append(text)
    )
    rendered: List[bool] = []

    def render(_layers: object, document: etree._ElementTree, _folder: str) -> dict:
        """Note whether Inkscape would still see the image."""
        rendered.append(document.getroot().getElementById("i") is not None)
        return {}

    monkeypatch.setattr(export_layers, "render_layers", render)
    exporter = ExportGCode()
    exporter._settings = MachineSettings()
    exporter.tempdir, exporter.options.input_file = str(tmp_path), None
    exporter.document = inkex.load_svg(
        f"""<svg xmlns="http://www.w3.org/2000/svg"
        xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
        width="50mm" height="50mm" viewBox="0 0 50 50">
        <g inkscape:groupmode="layer" id="L" inkscape:label="Photos"
         data-job-0='{{"type":"raster","params":{{"source":"layer"}}}}'
         style="display:{"inline" if visible else "none"}">
        <image id="i" href="gone.png" width="9" height="9"/></g></svg>""".encode()
    )
    monkeypatch.setattr(exporter, "preprocess", lambda: None)
    monkeypatch.setattr(exporter, "document_path", lambda: str(tmp_path / "d.svg"))
    exporter.save(None)
    expected = (
        "Image 'i' of layer 'Photos' is not engraved: the file gone.png does not exist."
    )
    assert (expected in messages) is visible
    assert rendered == [False]


def test_16_bit_gray_is_scaled(tmp_path: Path) -> None:
    """Pillow alone turns every value above 255 into white."""
    path = tmp_path / "deep.png"
    Image.fromarray(np.array([[0, 20000, 65535]], dtype=np.uint16)).save(path)
    bitmap = open_bitmap(_element(path))
    assert np.asarray(bitmap.convert("L")).tolist() == [[0, 78, 255]]


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [
        ("", [0, 8, 2, 6]),
        ("xMinYMin meet", [0, 8, 0, 4]),
        ("xMaxYMax", [0, 8, 4, 8]),
        ("none", [0, 8, 0, 8]),
        ("xMidYMid slice", [0, 8, 0, 8]),
    ],
)
def test_proportions(photo: Path, ratio: str, expected: List[float]) -> None:
    """A 2:1 bitmap in a square box is not stretched unless asked."""
    lines = _engrave(
        _element(photo, width="8", height="8", preserveAspectRatio=ratio)
    )
    assert _bounds(lines) == pytest.approx(expected, abs=0.06)


def test_slice_crops_the_bitmap(tmp_path: Path) -> None:
    """The box shows one half of the bitmap, chosen by the alignment."""
    path = tmp_path / "halves.png"
    halves = Image.new("L", (40, 20), 255)
    halves.paste(0, (0, 0, 20, 20))
    halves.save(path)
    box = {"width": "8", "height": "8"}
    left = _element(path, preserveAspectRatio="xMinYMid slice", **box)
    right = _element(path, preserveAspectRatio="xMaxYMid slice", **box)
    assert _bounds(_engrave(left)) == pytest.approx([0, 8, 0, 8], abs=0.06)
    # The dots next to the cut still blend with the hidden half.
    assert _bounds(_engrave(right))[1] < 1.5


def test_missing_height_follows_the_bitmap(photo: Path) -> None:
    """A size that is not given keeps the proportions."""
    assert _bounds(_engrave(_element(photo, width="8"))) == pytest.approx(
        [0, 8, 0, 4], abs=0.06
    )


def test_opacity_lowers_the_power(photo: Path) -> None:
    """The opacity of the image and of its group both count."""
    image = _element(photo, width="4", height="2", style="opacity:.5")
    group = inkex.Group()
    group.append(image)
    assert max(_engrave(image)[0].powers) == pytest.approx(500, abs=3)
    group.set("opacity", "0.5")
    assert max(_engrave(image)[0].powers) == pytest.approx(250, abs=4)
    group.set("opacity", "0")
    assert not _engrave(image)
