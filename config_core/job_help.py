"""Short explanation of each job parameter, shown as a tooltip."""

from models.job import JobType
from translation import N_, _

_HELP = {
    "laser_mode": N_(
        "M3 keeps the same power at any speed. M4 lowers it when the head "
        "slows down, so corners burn less."
    ),
    "air_assist": N_(
        "Starts the air during this job, with the command chosen in "
        "Settings."
    ),
    "speed": N_("Speed of the head while it burns. Slower burns deeper."),
    "power_max": N_("Power of the beam. Values above the machine limit are reduced."),
    "power_min": N_("Power of the lightest colours. Grays are shared between min and max."),
    "passes": N_("Number of times the whole job is repeated."),
    "offset": N_(
        "Extra distance added to the kerf compensation. Positive makes parts "
        "larger and holes smaller."
    ),
    "kerf": N_(
        "Moves the cut by half the kerf, so that parts and holes have the drawn "
        "size. Open paths stay on the line."
    ),
    "kerf_width": N_(
        "Width of material burnt by the beam. 0 uses the default kerf of "
        "Settings, Machine tab."
    ),
    "tabs": N_(
        "Uncut bridges that keep each part in the sheet. Small contours get fewer, "
        "or none."
    ),
    "tab_width": N_("Width left in the material, kerf included."),
    "merge_lines": N_(
        "Runs only once over lines drawn twice or common to two parts of "
        "this job."
    ),
    "angle": N_("Direction of the lines. 0 is horizontal."),
    "sweep": N_(
        "At once, each line crosses all the shapes of the layer: faster for a "
        "text or shapes side by side. Where shapes overlap, the top one is engraved."
    ),
    "cross_hatch": N_(
        "Engraves each pass a second time, with lines at 90° to the first "
        "ones. The material burns twice: lower the power or raise the speed."
    ),
    "spacing": N_("Distance between two lines. Smaller is darker and slower."),
    "alternate": N_(
        "Every other line runs backwards, which is faster. Turn it off if the "
        "edges are not aligned."
    ),
    "overscan": N_(
        "Runs past the ends of each line with the beam off, so that the speed is "
        "steady. The head leaves the drawing by a few millimetres, more at high speed: "
        "keep this room around the shapes, above all near the edges of the machine. "
        "The export warns when a limit is passed. Needs $32=1 and a known acceleration."
    ),
    "source": N_(
        "Images only, or everything visible in the layer: texts, strokes, clips "
        "and masks included."
    ),
    "dpi": N_("Lines per inch. 254 DPI is one line every 0.1 mm."),
    "direction": N_("Direction of the engraved lines."),
    "dither": N_(
        "Grayscale changes the power. Dithering draws grays with dots, for "
        "materials that do not render grays well."
    ),
    "invert": N_(
        "Engraves the light parts instead of the dark ones. Transparent areas "
        "stay white."
    ),
    "gamma": N_("Above 1 lightens the mid-tones, below 1 darkens them."),
}

_HELP_BY_TYPE = {
    (JobType.FILL, "power_max"): N_(
        "Power of black. Values above the machine limit are "
        "reduced."
    ),
    (JobType.RASTER, "power_max"): N_(
        "Power of black. Values above the machine limit are "
        "reduced."
    ),
    (JobType.RASTER, "power_min"): N_(
        "Power of white. Keep 0 to leave white areas "
        "untouched. Transparent areas are never engraved."
    ),
}


def job_help(job_type: JobType, name: str) -> str:
    """Explain a job parameter.

    Args:
        job_type: Type of the job.
        name: Field name.

    Returns:
        One or two sentences.
    """
    return _(_HELP_BY_TYPE.get((job_type, name)) or _HELP[name])
