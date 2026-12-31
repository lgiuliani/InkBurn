# Ink/Burn

**Draw in Inkscape, engrave and cut with your laser.**

Ink/Burn is a free extension for [Inkscape](https://inkscape.org). It turns your drawing into
G-code, the language understood by laser machines that run GRBL 1.1.

**[Read the guide in the wiki](https://github.com/lgiuliani/InkBurn/wiki)**: installation, first engraving, every option with
pictures, and tutorials.

## The idea: each tool does what it does best

| 1. Inkscape | → | 2. Ink/Burn | → | 3. Engraving software |
| :---: | :---: | :---: | :---: | :---: |
| You draw | SVG | It translates | G-code | It drives the machine |

- **Inkscape draws.** Shapes, texts, images, layers, colors: everything about the drawing is done
  with the tools you already know. Ink/Burn does not try to replace them.
- **Ink/Burn translates.** You say what the laser must do with each layer: cut, mark, fill or
  engrave an image, at which power and speed. Ink/Burn writes the matching `.nc` file.
- **Your engraving software drives the machine.** [LaserGRBL](https://lasergrbl.com), or any other
  program that sends G-code to GRBL, shows the result, places the head and starts the job.

So Ink/Burn has no drawing tools, no preview and no machine control, and that is on purpose. It is
the link between the other two.

This approach comes from [**Ink/Stitch**](https://inkstitch.org), the extension that turns Inkscape
into an embroidery tool: the drawing stays in Inkscape, and the settings of the machine are attached
to it. Ink/Burn applies the same idea to lasers.

## Safety first

A laser can blind you and start a fire. Ink/Burn is still being developed and comes without any
warranty.

- Wear the glasses made for your laser, and ventilate the room.
- **Never leave the machine alone while it works.**
- Try every new file on a scrap at low power, and look at it in your engraving software first.
- Never burn PVC or vinyl: they release toxic and corrosive gas.

## Install

You need Inkscape 1.4 or later, a laser that runs GRBL 1.1 and a program that sends G-code. Copy the
folder of Ink/Burn into the extensions folder of Inkscape, then restart it.

**[INSTALL.md](INSTALL.md)** gives every step, and explains how to update without losing your settings.

The menus and windows are in English or French, like Inkscape:

| English | Français | What it does |
| --- | --- | --- |
| Settings | Paramètres | Describes your machine |
| Configure Layer & Job | Configurer les calques et les jobs | Says what the laser does with each layer |
| Export G-code | Exporter le G-code | Writes the file for the machine |
| Material Library | Réglages des matériaux | Shows all the saved settings in a table |
| Material tests | Tests de matière | Adds test patterns to find good settings |

## Your first engraving

1. **Describe your machine.** Open *Settings*. For a Sculpfun S10 (10 W), choose the manufacturer
   *Sculpfun* and the model *S10*: the known values are filled in, **check them**. For another
   machine, type its name and its values. Your engraving software shows most of them when you send
   `$$`. Then press *Save*.
2. **Draw.** Create a layer with a black square of 20 mm, for example, and save the drawing.
3. **Say what to do.** Open *Configure Layer & Job*, select the layer and press **+ Fill**. Choose a
   low power, then *Save & Close*.
4. **Export.** Run *Export G-code*. The `.nc` file is written next to your drawing. A message gives
   the size, the estimated duration and any problem.
5. **Engrave.** Open the file in your engraving software, place the head on the start point (the
   bottom-left corner of the page, unless you changed it), and start.

## Jobs: what the laser does

A **job** is one operation on a layer. There are four types:

| Job | What it does | Typical use |
| --- | --- | --- |
| **Cut** | Follows the outlines and corrects the width burnt by the beam | Separate parts |
| **Contour** | Follows the lines exactly as drawn | Mark a fold line, draw a thin outline |
| **Fill** | Fills the inside of the shapes with lines | Engrave texts and logos |
| **Raster** | Engraves line by line, like a printer | Photos, or a layer as it looks on the screen |

A layer can have several jobs, for example a fill and then a cut. They run from top to bottom of the
list. The layers run in the order of the *Layers* panel, starting with the topmost one. Hidden
layers and hidden objects are never exported, nor are objects without any fill or stroke: a message
names those that a cut or contour job leaves out. A sublayer is a layer of its own, with its own jobs.

## The guide

### Settings: describe your machine

![Settings window, Machine tab, with the values of a Sculpfun S10](docs/images/settings.png)

Every field has a tooltip that explains it. The version of Ink/Burn is shown at the bottom. The *Machine* tab is saved under the **manufacturer** and
the **model**: pick them again later to get the values back. The *Preferences* tab stays on
the computer, whatever the machine.

The most useful fields:

- **Max laser power** and **Max feed rate**: no job can go beyond them.
- **Acceleration**: the lowest of `$120` and `$121`. Without it, the engraved lines have no
  [overscan](#words-used-here) and the duration is only a minimum.
- **Work area**: lets the export warn you when the head would go too far.
- **Air assist command**: `M7`, `M8` or none. The Sculpfun S10 uses `M7`.
- **Laser mode ($32=1)**: must match the machine. With it, the beam is off during fast moves.

<details>
<summary>The other fields</summary>

- **Default kerf**: width burnt by the beam, for materials that have no value of their own.
- **Write curves as arcs (G2/G3)**: smoother curves and smaller files for cut and contour jobs, within
  0.03 mm of the drawing.
- **Scan offsets**: realign the lines engraved in opposite directions. The *Scan Offset Test* below
  measures them. They are written `speed:gap`, separated by `;`, for example `3000:0.05; 6000:0.1`.
  Values are interpolated between two speeds, and the last one is kept above. Use a negative gap if
  the correction goes the wrong way.
- **Start G-code** and **End G-code**: your own lines, run before the first job and after the return
  to the start point. They are not checked, nor counted in the size and duration.
  After the start lines, Ink/Burn goes back to `G17`, `G21`, `G90`, `G94` and `G54`, so another
  coordinate system chosen there (`G55` to `G59`) is not used by the jobs.
- **Travel speed**: the `$110` value, only used to estimate the duration.
- **Laser module: optical power**: only used to compare lasers in watts in the material library.
- **Gradient step**: shortest distance between two power changes in a gradient.
- **Skip gaps longer than**: longer blanks in an engraved line are crossed at full speed, beam off.
- **Enable path order optimization** and **Enable path direction optimization**: shorten the moves
  between the shapes.
- **Messages shown**: *Critical* hides the warnings and the report of the export.
- **Auto-open file after export**: opens the `.nc` file with the program associated with it.

GRBL only accepts `M7` when its firmware was built with `ENABLE_M7`.

</details>

### Configure Layer & Job: say what to do

![Window with the layers on the left, the jobs of the layer on the right and the parameters of a fill job below](docs/images/configure-fill.png)

Select a layer on the left, then add jobs with **+ Cut**, **+ Contour**, **+ Fill** or **+ Raster**.
Hover a parameter to read what it does.

- **Powers** are in percent of the maximum of your machine. The S value sent to it is shown beside.
- **Active**: uncheck a job to skip it without deleting it.
- **Duplicate** and **Copy to layers…** save you from typing the same settings twice.
- **Layer material**: choose a material, and every job of the layer takes the settings saved for it.
  To save your own, type a name, set the jobs and press *Save*. A comment can note the supplier or
  the result.
- Values that the machine cannot reach are listed in red at the bottom.

Settings supplied for the Sculpfun S10 (10 W) are a starting point: test them at low power first.
They are only offered when that machine is chosen in *Settings*.

Three settings, under the layers, concern the whole drawing:

- **Start point**: the point of the page or of the drawing that you will place under the head. From the
  corner of the drawing, a message tells how much room to leave on the left and below.
- **Engrave all layers before cutting**: parts no longer move while they are engraved.
- **Set as default**: uses these two choices for the drawings that have none.

Everything is saved in the drawing itself, so the file can be exported again months later.

### Options of each job

<details>
<summary><b>Cut</b>: exact sizes, tabs, shared lines</summary>

![Parameters of a cut job](docs/images/configure-cut.png)

- **Kerf compensation**: the beam burns a thin width, the *kerf*. Ink/Burn moves the cut by half of
  it, so that parts and holes keep the size you drew. Open paths stay on the line, and so do
  shapes too small to shrink, with a warning.
  A slot narrower than the kerf cannot be cut: a message names the object.
- **Offset**: extra distance. Positive makes parts larger and holes smaller.
- **Tabs per contour**: small uncut bridges that keep the parts in the sheet. **Tab width** is what
  remains in the material. Small contours get fewer tabs, or none.
- **Cut shared lines once**: a line drawn twice, or common to two parts, is cut a single time. With
  the kerf compensation, leave exactly one kerf between the parts: both cuts then become one.
- Holes are always cut before the outline around them.

</details>

<details>
<summary><b>Contour</b>: marking on the line</summary>

- No kerf, offset or tabs: the beam follows the drawing exactly.
- It has its own settings in each material, and runs with the engravings when *Engrave all layers
  before cutting* is on.

</details>

<details>
<summary><b>Fill</b>: colors, gradients, hatching</summary>

- **The color sets the power**: black gives the maximum, white the minimum, grays and gradients
  are in between. Shapes without fill are not engraved, nor are white ones unless *Power min* is
  above 0. The transparent part of a gradient is never engraved.
- **Hatch angle**, **Line spacing** and **Alternate direction** set the lines.
- **Cross-hatch**: each pass is engraved a second time at 90°, which hides the lines. The
  material burns twice: lower the power or raise the speed.
- **Sweep**: fills each shape separately, or the whole layer at once. At once, each line crosses all
  the shapes. Where they overlap, the one on top wins, as on the screen. A shape thinner than the
  line spacing can be missed.

Choose the **whole layer** for texts and small shapes side by side. Keep **each shape separately**
when a few shapes are more than about 1 cm apart from left to right. Estimated times, with lines every
0.125 mm at 0° and an acceleration of 1000 mm/s²:

| Drawing | Speed | Each shape | Whole layer |
| --- | --- | --- | --- |
| Word of 10 letters, 14 mm font | 3000 mm/min | 2 min 53 s | 2 min 00 s |
| Same word | 6000 mm/min | 4 min 13 s | 1 min 20 s |
| Two 10 mm squares, 5 mm apart | 3000 mm/min | 50 s | 50 s |
| Two 10 mm squares, 20 cm apart | 3000 mm/min | 57 s | 3 min 28 s |

</details>

<details>
<summary><b>Raster</b>: photos and whole layers</summary>

![Parameters of a raster job](docs/images/configure-raster.png)

- **Engrave**: the images only, or the whole layer as you see it, with its texts, strokes, effects,
  clips and masks. Anything outside the page is left out.
- **Rendering**: grayscale changes the power; dithering draws the grays with dots, for materials
  that do not render grays well; black and white has no grays at all.
- **Resolution**: 254 DPI is one line every 0.1 mm.
- **Invert** engraves the light parts. **Gamma** above 1 lightens the mid-tones.
- Transparent areas are never engraved; white ones are when *Power min* is above 0. A linked image that is missing is named in a message.

</details>

Clips and masks only apply to a raster job of the whole layer. With the other jobs, the object is
engraved in full and a message names it.

### Export G-code

*Extensions > Ink/Burn > Export G-code* writes the `.nc` file next to the drawing, which must have been
saved once. The export never changes your drawing: texts and clones are converted in a temporary copy.

A message then gives the size, the moves of the head and the estimated duration. It warns you
when the head would leave the work area, overscan included. Very dense images can take longer than
estimated, because of the connection to the machine.

You can also use *File > Save a Copy* or *File > Export*, with the format
`Ink/Burn : G-code GRBL (.nc)`, to choose the name and the folder.

> In the *Export* window, the **Drawing** and **Selection** modes crop the page, so a start point set
> on the page moves with it. Use the **Page** mode or *Save a Copy* to keep it in place. The
> **Page** mode leaves out the objects entirely outside the page.

### Material tests: find good settings

These commands add a test pattern to your drawing, in ordinary layers. Export it, then run it on a
scrap. When a material is chosen, the test starts from its settings.

![The three patterns: grid of squares, strips for the kerf, and blocks of lines for the scan offsets](docs/images/test-patterns.png)

**Power / Speed Test Grid** engraves or cuts a table of squares, each with its own power and speed. The
passes or the line spacing can vary too. Choose the best square, open *Configure Layer & Job*,
select its layer and press *Save* next to the material.

![Window of the power and speed grid](docs/images/test-grid-window.png)

**Kerf Test** measures the width burnt by the beam:

1. Cut the pattern, leave the strips in the opening and push them all to one side.
2. Measure the gap that remains with a caliper.
3. Divide it by the number of strips plus one. For example, 1.65 mm with 10 strips: 1.65 / 11 =
   0.15 mm.
4. Enter the result in **Kerf** of the cut job and save the material, or in **Default kerf** of
   *Settings*.

**Scan Offset Test** measures the shift between the lines engraved to the right and to the left:

1. In *Settings*, note the **Scan offsets**, then **empty the field**: they would hide the shift. The
   **Acceleration** must be known.
2. Engrave the pattern. For each speed, measure the gap between the ends of both groups of lines.
3. Enter the results in **Scan offsets**, for example `1000:0.02; 3500:0.06; 6000:0.1`.
4. Engrave the test again: the ends must be aligned. If the gap is larger, change the signs.

### Material Library: compare and edit

![Table of the materials with the settings of each job](docs/images/library.png)

One table shows the settings of every material on every machine. Edit the cells in place; an empty
cell means *unknown*. **Copy** gives a material to another machine with the same
percentage of power: test it before use, because two lasers do not burn alike. The *Machines* tab
edits the machines; pick yours again in *Settings* to load the changes.

## Common questions

**Nothing is engraved.** Check that the layer is visible and has an active job. For a fill, the shapes
need a fill color that is not white. For a raster job without image, set *Engrave* to the whole layer.

**The head leaves the work area.** The head goes a little past the shapes to keep a steady speed:
move the drawing away from the edge, or lower the speed.

**The edges of an engraving are jagged.** Run the *Scan Offset Test*, or uncheck *Alternate direction*.

**I do not see the message of the export.** It can be behind the program that opens the file. Uncheck
*Auto-open file after export* in *Settings*, *Preferences* tab. The *Critical* level hides it too.

**My parts are too small or too large.** Run the *Kerf Test*, and check *Kerf compensation*.

## Words used here

- **SVG**: the file format of Inkscape drawings.
- **G-code**: list of moves and commands followed by the machine. The file ends with `.nc`.
- **GRBL**: the program inside many small lasers, which reads the G-code.
- **S value**: power sent to the laser. `$30` gives the value of full power, often 1000.
- **M3 / M4**: constant power, or power that drops when the head slows down.
- **Kerf**: width of material burnt by the beam.
- **Overscan**: extra move at both ends of an engraved line, beam off, to keep a steady speed.
- **Pass**: one run of a job. Several passes cut deeper.

## For the curious and for developers

<details>
<summary>What is in the G-code</summary>

- Millimetres and absolute positions, whatever the units of the document.
- Comments name the layers, jobs and shapes, in plain ASCII. `!`, `~` and `?` are removed from them, with
  a message: GRBL runs these characters even inside a comment, and `!` pauses the job.
- Powers and speeds never exceed the limits of the machine.
- Repeated words are left out, aligned moves are merged and blank margins are skipped.
- The laser and the air are always off at the end.
- The overscan is speed² / (2 × acceleration).
- The estimate follows the GRBL planner: acceleration, corners and look-ahead.

</details>

<details>
<summary>Where the settings are kept</summary>

Jobs are JSON texts in attributes of the layers, and the settings of the drawing are attributes of
`<svg>`:

```xml
<svg data-inkburn-version="1.7" data-inkburn-origin="page_corner" data-inkburn-cut-last="false">
  <g inkscape:groupmode="layer" inkscape:label="My layer" data-material="MDF 3 mm"
     data-job-0='{"type": "cut", "active": true, "speed": 800, ...}'
     data-job-1='{"type": "fill", "active": true, ...}'>
```

`data-inkburn-origin` is `page_corner`, `page_center`, `drawing_corner` or `drawing_center`.

`data-inkburn-version` is the version of Ink/Burn that wrote the jobs, so that later versions can
convert them if their format changes. It is written by *Save & Close*, and by the material tests in a
drawing that has no job yet. Drawings without it come from version 1.5 or an earlier one.

The settings are in `inkburn.ini` and the materials in `materials.json`, both in the folder of the
extension. See [INSTALL.md](INSTALL.md#update) before you replace this folder.

</details>

<details>
<summary>Run the tests</summary>

```bash
pip install inkex pillow numpy pytest babel
python -m pytest tests -q
```

Some tests of the kerf compensation run Inkscape. They are skipped when it is not installed.

The tests of the windows need GTK, so they run with the Python of Inkscape (Windows example):

```bash
"C:/Program Files/Inkscape/bin/python.exe" tests/run_dialogs.py
```

</details>

<details>
<summary>Translate Ink/Burn</summary>

English is shown when a translation is missing. The G-code, the saved files and what the material
tests add to the drawing are always in English. To add German (`de`), for example:

```bash
pip install babel                        # once, only to translate
python tools/translations.py de          # creates locale/de/LC_MESSAGES/inkburn.po
```

1. Fill each `msgstr` of the `.po` file with a text editor or [Poedit](https://poedit.net). Keep
   the fields in braces, such as `{entry}`, as they are.
2. Run `python tools/translations.py` again. It adds the new texts, drops the old ones and compiles
   the `.mo` file read by Inkscape.
3. Restart Inkscape, and commit the `.pot`, `.po` and `.mo` files.

</details>

<details>
<summary>Publish a version</summary>

First change `VERSION` in `constants.py` and the version at the end of this file, then commit: this
number is saved in the drawings.

GitHub runs the tests on each change. A tag also builds `InkBurn.zip` and publishes it in a release:

```bash
git tag v1.7
git push origin v1.7
```

The files left out of the zip are listed in `.gitattributes`.

</details>

The folder `examples/` holds a small drawing with its G-code.

## Contributing

Ideas, bug reports and pull requests are welcome on
[GitHub](https://github.com/lgiuliani/InkBurn). For a bug, please attach the drawing and the name of
your machine.

Questions: [l_giuliani@hotmail.com](mailto:l_giuliani@hotmail.com)

Ink/Burn is free. If it helps you and you want to support its development, you can do it on
[Patreon](https://www.patreon.com/LaurentGiuliani). Thank you!

## Thanks and license

Thank you to the [Ink/Stitch](https://inkstitch.org) team for the inspiration, and to those of
[Inkscape](https://inkscape.org), [GRBL](https://github.com/gnea/grbl) and
[LaserGRBL](https://lasergrbl.com).

Copyright (C) 2025-2026 Laurent Giuliani. Ink/Burn is free software under the [GPL v3](LICENSE)
license.

---

**Version**: 1.7 ([changes](CHANGELOG.md))
