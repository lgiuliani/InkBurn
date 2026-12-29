"""
Central constants for InkBurn extension.

This module consolidates all configuration constants used across the InkBurn
extension to ensure consistency and make maintenance easier.
"""

VERSION = "1.5"
"""Version of InkBurn, saved in the drawings. Change it at each release."""

# =============================================================================
# XML/SVG Namespaces
# =============================================================================

NS = {
    'svg': 'http://www.w3.org/2000/svg',
    'inkscape': 'http://www.inkscape.org/namespaces/inkscape'
}

INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"


def inkscape_qname(local: str) -> str:
    """Clark notation ``{namespace}local`` for Inkscape XML attributes.

    Use for ``elem.get(...)`` / ``elem.set(...)`` where lxml expects expanded
    names, avoiding duplicated ``f\"{{{...}}}name\"`` literals.

    Args:
        local: Local name without prefix (e.g. ``\"label\"``, ``\"groupmode\"``).

    Returns:
        Full attribute name in Clark notation.
    """
    return f"{{{INKSCAPE_NS}}}{local}"


# =============================================================================
# G-Code Generation
# =============================================================================

COORD_PRECISION = 2       # Decimal precision for coordinate output (mm)
GCODE_SEPARATOR = ''      # Separator between words of a G-code block
SIMPLIFY_TOLERANCE = 0.01  # Max deviation (mm) when merging collinear moves
ARC_TOLERANCE = 0.03      # Max deviation (mm) between moves and the arc replacing them
ARC_CENTER_PRECISION = 3  # Decimal precision for I and J (mm)


# =============================================================================
# Path Processing
# =============================================================================

CURVE_PRECISION = 0.1    # Bézier flattening tolerance (mm)
ARC_CURVE_PRECISION = 0.01  # Same, when arcs replace the moves (mm)
START_ROOM_TOLERANCE = 0.1  # Moves behind the start point worth a warning (mm)
CLOSED_PATH_TOLERANCE = 0.01  # Distance threshold to consider a path closed (mm)

