# Changelog

What changes for the user in each version of Ink/Burn. The latest version comes first.

## 1.7

Exports are much faster, and the G-code is the same as with version 1.6. Your drawings, settings and
materials still work. See [Update](INSTALL.md#update) to keep the last two.

### Faster

Time of a complete export on the same computer:

| Drawing | 1.6 | 1.7 |
| --- | --- | --- |
| 1000 contours, one cut | 4.6 s | 1.8 s |
| 10 000 contours, one cut | 49 s | 14 s |
| 1000 contours, one cut with kerf compensation | 30 s | 6.5 s |
| 1000 contours, three cuts with kerf compensation | 96 s | 17 s |
| 5000 contours, one cut with kerf compensation | 3 min 04 s | 30 s |
| 1000 contours, fine fill | 11 s | 7.4 s |
| Photo of 2000 x 2000 dots | 69 s | 32 s |

- Version 1.6 was two to three times slower than 1.5 with the kerf compensation, for the same kerf.
  Version 1.7 is faster than both.
- Large images need much less memory: about 240 MB instead of 1.5 GB for 2000 x 2000 dots. Those of
  4000 x 4000 dots, which could fill the memory of the computer, can now be engraved.

## 1.6

Your drawings, settings and materials still work. See [Update](INSTALL.md#update) to keep the last
two. The G-code of some drawings changes: make a first run at low power.

### Before you update

- **Objects that cannot be seen are no longer cut.** A shape without fill and stroke is skipped by
  the *Cut* and *Contour* jobs, and a message names it. Give it a stroke if you want to cut it.
- **Transparent areas are no longer burnt** when *Power min* is above 0, in images and in gradients.
  White areas still get this power.
- **The kerf of the Sculpfun S10 is now 0.08 mm** in the materials supplied, instead of 0.01 mm. If
  you keep your own `materials.json`, change *Default kerf* in *Settings*, or better, measure it with
  the *Kerf Test*.

### Added

- The version of Ink/Burn is shown at the bottom of the *Settings* window, and saved in the drawings.
- A message names the objects that have a part narrower than the kerf, which cannot be cut.

### Fixed: kerf compensation

- Large discs came out in many pieces.
- Holes were made larger instead of smaller in outlines that cross themselves. The same could happen
  between contours that share an edge or cross each other.
- A shape smaller than the offset could leave a small contour of the wrong size, and a hole as wide
  as the kerf left burnt specks. Both are now cut on the line, with a message.
- A contour drawn back to its start, but not closed, kept a notch in its first corner.

### Fixed: G-code

- `!` and `~` in the name of a layer could pause the machine. GRBL runs them even in a comment, so
  they are removed, as well as `?`.
- A start G-code that changes the plane, the feed rate mode or the coordinate system no longer
  disturbs the jobs.
- *Cut shared lines once* missed finely drawn lines, and its result could depend on the place on the
  page.

### Fixed: wrong values

- Impossible numbers in the settings, such as `nan` or a negative kerf, are refused with a clear
  message.
- A job with an impossible value is left out of the export, with a message, and the others run. The
  layer window lists these jobs, and saving removes them.
- An unknown start point or cut order in the drawing is replaced by the default one, with a message,
  instead of stopping the export.

## 1.5

First version with an installation zip. See the
[release page](https://github.com/lgiuliani/InkBurn/releases/tag/v1.5).
