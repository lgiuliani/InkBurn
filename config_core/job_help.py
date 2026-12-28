"""Short explanation of each job parameter, shown as a tooltip."""

from models.job import JobType

_HELP = {
    "laser_mode": "M3 keeps the same power at any speed. M4 lowers it when the head "
    "slows down, so corners burn less.",
    "air_assist": "Starts the air during this job, with the command chosen in "
    "Settings.",
    "speed": "Speed of the head while it burns. Slower burns deeper.",
    "power_max": "Power of the beam. Values above the machine limit are reduced.",
    "power_min": "Power of the lightest colours. Grays are shared between min and max.",
    "passes": "Number of times the whole job is repeated.",
    "offset": "Extra distance added to the kerf compensation. Positive makes parts "
    "larger and holes smaller.",
    "kerf": "Moves the cut by half the kerf, so that parts and holes have the drawn "
    "size. Open paths stay on the line.",
    "kerf_width": "Width of material burnt by the beam. 0 uses the default kerf of "
    "Settings, Machine tab.",
    "tabs": "Uncut bridges that keep each part in the sheet. Small contours get fewer, "
    "or none.",
    "tab_width": "Width left in the material, kerf included.",
    "merge_lines": "Runs only once over lines drawn twice or common to two parts of "
    "this job.",
    "angle": "Direction of the lines. 0 is horizontal.",
    "sweep": "At once, each line crosses all the shapes of the layer: faster for a "
    "text or shapes side by side. Where shapes overlap, the top one is engraved.",
    "cross_hatch": "Engraves each pass a second time, with lines at 90° to the first "
    "ones. The material burns twice: lower the power or raise the speed.",
    "spacing": "Distance between two lines. Smaller is darker and slower.",
    "alternate": "Every other line runs backwards, which is faster. Turn it off if the "
    "edges are not aligned.",
    "overscan": "Runs past the ends of each line with the beam off, so that the speed "
    "is steady. Needs $32=1 and a known acceleration.",
    "source": "Images only, or everything visible in the layer: texts, strokes, clips "
    "and masks included.",
    "dpi": "Lines per inch. 254 DPI is one line every 0.1 mm.",
    "direction": "Direction of the engraved lines.",
    "dither": "Grayscale changes the power. Dithering draws grays with dots, for "
    "materials that do not render grays well.",
    "invert": "Engraves the light parts instead of the dark ones. Transparent areas "
    "stay white.",
    "gamma": "Above 1 lightens the mid-tones, below 1 darkens them.",
}

_HELP_BY_TYPE = {
    (JobType.FILL, "power_max"): "Power of black. Values above the machine limit are "
    "reduced.",
    (JobType.RASTER, "power_max"): "Power of black. Values above the machine limit are "
    "reduced.",
    (JobType.RASTER, "power_min"): "Power of white. Keep 0 to leave white areas "
    "untouched.",
}


def job_help(job_type: JobType, name: str) -> str:
    """Explain a job parameter.

    Args:
        job_type: Type of the job.
        name: Field name.

    Returns:
        One or two sentences.
    """
    return _HELP_BY_TYPE.get((job_type, name)) or _HELP[name]
