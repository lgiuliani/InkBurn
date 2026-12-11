"""Inkscape extension entry point — SVG Optimization.

Reorders SVG shape elements inside each layer using a nearest-neighbour
heuristic to minimize laser travel distance, without changing object
types or layer membership. Elements are only reordered among siblings
of the same parent group.
"""

from typing import List

import inkex

from debug_utils import debug_output
from geometry.extractor import PathExtractor
from geometry.optimizer import PathOptimizer
from geometry.units import document_to_machine
from models import DebugLevel, MachineSettings
from models.path import PathSegment
from persistence.preferences import load_machine_settings
from svg_layers import is_visible, iter_visible_shapes, list_layers


class SvgOptimize(inkex.EffectExtension):
    """Inkscape effect that reorders SVG elements for optimal laser path."""

    def effect(self) -> None:
        """Reorder elements in each visible layer."""
        svg = self.document.getroot()
        extractor = PathExtractor(document_to_machine(svg))
        settings = load_machine_settings()
        total_reordered = 0

        for layer_elem in list_layers(svg):
            if not is_visible(layer_elem):
                continue
            total_reordered += self._reorder_layer(layer_elem, extractor, settings)

        if total_reordered == 0:
            debug_output(settings, "No reordering needed.", DebugLevel.INFO)

    @staticmethod
    def _reorder_layer(
        layer_elem: inkex.Layer,
        extractor: PathExtractor,
        settings: MachineSettings,
    ) -> int:
        """Reorder the shapes of one layer.

        Args:
            layer_elem: Layer ``<g>`` element.
            extractor: Path extractor in machine space.
            settings: Machine settings (for debug output).

        Returns:
            Number of elements moved.
        """
        shapes: List[inkex.ShapeElement] = []
        firsts: List[PathSegment] = []
        for shape in iter_visible_shapes(layer_elem):
            segments = extractor.extract_from_element(shape)
            if segments:
                shapes.append(shape)
                firsts.append(segments[0])
        if len(shapes) < 2:
            return 0

        optimized, metrics = PathOptimizer().optimize(
            firsts, enable_direction_optimization=False
        )
        position_of = {id(seg): idx for idx, seg in enumerate(firsts)}
        order = [position_of[id(seg)] for seg in optimized]
        if order == list(range(len(shapes))):
            return 0

        for idx in order:
            shape = shapes[idx]
            parent = shape.getparent()
            parent.remove(shape)
            parent.append(shape)

        debug_output(
            settings,
            f"Reordered {len(order)} elements: "
            f"travel reduced by {metrics.travel_savings:.1f}%",
            DebugLevel.INFO,
        )
        return len(order)


if __name__ == "__main__":
    SvgOptimize().run()
