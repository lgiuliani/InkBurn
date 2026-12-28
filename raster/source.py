"""Bitmap behind an SVG ``<image>``: where to find it and how to read it."""

import base64
import binascii
import io
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Tuple
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

import numpy as np
from inkex import Image as SvgImage

from translation import _

if TYPE_CHECKING:
    from PIL import Image


class UnreadableImageError(Exception):
    """An image that is missing or in an unknown format."""


def complete_link(element: SvgImage, folders: Sequence[Path]) -> None:
    """Replace the link of an ``<image>`` by the full address of its file.

    Inkscape follows such an address wherever the document is saved.

    Args:
        element: SVG ``<image>`` element. An embedded image is left as it is.
        folders: Folders a relative link can start from, in order.

    Raises:
        UnreadableImageError: If the file does not exist; the message is meant
            for the user.
    """
    href = _href(element)
    if not href or href.startswith("data:"):
        return
    address = _linked_file(href, folders).resolve().as_uri()
    for name in ("xlink:href", "href"):
        if element.get(name):
            element.set(name, address)


def _href(element: SvgImage) -> str:
    """Read the link of an image, or its embedded data."""
    return (element.get("xlink:href") or element.get("href") or "").strip()


def open_bitmap(element: SvgImage) -> "Image.Image":
    """Open the bitmap of an ``<image>``, embedded or linked.

    Args:
        element: SVG ``<image>`` element.

    Returns:
        Bitmap with 8 bits per channel.

    Raises:
        UnreadableImageError: If the bitmap cannot be read; the message is
            meant for the user.
    """
    from PIL import Image, UnidentifiedImageError

    href = _href(element)
    if not href:
        raise UnreadableImageError(_("it has no file"))
    try:
        if href.startswith("data:"):
            data = unquote(href.partition(",")[2])
            image = Image.open(io.BytesIO(base64.b64decode(data)))
        else:
            image = Image.open(_linked_file(href, ()))
        image.load()
    except UnidentifiedImageError as exc:
        raise UnreadableImageError(_("its format is unknown")) from exc
    except (binascii.Error, OSError) as exc:
        raise UnreadableImageError(str(exc)[:300]) from exc
    return _to_8_bits(image)


def _linked_file(href: str, folders: Sequence[Path]) -> Path:
    """Find the file of a link.

    Args:
        href: Path or ``file:`` address, with or without ``%20`` codes.
        folders: Folders a relative link can start from, in order.

    Returns:
        Existing file.

    Raises:
        UnreadableImageError: If there is none.
    """
    address = urlsplit(href)
    if address.scheme == "file":
        host = f"//{address.netloc}" if address.netloc not in ("", "localhost") else ""
        names = [url2pathname(host + address.path)]
    elif len(address.scheme) > 1:
        raise UnreadableImageError(
            _("{file} is not a file of this computer").format(file=href[:300])
        )
    else:
        names = [unquote(href), href]
    for name in names:
        for folder in (*folders, Path()):
            if (folder / name).is_file():
                return folder / name
    raise UnreadableImageError(
        _("the file {file} does not exist").format(file=names[0])
    )


def _to_8_bits(image: "Image.Image") -> "Image.Image":
    """Scale 16-bit grays, which Pillow clips to white when converting."""
    from PIL import Image

    if not image.mode.startswith("I"):
        return image
    values = np.asarray(image).astype(np.float64) / 257.0
    return Image.fromarray(np.clip(np.rint(values), 0, 255).astype(np.uint8))


def fit_in_box(
    element: SvgImage, size: Tuple[int, int], box: Tuple[float, float, float, float]
) -> Tuple[Tuple[float, float, float, float], Tuple[float, float, float, float]]:
    """Apply ``preserveAspectRatio``.

    Args:
        element: SVG ``<image>`` element.
        size: Width and height of the bitmap in pixels.
        box: Left, top, width and height asked by the element.

    Returns:
        Left, top, width and height covered by the bitmap in the units of
        *box*, then the left, top, right and bottom pixels that are visible.
    """
    pixel_width, pixel_height = size
    left, top, width, height = box
    words = (element.get("preserveAspectRatio") or "").replace("defer", "").split()
    align = words[0] if words else "xMidYMid"
    whole = (0.0, 0.0, float(pixel_width), float(pixel_height))
    if align == "none":
        return box, whole

    shares = {"Min": 0.0, "Mid": 0.5, "Max": 1.0}
    share_x, share_y = shares.get(align[1:4], 0.5), shares.get(align[5:8], 0.5)
    scales = (width / pixel_width, height / pixel_height)
    if "slice" in words[1:]:
        scale = max(scales)
        seen_width = min(width / scale, pixel_width)
        seen_height = min(height / scale, pixel_height)
        seen_left = (pixel_width - seen_width) * share_x
        seen_top = (pixel_height - seen_height) * share_y
        return box, (
            seen_left,
            seen_top,
            seen_left + seen_width,
            seen_top + seen_height,
        )
    scale = min(scales)
    used_width, used_height = pixel_width * scale, pixel_height * scale
    return (
        left + (width - used_width) * share_x,
        top + (height - used_height) * share_y,
        used_width,
        used_height,
    ), whole
