# Ink/Burn

**Ink/Burn** is a powerful Inkscape extension for laser cutting and engraving. It converts SVG designs into GRBL 1.1 compatible G-code files (.nc) for use with laser controllers and software like LaserGRBL.

## ✨ Features

### Multi-Job Per Layer
- **Unlimited jobs per layer** — Each SVG layer can have multiple laser operations
- **Four job types**: Cut, Contour (marking), Fill (vector hatching), and Raster (image engraving)
- **Job ordering** — Add, duplicate, remove, and reorder jobs via the UI, or copy them to other layers
- **Active/Inactive toggle** — Enable or disable jobs without deletion

### Document Settings
Set under the layers in *Configure Layer & Job*, and saved in the SVG:
- **Start point (where the head is)**: bottom-left corner (default) or center of the page, or of the drawing
  (objects that have an active job, without overscan). Place the head on that point before
  starting. Except for the page corner, only the overall size is checked against the work area.
  From the corner of the drawing, a message tells how far the head goes to the left of that
  point and below it, because of the overscan or the kerf: leave this room
- **Engrave all layers before cutting**: runs every contour, fill and raster job of the document, then
  the cuts, so that parts do not move while they are engraved. Off by default: jobs run
  layer by layer
- **Set as default**: keeps both values on the computer, for the drawings that have none. It
  is saved at once. A drawing has its own values as soon as *Save & Close* is pressed

### Job Types

**Contour (marking)**
- Marks the lines of the drawing exactly where they are: no kerf, no offset, no tabs
- Runs with the engravings when *Engrave all layers before cutting* is on; M4 by default so
  that corners do not burn
- Keeps its own settings in each material, apart from the cuts
- Files that use it need this version of InkBurn or a later one

**Cut**
- Traces path outlines
- **Kerf**: width of the cut for this material; 0 uses the default one of Settings
- **Kerf compensation**: outlines grow and holes shrink by half the kerf width set in
  Settings, so parts keep their drawn size. Uncheck it on jobs that only mark lines
- **Offset**: extra distance in mm added to the compensation (positive = larger parts and
  smaller holes). Earlier versions stored this value but ignored it
- Open paths are always cut on the line, and contours too small to shrink are cut on the line
  with a warning. Offsets under 0.01 mm are ignored
- **Tabs per contour** and **Tab width**: uncut bridges that keep the parts in the sheet (0 =
  none). The width is the one left in the material, kerf included. Small contours get fewer
  tabs, or none
- **Cut shared lines once**: objects drawn twice and edges common to two parts are cut a single
  time, within the job. With the kerf compensation, common edges move apart: leave exactly one
  kerf between the parts, and the two cuts become one at the right size
- Multi-pass support
- Inner contours are always cut before the contour around them, within a job
- M3 (constant power) or M4 (dynamic power) laser modes
- Clips and masks are not applied to cut, contour, fill and image-only jobs: the object is processed in
  full and a warning names it. A raster job set to the whole layer applies them

**Fill (Hatching)**
- Vector scanline hatching for filled areas
- Solid and gradient fill color → laser power interpolation (white=min, black=max)
- Configurable angle (0-360°), spacing, and alternating direction
- **Cross-hatch**: each pass engraves all the shapes at the chosen angle, then all of them again at
  +90°, which hides the lines. The material burns twice, so lower the power or raise the speed.
  Off by default
- **Sweep**: each shape separately (default), or the whole layer at once. In the second case each
  line crosses all the shapes of the layer, with a single run-up at each end:
  - every shape keeps its color or its gradient. The beam is off between them, and blanks longer
    than *Skip gaps longer than* are crossed at full speed
  - where shapes overlap, the one on top wins, as on the screen: a white shape hides the one below
  - a shape thinner than the line spacing can fall between two lines and be missed

  Choose the **whole layer** for texts and for many small shapes side by side, above all at high
  speed. Keep **each shape separately** for a few shapes more than about 1 cm apart from left to
  right, since every line would cross the blank. Estimated times with lines every 0.125 mm,
  angle 0° and 1000 mm/s²:

  | Drawing | Speed | Each shape | Whole layer |
  | --- | --- | --- | --- |
  | Word of 10 letters, 14 mm font | 3000 mm/min | 2 min 53 s | 2 min 00 s |
  | Same word | 6000 mm/min | 4 min 13 s | 1 min 20 s |
  | Two 10 mm squares, 5 mm apart | 3000 mm/min | 50 s | 50 s |
  | Two 10 mm squares, 20 cm apart | 3000 mm/min | 57 s | 3 min 28 s |
- Open paths with a fill are engraved as if they were closed, as Inkscape shows them. White shapes
  are skipped, unless power min is above 0
- New jobs use M4 (dynamic power); saved jobs keep their mode

**Raster (Image Engraving)**
- **Engrave**: images only, or the whole layer as displayed. In the second case Inkscape
  renders the layer (without its sublayers), so texts, strokes, effects, clips and masks are
  engraved as you see them; anything outside the page is left out
- Grayscale → laser power interpolation (white=min, black=max)
- Transparent areas count as white, even when the image is inverted, and the opacity of the image
  lowers its power
- Embedded and linked images both work, and keep their proportions like in Inkscape. A linked file
  that is missing is named in a message and the rest is exported
- **Rendering**: grayscale (variable power), Floyd–Steinberg dithering, or plain black and
  white. The last two only use power min and power max, which suits materials that do not
  render grays
- **Invert** and **Gamma** (above 1 lightens the mid-tones)
- Configurable DPI and scan direction
- Requires Pillow (PIL): `pip install Pillow`

### G-code Output
- **GRBL 1.1 compliant** with spec-compliant headers and footers
- **Units from the document**: SVG user units are converted to millimetres using the
  document size and `viewBox` (works for mm, px, in… documents)
- **Layer/job/shape comments** for easy debugging, without accents because GRBL takes some
  of their bytes for immediate commands
- **Power/speed clamping** to prevent exceeding machine limits
- **Compact output**:
  - modal words (G0/G1, F, S) and unchanged coordinates are never repeated
  - collinear moves with the same power are merged into one move
  - raster lines merge identical pixels into one move and skip blank margins
  - with laser mode (`$32=1`) the laser is armed once per job (`M3 S0`/`M4 S0`);
    travel uses G0, so no M3/M5 toggling per shape
  - air assist (M7 or M8, then M9) only switched when it changes
  - shortest number formatting (`X12.5`, no trailing zeros, no `-0`)
- **Fast engraving** (fill and raster jobs, laser mode `$32=1`):
  - *Overscan*: each line starts earlier and ends later with the laser at `S0`, by
    speed² / (2 × acceleration), so the head burns at constant speed. It can be switched
    off per job and stays off until the acceleration is entered in Settings
  - blanks inside a raster line are crossed with G0 above a configurable length
  - *Scan offsets* realign forward and backward lines
- **Job report** — size, head travel and estimated duration are shown after the export. The
  estimate follows the GRBL planner (acceleration, corners, look-ahead) but not the serial
  link, so very dense images can take longer. Set the debug level to `critical` to hide it
- **Work area check** — a warning is shown when a move, overscan included, goes below
  zero or beyond the configured work area
- **Path optimization** with nearest-neighbor ordering, open-path reversal and
  closed-loop re-seating on the vertex closest to the laser head

### Settings
- Global power/speed limits with automatic clamping
- Configurable travel speed and kerf width. Every field has a tooltip
- **Air assist command**: `M7` (default), `M8`, or
  `None` to never emit an air command (`M9` included). Applies to jobs with "Air assist"
  checked. Settings files saved by older versions have no such entry and use `M7`; choose
  `M8` if your machine relied on it. GRBL only accepts `M7` when its firmware was built
  with `ENABLE_M7`
- **Travel speed**: the `$110` rate, only used to estimate the duration
- **Acceleration**: the lowest of `$120` and `$121` from the `$$` output, in mm/s²
- **Work area** width and height in mm (0 = unknown: only negative positions are reported)
- **Skip gaps longer than**: empty parts of an engraved line above this length are crossed with
  G0, at full speed. 5 mm by default, 0 to never do it; needs `$32=1`
- **Gradient step**: shortest distance between two power changes in gradient fills
- **Scan offsets**: `speed:gap` entries separated by `;`, for example `3000:0.05; 6000:0.1`.
  The gap is the distance in mm measured between the edges of forward and backward lines;
  each line is moved back by half of it. Use a negative gap if the correction goes the wrong
  way. Values are interpolated between speeds and the last one is kept above. This is also
  applied with `$32=0`
- **Write curves as arcs (G2/G3)**: cut and contour jobs follow the drawing more closely (0.03 mm) with
  fewer lines, which helps when the serial link slows the head down. Off by default
- **Start G-code** and **End G-code**: your own lines, run before the first job and after the
  return to zero. They are written as they are, accents removed: InkBurn does not check them, nor count them in
  the size and time. Units, absolute mode and laser off are set again after them
- INI-based persistence (portable across installations)
- Debug output levels (critical / warning / info)

## ⚠️ Development Disclaimer

**This software is currently in active development and should be used with caution.** 

- **Safety First**: Always verify and test generated G-code files before using them on your laser
- **Test Runs**: Perform test runs on scrap material at low power settings first
- **Supervision**: Never leave your laser engraver unattended
- **No Warranty**: This software is provided "as is" without any warranty of safety or accuracy

**Use at your own risk and always prioritize safety when working with laser equipment.**

## 📦 Installation

1. **Clone or download** this repository
2. **Copy** the InkBurn folder to your Inkscape extensions directory:
   - **Windows**: `%APPDATA%\Roaming\inkscape\extensions\`
   - **Linux**: `~/.config/inkscape/extensions/`
   - **macOS**: `~/Library/Application Support/org.inkscape.Inkscape/config/inkscape/extensions/`
3. **Install Pillow** (optional, for raster jobs):
   ```bash
   pip install Pillow
   ```
4. **Restart** Inkscape

## 🚀 Usage

### 1. Configure the Machine
`Extensions > Ink/Burn > Settings`

Set your laser's maximum power, speed, and other global parameters. These settings apply to all documents and provide safety limits.

Choose or type the **manufacturer** and the **model**: the characteristics of the machine are
saved with them in the material library, and come back when you pick that machine again. They
include the optical power of the laser module, the limits, the work area, the air command, the
arcs and the start and end G-code. They are in the *Machine* tab; the
*Preferences* tab is kept on the computer only and does not follow the machine.

### 2. Configure Layer Jobs
`Extensions > Ink/Burn > Configure Layer & Job`

- **Select a layer** from the left panel
- **Add jobs** using the "+" button — choose cut, contour, fill, or raster
- **Configure each job**: speed, power, passes, laser mode, type-specific params
- **Reorder jobs** using ↑↓ buttons (jobs execute in order)
- **Powers** are entered in percent of the *Max laser power* of the Settings, and the S value is
  shown beside them. The SVG and the material library keep the S value: if you change the maximum
  power, the same job shows another percentage. Above 100 %, the job exceeds the machine limit
- **Duplicate** copies the selected job just below it
- **Copy to layers…** adds copies of the selected job, or of all the jobs of the layer, after the
  jobs of the layers you check. Nothing is replaced, and these layers keep their own material:
  press *Apply* there to use its settings
- **Hover a parameter** to read what it does
- **Toggle active/inactive** — inactive jobs won't export
- **Layer material**: one material per layer, remembered in the SVG. Only the materials of the
  machine chosen in Settings are listed. Picking one gives every job of the layer the
  settings saved for its type (cut, contour, fill, raster): speed, power, passes, laser mode,
  air, kerf, line spacing, DPI, rendering and gamma. Tabs, offset, angle and the other options
  of the drawing do not change. Jobs added later get the settings too; *Apply* restores them
- To create or update a material, type its name, set up the jobs and press *Save*: it stores one
  configuration per job type (the selected job, or else the first of its type). The library is
  `materials.json`, next to the extension. It comes with settings for a Sculpfun S10 (10 W): choose
  that machine in Settings to use them, and test at low power first. Other machines
  start empty, because good values depend on the machine
- **Comment**: free note about the material on this machine (supplier, result, precautions),
  shown when the material is chosen. *Save* keeps it, together with the jobs
- Values above the limits of the machine are shown in red at the bottom of the window. The
  export reports them too, and uses the limit instead
- **Save & Close** when done

### 3. Export G-code
`Extensions > Ink/Burn > Export G-code`

Processes all visible layers and their active jobs, generating a `.nc` file alongside your SVG.
The document must have been saved once (the G-code is written next to it). The SVG file
itself is never modified by the export. Sub-layers are processed as layers of their own:
their shapes are never exported with the parent layer's jobs. Texts and clones are converted
to paths in a temporary copy; if Inkscape fails to do so, no G-code is written.

**From the File menu**: *File > Save a Copy* and *File > Export* also offer the format
`Ink/Burn : G-code GRBL (.nc)`. The G-code is the same, but you choose the name and the folder, the
document does not have to be saved first, and the file is not opened afterwards. Your document
stays an SVG.

The *Export* window works on a copy of the document, which changes with its mode:

- **Page** keeps the page, so the zero is the same as with the other commands. Objects entirely
  outside the page are not exported
- **Drawing** and **Selection** crop the page to the objects. A start point set on the page then
  moves with it: the zero is the corner or the center of the cropped page. Ink/Burn does not
  correct this. Check the position before starting, or use *Save a Copy*

### 4. Optional: Material Tests
`Extensions > Ink/Burn > Material tests`

Three commands add a test pattern to the document, in ordinary layers with their own jobs. They
start from the settings of the material, and write beside the pattern what identifies it. Export
the document, then run it on a scrap.

#### Power / Speed Test Grid

Adds a "Test grid" layer to the document: one square per power (columns) and speed (rows),
each with its own job, plus a title and labels. Export it like any drawing, then keep the best values.
Values above the machine limits cannot be entered.

- **Material**: pick one of the materials of the machine, then the test. The window starts from
  the settings saved for them: power and speed from 40 % below to 40 % above the known values,
  within the machine limits, then passes, line spacing, laser mode and air. The labels use the
  contour settings of the material. Everything can still be changed
- A material without settings for the test leaves the values as they are, and a new name can be
  typed to test an unknown material
- **Columns** and **Rows** can vary the power, the speed, the passes or, for engraving, the line
  spacing. The settings that are not on an axis are shared by all the squares. The squares that
  burn the least run first
- **Title and labels**: the title gives the material and the shared settings, to read an
  offcut later. Uncheck it to draw the squares only
- **Keep the result**: every square remembers the material. Open *Configure Layer & Job*, select
  the layer of the best square and press *Save* next to the material

#### Kerf Test

Cuts a rectangle into equal strips. Each line is cut once, exactly where it is drawn, and the
outline comes last so that the strips do not move.

1. Leave the strips in the opening and push them all to one side
2. Measure the total gap on the other side with a caliper
3. Kerf = gap / (number of strips + 1). The divisor is written above the pattern: a gap of
   1.65 mm with 10 strips is a kerf of 1.65 / 11 = 0.15 mm
4. Enter it in *Configure Layer & Job*, in **Kerf (mm)** of the cut job, and press *Save* beside
   the material to keep it. For every material without its own value, use **Default kerf** in
   *Settings*, *Machine* tab

#### Scan Offset Test

Engraves a block of spaced lines per speed, back and forth. The beam reacts with a delay, so the
forward and backward lines do not end at the same place.

1. In *Settings*, *Machine* tab, note the **Scan offsets** and **empty the field**: the export
   applies them, and the test would only show the gap that remains. The **Acceleration** must be
   known, otherwise the ends of the lines are engraved too slowly
2. Export and engrave the test
3. For each speed, measure the gap between the ends of the forward lines and those of the
   backward lines, on one side of the block. A magnifier helps
4. Enter the results in **Scan offsets**, for example `1000:0.02; 3500:0.06; 6000:0.1`
5. Engrave the test again, this time with the table: the ends must be aligned. If the gap is
   larger, change the sign of the values

### 5. Optional: Material Library
`Extensions > Ink/Burn > Material Library`

Shows the settings of every machine in one table, whichever machine is chosen in the
Settings. The same action on the same material is grouped, so that machines can be compared.

- **Cells** are edited in place; an empty cell means *unknown* and leaves the job unchanged.
  Powers are also shown in percent, and in watts when the power of the laser module is known
  (an estimate, to compare lasers of different sizes). Values above the limits of the machine are in red
- **Comment** belongs to the material on one machine: it is the same for all its actions
- **Copy** gives a material to another machine as a starting point: powers keep the same
  percentage, and settings already there are never replaced. Test before use, because the same
  percentage does not give the same result on another laser
- **Machines** tab: characteristics of each machine. Changing them here does not change the
  Settings: pick the machine again there to load them

## 📖 Example Workflow

1. Create an SVG with multiple layers:
   - **Layer 1**: Rectangle (for fill hatching and cut outline)
   - **Layer 2**: Image (for raster engraving)

2. Open **Configure Layer & Job**:
   - Layer 1: Add **Fill** job (1200mm/min, 50 % power, 45° angle, 0.5mm spacing)
              Add **Cut** job (800mm/min, 60 % power, 1 pass)
   - Layer 2: Add **Raster** job (800mm/min, 0-60 % power, 300 DPI)

3. **Export G-code** → `your_file.nc`

4. Load in LaserGRBL or your controller software

See `examples/example.svg` for a complete demo with expected output.


## 🧪 Testing

Run the test suite:
```bash
cd InkBurn
pytest tests/ -v
```

The tests of the dialogs need GTK, so they run with the Python of Inkscape (Windows example):

```bash
"C:/Program Files/Inkscape/bin/python.exe" tests/run_dialogs.py
```

## 🌍 Translations

Menus, windows and messages follow the language of Inkscape (*Edit > Preferences > Interface*).
They are available in English and French; English is shown when a translation is missing. The
G-code, the saved files and what the material tests add to the drawing are always in English.

To add a language or change a translation (German here, `de`):

```bash
pip install babel                        # once, only to translate
python tools/translations.py de          # creates locale/de/LC_MESSAGES/inkburn.po
```

1. Fill each `msgstr` of the `.po` file with a text editor or [Poedit](https://poedit.net). Keep
   the fields in braces, such as `{entry}`, as they are.
2. Run `python tools/translations.py` again. It adds the new texts, drops the old ones and compiles
   the `.mo` file read by Inkscape.
3. Restart Inkscape, and commit the `.pot`, `.po` and `.mo` files.

## 📋 Data Format

Jobs are stored as JSON in `data-job-X` attributes on SVG layer `<g>` elements:

```xml
<g inkscape:groupmode="layer" 
   inkscape:label="My Layer"
   data-job-0='{"id": "uuid", "type": "cut", "active": true, "speed": 800, ...}'
   data-job-1='{"id": "uuid", "type": "fill", "active": true, ...}'>
  <!-- shapes -->
</g>
```

This format is human-readable and version-control friendly.

The document settings are attributes of `<svg>`. A missing one takes the value of `inkburn.ini`:

```xml
<svg data-inkburn-origin="page_corner" data-inkburn-cut-last="false">
```

`data-inkburn-origin` is `page_corner`, `page_center`, `drawing_corner` or `drawing_center`.

## 🛠️ Requirements

- **Inkscape**: 1.4 or later
- **Disk**: about 7 MB in `%LOCALAPPDATA%\InkBurn\cache` (`~/.cache/InkBurn` on Linux), so that
  windows open faster from the second time. The folder can be deleted at any time
- **Python**: 3.12 or later (bundled with Inkscape 1.4)
- **Pillow** (optional): For raster jobs only

## 🤝 Contributing

Contributions are welcome! Please open issues or pull requests on the [GitHub repository](https://github.com/lgiuliani/inkburn).

## 📄 License

Ink/Burn is licensed under the **GPL V3 License**. See [LICENSE](LICENSE) for details.

## 🙏 Acknowledgments

Ink/Burn is inspired by **Ink/Stitch**, the popular Inkscape embroidery extension.

## 📧 Contact

For questions or support: [l_giuliani@hotmail.com](mailto:l_giuliani@hotmail.com)

---

**Version**: 1.5  
**Last Updated**: 2026-02-17
