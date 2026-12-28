# CLAUDE.md

InkBurn (shown as "Ink/Burn" in Inkscape) is an Inkscape 1.4+ extension that
turns SVG layers into GRBL 1.1 G-code for laser engraving and cutting. The
reference machine is a Sculpfun S10; files are sent with LaserGRBL.

Talk to the maintainer in French. Write code, docstrings, comments and commit
messages in English.

## Scope

- Inkscape owns every SVG manipulation. InkBurn only converts SVG to G-code.
- Before writing geometry or image code, look for an `inkex` API, then for an
  Inkscape action run through `inkex.command`. Custom code comes last.
- Out of scope: preview, simulation, machine control, firmwares other than
  GRBL 1.1, Z-axis laser control.
- The user's SVG is never modified, except for job parameters and
  document settings stored in `data-*` attributes and the layers added by the "Material
  tests" commands.

## Commands

```bash
python -m venv .venv                            # once
# Activate: .venv\Scripts\activate (Windows) or source .venv/bin/activate
pip install inkex pillow numpy pytest babel     # once; Babel is for the translations
python -m pytest tests -q                       # full suite
python -m pytest tests/test_raster.py -q        # one file
python tools/translations.py                    # after any change to a shown text
```

The tests need neither Inkscape nor a laser, except those of the GTK dialogs,
which are skipped without GTK. Run them with Inkscape's Python:

```bash
"C:/Program Files/Inkscape/bin/python.exe" tests/run_dialogs.py
```

`preprocess()`, the kerf compensation and the whole-layer rendering need
Inkscape itself, so say clearly when a change was not tried there.

## Architecture

Entry points, each with its `.inx` file:

| File | Role |
| --- | --- |
| `export_layers.py` | Export orchestration (`inkex.OutputExtension`) |
| `output_gcode.py` | Same export from the File menu of Inkscape, sent to the standard output |
| `config_layers.py` | Layer and job dialog |
| `config_global.py` | Settings dialog: machine and preferences tabs |
| `config_library.py` | Material library window |
| `power_grid.py` | Adds a power / speed test grid to the SVG |
| `kerf_pattern.py` | Adds a kerf test to the SVG |
| `scan_offset_pattern.py` | Adds a scan offset test to the SVG |

Export flow: `preprocess()` converts objects to paths, `load_layers()` reads the
jobs, `export_prepare.py` runs the kerf compensation and the layer rendering, each
visible layer runs its active jobs in order, and the generator streams a `.nc`
file next to the SVG.

| Module | Role |
| --- | --- |
| `models/job.py` | `Job` and `JOB_PARAM_SPECS`, the single source for job fields, defaults and UI rows |
| `models/machine.py` | `MachineSettings`, saved in `inkburn.ini` |
| `models/document.py` | Start point and cut order, saved on `<svg>`; the INI file holds their defaults |
| `models/library.py` | Material library: machine, material, then settings per job type |
| `models/grid.py` | Test grid: values to try and job of each square |
| `models/calibration.py` | Kerf and scan offset tests: jobs and texts |
| `models/limits.py` | Job settings compared with the machine limits |
| `models/path.py` | `PathSegment`, the unit passed from geometry to G-code |
| `persistence/` | Reads and writes `data-job-X` attributes, the INI file and `materials.json` |
| `export_prepare.py` | Work done by Inkscape before the G-code is written |
| `compiled_cache.py` | Compiled Python files kept between runs; first import of each entry point |
| `translation.py` | `_()`, `ngettext()` and `N_()`; catalogs are in `locale/` |
| `svg_layers.py` | Layer listing, visibility, shape and image iteration |
| `svg_style.py` | Fill, gradient and color to laser power |
| `pattern_command.py` | Common part of the "Material tests" commands |
| `svg_grid.py`, `svg_calibration.py` | Draw the test patterns in the document |
| `geometry/units.py` | Document units to machine millimetres |
| `geometry/` (others) | Extraction, hatching, path ordering, simplification |
| `raster/processor.py` | Images to scan-line segments |
| `gcode/generator.py` | Modal GRBL output; the only place that writes G-code |
| `config_core/` | GTK 3 interface |

## Invariants

- Geometry after extraction is in machine millimetres, Y up, origin at the
  bottom-left corner of the page. Never mix it with SVG user units.
- `powers[i]` is the S value of the move that ends at `points[i]`.
- A shape belongs only to its nearest layer; sublayers run their own jobs.
- Hidden layers and hidden objects are never exported.
- `data-job-X` JSON must stay backward compatible: existing keys keep their name
  and meaning, and new ones have a default. Put new type-specific options in
  `params` through `JOB_PARAM_SPECS`.
- `inkburn.ini` files written by older versions must still load.
- `materials.json` files written by older versions must still load.
- Gradients are read in the user space of their shape, not of the document.
- Cache by lxml element, never by `id(element)`: proxies are recycled.

## G-code rules

- Laser control uses M3, M4 and M5 only. Feed rates are in mm/min.
- With `$32=1`, G0 turns the beam off. With `$32=0`, emit M5 before each travel.
- Arm the laser with `S0`; the burning power goes on the following G1.
- Never repeat a modal word that has not changed.
- Clamp every S and F value to the machine limits.
- The program always ends with the laser and the air off.

## Sculpfun S10

- No limit switches: zero is where the head sits when LaserGRBL connects. Do not
  assume homing, and warn when a move leaves the work area.
- The air relay answers to M7, not M8 (documented by Sculpfun; a later firmware
  may differ), so the command must stay configurable.
- Max rate and acceleration are not confirmed. Ask for the `$$` output instead of
  hardcoding values taken from another model.

## Code rules

- Python 3.12+. Runtime dependencies: only what Inkscape ships (`inkex`, `numpy`,
  Pillow, GTK 3). No Pydantic.
- Type hints on every function; avoid `Any` unless justified. Google-style
  docstrings on every public module, class and function.
- Small single-purpose functions, `@dataclass` for data, classes only when they
  add clarity. Prefer docstrings to inline comments.
- `print` is forbidden. Use `logging`, and `debug_output()` for messages meant for
  the Inkscape user.
- Texts shown to the user go through `_()`; constants read at import are marked with
  `N_()` and translated when shown. Use fixed texts with named fields, then
  `.format()`, never f-strings. Compare values, never shown texts.
- Never translate the G-code, saved values, material names or `logging` messages.
- Let programming errors crash. Do not add `try/except` that hides a failure.
- Stream large output; do not build the whole G-code in memory.

## Workflow

- One commit per feature or fix, directly on `main`, once the tests pass.
- Every bug fix comes with a test that fails without it.
- When the output changes on purpose, update `examples/` and say why.
- Update `README.md` when a user-visible option changes, and its screenshots in
  `docs/images/` when a window changes. Installation steps are in `INSTALL.md`.
- Any change to emitted G-code is followed by a low-power trial on the real
  machine. List what to try in the report given after the commit.
