# Performance audit

Measures of version 1.6 at commit `4e3b9e2`, made before any optimization. The code of the extension
was not changed. All the figures come from `tools/benchmark.py`, except those marked as estimates.

## How it was measured

```bash
python tools/benchmark.py --list
python tools/benchmark.py --repeat 3 --json before.json contours-1000 fill
python tools/benchmark.py --profile vertices
```

- The drawings are generated with a fixed seed. Each export runs in its own process, one at a time,
  from the loading of the SVG to the complete G-code file, with the real Inkscape.
- Median of 3 runs for `contours-1000`, `contours-1000-kerf`, `contours-5000`, `jobs-*`, `vertices`,
  `fill` and `raster-1000-*`. One run for the others.
- Computer: Linux x86_64, 4 processors, 8 GB of memory, Python 3.14.10, inkex 1.4.0, NumPy 2.5.5,
  Inkscape 1.4.4. Windows was not measured.
- *Python* and *Inkscape* are the highest memory of each process. *Segments* and *Points* are what the
  jobs give to the G-code writer.
- The *digest* leaves out the date. An optimization that keeps it did not change the G-code. It can
  differ with another version of Inkscape or of Python.

## Results

| Scenario | Total (s) | Python (MB) | Inkscape (MB) | Segments | Points | G-code (MB) | Digest |
| --- | --- | --- | --- | --- | --- | --- | --- |
| contours-1000 | 4.8 | 66 | 117 | 1000 | 21600 | 0.3 | `026d0904ef15ce52` |
| contours-5000 | 20.0 | 94 | 178 | 5000 | 107968 | 1.5 | `d9d3fbdc6bf0348d` |
| contours-10000 | 38.8 | 130 | 254 | 10000 | 216078 | 3.0 | `399dccef47256860` |
| contours-1000-kerf | 22.4 | 79 | 153 | 1000 | 22178 | 0.3 | `11c6b45029b8fb0e` |
| contours-5000-kerf | 95.6 | 147 | 178 | 5000 | 111293 | 1.5 | `c329e1714ccf1456` |
| contours-10000-kerf | 190.5 | 225 | 256 | 10000 | 222922 | 3.0 | `ad7de363f3e12974` |
| jobs-3 | 6.1 | 67 | 117 | 3000 | 64800 | 0.9 | `1ebad6e137ddc79e` |
| jobs-3-kerf | 58.5 | 107 | 153 | 3000 | 66534 | 0.9 | `984801748de6c8ef` |
| jobs-tabs-merge | 6.0 | 75 | 117 | 2000 | 51200 | 0.7 | `b84b8656f4d6adf3` |
| vertices | 34.5 | 167 | 247 | 20 | 400020 | 0.3 | `87f409197fb041ee` |
| fill | 11.4 | 155 | 117 | 59845 | 239380 | 3.9 | `0821c81940d7702f` |
| raster-1000-dither | 13.6 | 350 | 115 | 1000 | 764616 | 6.7 | `5e9bcc6076916209` |
| raster-1000-photo | 16.7 | 415 | 115 | 1000 | 956295 | 9.3 | `7dbfdff340de0896` |
| raster-2000-dither | 53.4 | 1193 | 244 | 2000 | 3052926 | 28.2 | `ec65d7a01169bea1` |
| raster-2000-photo | 67.0 | 1471 | 243 | 2000 | 3818658 | 39.1 | `c60c1e134167f85b` |
| raster-4000-dither | 218.1 | 4583 | 792 | 4000 | 12202606 | 116.2 | `c1b12b8cc03284d4` |
| raster-4000-photo | failed: more than 3000 MB | | | | | | |

`raster-4000-dither` also failed with the default limit of 3000 MB. The line above was measured with
`--memory 5500`. `raster-4000-photo` was not tried with more than 3000 MB; from the 2000 x 2000 image,
about 270 s and 5.9 GB are expected (estimate).

## Time in each step, in seconds

A step does not include the others. *SVG* groups the listing of the shapes, their styles and their
paths. *Kerf* is the offset with Inkscape and its checks. *Moves* writes the G-code.

| Scenario | Kerf | Flatten | SVG | Nesting | Order | Scan lines | Overscan | Moves | Simplify | Estimate | To paths | Rest |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| contours-1000 | - | 1.8 | 1.7 | 0.3 | 0.1 | - | - | 0.2 | - | 0.1 | 0.6 | 0.1 |
| contours-5000 | - | 8.3 | 7.2 | 1.4 | 0.4 | - | - | 0.7 | 0.2 | 0.2 | 1.3 | 0.3 |
| contours-10000 | - | 16.4 | 13.8 | 2.7 | 0.7 | - | - | 1.4 | 0.4 | 0.5 | 1.9 | 1.0 |
| contours-1000-kerf | 15.0 | 3.7 | 1.6 | 0.6 | 0.1 | - | - | 0.1 | - | - | 0.7 | 0.6 |
| contours-5000-kerf | 63.1 | 16.8 | 6.9 | 2.7 | 0.4 | - | - | 0.7 | 0.2 | 0.3 | 1.2 | 3.5 |
| contours-10000-kerf | 125.2 | 33.8 | 13.9 | 5.6 | 0.8 | - | - | 1.4 | 0.4 | 0.5 | 1.9 | 7.1 |
| jobs-3 | - | 1.6 | 2.2 | 0.8 | 0.1 | - | - | 0.4 | 0.1 | 0.1 | 0.6 | 0.1 |
| jobs-3-kerf | 40.5 | 10.4 | 2.6 | 1.6 | 0.1 | - | - | 0.4 | 0.1 | 0.1 | 0.6 | 1.9 |
| jobs-tabs-merge | - | 1.7 | 1.9 | 0.5 | 0.1 | - | - | 0.4 | 0.1 | 0.1 | 0.6 | 0.5 |
| vertices | - | 16.4 | 5.1 | 3.8 | 0.2 | - | - | 0.1 | 6.4 | - | 2.5 | - |
| fill | - | 1.7 | 1.0 | - | 3.0 | - | 1.1 | 1.9 | 0.1 | 0.6 | 0.6 | 1.4 |
| raster-1000-dither | - | - | - | - | - | 4.1 | 2.4 | 4.4 | 0.2 | 1.7 | 0.5 | 0.4 |
| raster-1000-photo | - | - | - | - | - | 4.9 | 3.1 | 5.5 | 0.2 | 2.1 | 0.5 | 0.4 |
| raster-2000-dither | - | - | - | - | - | 16.4 | 10.1 | 17.7 | 0.6 | 6.6 | 0.6 | 1.3 |
| raster-2000-photo | - | - | - | - | - | 20.7 | 12.6 | 22.4 | 0.8 | 8.3 | 0.6 | 1.7 |
| raster-4000-dither | - | - | - | - | - | 65.9 | 43.1 | 73.2 | 2.5 | 26.6 | 1.0 | 5.8 |

## Bottlenecks

1. **Images: memory, then time.** `_raster_segments` returns every line of the image, and each point is
   a `Vector2d`. `_adjust_scan_lines` then makes a second list. That is about 375 bytes for each point
   of `raster-4000-dither`. The time grows with the number of dots: 16 times more dots, 16 times
   longer. It is spent in Python loops over the dots, in `power_at`, `_power_runs`, `apply_to_point`,
   `move_to` and `_track`.
2. **Flattening of the curves.** 37 to 48 % of a cut without kerf compensation.
   `inkex.bezier.cspsubdiv` creates several `Vector2d` for each test: 1.4 million for 1000 contours.
3. **Kerf compensation.** Two thirds of the export. For 1000 contours, four runs of Inkscape in parallel
   take 3 s each, but `_drop_remnants` uses 9.6 s of processor, nearly all to flatten 500 holes with a
   tolerance of 0.001 mm. Threads do not share this work: Python runs one at a time.
4. **The same work for each job.** Three identical cuts take 6.1 s without compensation, thanks to the
   cache of the extractor, but 58.5 s with it, against 22.4 s for one: `compensate_cuts` extracts,
   nests and offsets the layer again for each job.
5. **SVG read several times.** `iter_visible_shapes` goes through the layer 3 times for one job and 5
   times for three. Each visit parses the style of the object and of its parents again. About a third
   of `contours-10000`.
6. **Contours with many vertices.** `simplify_polyline` checks up to 64 previous vertices for each one:
   6 million calls of `_deviation` for 400 000 vertices. Straight moves also go through the
   subdivision of curves, which can only keep them.
7. **Fine fills.** The order of the 59 845 lines takes 27 % of the export, in the search of the nearest
   point.

Not a problem here:

- **Nesting**: 0.3, 1.4 and 2.7 s for 1000, 5000 and 10 000 contours. It is computed twice with the kerf
  compensation, before and after the offset. Drawings where many contours surround each other cost
  more.
- **Order of the contours**: about 1 % of a cut. The k-d tree does its work.
- **Growth**: no step grows faster than the number of contours, up to 10 000 of them.

## Recommendations

In this order. The gains are estimates, to be measured again after each change.

| # | Change | Where | Expected gain | Risk |
| --- | --- | --- | --- | --- |
| 1 | Subdivide the curves with plain numbers instead of `Vector2d`; skip straight moves | `geometry/extractor.py` | Cuts about 35 % shorter, kerf compensation about half | Low |
| 2 | Produce, adjust and write the lines of an image one at a time | `raster/processor.py`, `export_layers.py`, `gcode/generator.py` | Memory no longer grows with the number of lines | Medium: several passes need the lines again |
| 3 | Compute the power and the runs of a line with NumPy, and place the points from the ends of the line | `raster/processor.py`, `geometry/scanning.py` | Most of *Scan lines* and *Overscan*, half of the time of an image | Medium: roundings must stay the same |
| 4 | Offset only once the jobs of a layer that have the same distance and options | `export_prepare.py` | Three identical cuts: from 58 s to about 25 s | Low |
| 5 | List the shapes of a layer once per export, with their visibility and paint | `svg_layers.py`, `export_layers.py` | About 20 % of a cut without compensation | Low |
| 6 | Work on plain numbers in `move_to`, `_track` and `TimeEstimator` | `gcode/` | Part of *Moves* and *Estimate* | Medium: the heart of the output |
| 7 | Measure the deviation of a group of vertices with NumPy | `geometry/simplify.py` | Most of *Simplify* for dense contours | Low |
| 8 | Lighter search of the nearest line | `geometry/nearest.py` | Part of *Order* for fine fills | Medium: equal distances must keep their order |

A prototype of the first change, kept out of the project, was compared with inkex. For `vertices`, it
takes 2.0 s instead of 15.9 s and gives exactly the same points. For `contours-1000`, it takes 0.2 s
(1.8 s in the export) and gives the same number of points, at most 2e-16 mm apart.

NumPy suits images and long contours. It would not help short contours: creating small arrays costs
more than the calculation.

## After the changes

### Images (recommendations 2 and 3)

The S value of a dot only depends on its gray level and on its visibility: a table replaces the
calculation of each dot. The lines are computed while the G-code is written, instead of being kept.

| Scenario | Before (s) | After (s) | Before (MB) | After (MB) | G-code |
| --- | --- | --- | --- | --- | --- |
| raster-1000-dither | 13.6 | 9.5 | 350 | 106 | same |
| raster-1000-photo | 16.7 | 11.8 | 415 | 107 | same |
| fill | 11.4 | 11.4 | 155 | 140 | same |
| raster-2000-dither | 53.4 | 36.8 | 1193 | 243 | same |
| raster-2000-photo | 67.0 | 46.0 | 1471 | 243 | same |
| raster-4000-dither | 218.1 | 146.2 | 4583 | 793 | same |
| raster-4000-photo | failed | 180.9 | more than 3000 | 793 | no reference |

- The memory includes the creation of the test image by the benchmark, so an export needs less.
- `tests/test_raster_reference.py` compares every coordinate and S value with a calculation dot by dot.
- Nearly all the remaining time is in the overscan, the moves and the estimate of the duration
  (recommendation 6).
