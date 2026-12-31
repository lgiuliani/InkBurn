"""Shapes of the layers, listed once for the whole export."""

from typing import Dict, List

import inkex

from svg_layers import iter_visible_shapes
from svg_style import has_visible_fill, is_painted

Shapes = List[inkex.ShapeElement]


class LayerShapes:
    """Shapes to export in each layer, in paint order.

    Finding out what is visible reads the style of every object and of its
    parents again, so each list is made when it is first needed, then kept. The
    lists must not be changed, nor the document while they are in use.
    """

    def __init__(self) -> None:
        """Start without any list."""
        self._visible: Dict[inkex.Layer, Shapes] = {}
        self._painted: Dict[inkex.Layer, Shapes] = {}
        self._filled: Dict[inkex.Layer, Shapes] = {}

    def visible(self, layer: inkex.Layer) -> Shapes:
        """List the shapes that are not hidden, even without fill nor stroke."""
        if layer not in self._visible:
            self._visible[layer] = list(iter_visible_shapes(layer))
        return self._visible[layer]

    def painted(self, layer: inkex.Layer) -> Shapes:
        """List the shapes that can be seen, for the jobs that follow the lines."""
        if layer not in self._painted:
            self._painted[layer] = list(filter(is_painted, self.visible(layer)))
        return self._painted[layer]

    def filled(self, layer: inkex.Layer) -> Shapes:
        """List the shapes with a fill to engrave."""
        if layer not in self._filled:
            self._filled[layer] = list(filter(has_visible_fill, self.visible(layer)))
        return self._filled[layer]
