"""Tests for raster power interpolation."""

import base64
import io
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import inkex
import pytest
from PIL import Image as PilImage

from models.job import Job, JobType

try:
    from raster.processor import RasterProcessor
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


@pytest.mark.skipif(not HAS_PIL, reason="Pillow not available")
class TestRasterPowerInterpolation:
    """Raster grayscale → power mapping tests."""

    def _setup_processor(self) -> RasterProcessor:
        """Create a processor for testing."""
        return RasterProcessor(dpi=100, direction="horizontal")

    def test_black_pixel_max_power(self) -> None:
        """Black pixel (0) maps to power_max."""
        proc = self._setup_processor()
        power = proc._pixel_to_power(0, power_min=0, power_range=1000)
        assert power == 1000

    def test_white_pixel_min_power(self) -> None:
        """White pixel (255) maps to power_min."""
        proc = self._setup_processor()
        power = proc._pixel_to_power(255, power_min=0, power_range=1000)
        assert power == 0

    def test_mid_gray_half_power(self) -> None:
        """Mid-gray pixel maps to approximately half power."""
        proc = self._setup_processor()
        power = proc._pixel_to_power(128, power_min=0, power_range=1000)
        assert 490 <= power <= 510  # ~50%

    def test_power_with_min_offset(self) -> None:
        """Power interpolation with non-zero power_min."""
        proc = self._setup_processor()
        power = proc._pixel_to_power(0, power_min=100, power_range=900)
        assert power == 1000

    def test_power_range(self) -> None:
        """Power values span the full range from min to max."""
        proc = self._setup_processor()
        p_min = proc._pixel_to_power(255, power_min=200, power_range=600)
        p_max = proc._pixel_to_power(0, power_min=200, power_range=600)
        assert p_min == 200
        assert p_max == 800

    def test_mono_gradient(self) -> None:
        """Monotonic: darker pixels get more power."""
        proc = self._setup_processor()
        powers = [
            proc._pixel_to_power(v, power_min=0, power_range=1000)
            for v in range(255, -1, -1)
        ]
        for i in range(len(powers) - 1):
            assert powers[i] <= powers[i + 1]


def _raster_powers(image: PilImage.Image, **save_options: object) -> list[float]:
    """Engrave a bitmap one dot per pixel and return the power of each dot.

    Args:
        image: Single-row source bitmap.
        **save_options: Extra options of the PNG encoder.

    Returns:
        S value of each dot, with ``power_min=100`` and ``power_max=900``.
    """
    buffer = io.BytesIO()
    image.save(buffer, "PNG", **save_options)
    element = inkex.Image()
    element.set("width", str(image.width))
    element.set("height", str(image.height))
    data = base64.b64encode(buffer.getvalue()).decode()
    element.set("href", f"data:image/png;base64,{data}")
    job = Job(type=JobType.RASTER, power_min=100.0, power_max=900.0)
    (line,) = RasterProcessor(dpi=254).process_image_element(
        element, inkex.Transform(scale=0.1), job
    )
    powers: list[float] = []
    for start, end, power in zip(line.points, line.points[1:], line.powers[1:]):
        powers += [power] * round((end.x - start.x) / 0.1)
    return powers


class TestRasterTransparency:
    """Transparent pixels are engraved as if laid on white."""

    def test_rgba(self) -> None:
        """Transparent, half-transparent and opaque black pixels."""
        image = PilImage.new("RGBA", (3, 1), (0, 0, 0, 0))
        image.putpixel((1, 0), (0, 0, 0, 128))
        image.putpixel((2, 0), (0, 0, 0, 255))
        clear, half, black = _raster_powers(image)
        assert clear == 100
        assert half == pytest.approx(500, abs=5)
        assert black == 900

    def test_gray_with_alpha(self) -> None:
        """A grayscale image with an alpha channel."""
        image = PilImage.new("LA", (2, 1), (0, 0))
        image.putpixel((1, 0), (0, 255))
        assert _raster_powers(image) == [100, 900]

    def test_palette_with_transparent_index(self) -> None:
        """A palette image where one black entry is transparent."""
        image = PilImage.new("P", (2, 1), 0)
        image.putpalette([0, 0, 0, 0, 0, 0])
        image.putpixel((1, 0), 1)
        assert _raster_powers(image, transparency=0) == [100, 900]

    def test_palette_with_alpha_table(self) -> None:
        """A palette image with one alpha value per entry."""
        image = PilImage.new("P", (3, 1), 0)
        image.putpalette([0, 0, 0] * 3)
        image.putpixel((1, 0), 1)
        image.putpixel((2, 0), 2)
        clear, half, black = _raster_powers(image, transparency=bytes([0, 128, 255]))
        assert (clear, black) == (100, 900)
        assert half == pytest.approx(500, abs=5)

    def test_opaque_image_is_unchanged(self) -> None:
        """An opaque image keeps its white-to-black power mapping."""
        image = PilImage.new("RGB", (2, 1), "white")
        image.putpixel((1, 0), (0, 0, 0))
        assert _raster_powers(image) == [100, 900]
