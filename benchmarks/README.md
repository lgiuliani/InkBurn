# Benchmarks

They measure the export of generated drawings: 1 000 to 10 000 contours, several jobs, images up to
4000 x 4000, contours with many vertices, fills. The drawings come from a fixed seed, so every run
measures the same work. The code of the extension is not changed.

```bash
python benchmarks/run.py --list                          # names of the drawings
python benchmarks/run.py contours_1000 raster_1000_logo  # some of them, result on the screen
python benchmarks/run.py --output result.json            # all, about 15 minutes; also writes result.md
```

The photo of 4000 x 4000 needs about 5 GB of memory. `kerf_1000` needs the `inkscape` command, and is
skipped without it. Leave the computer alone during the measure.

- **Time**: from the reading of the SVG to the end of the G-code file, median of 3 exports (1 for the
  largest photo). The start of Python and the conversion to paths by Inkscape are left out; add
  `--preprocess` to include the conversion.
- **Peak memory**: highest memory of the process, on Linux only. Python and its modules take about 50 MB.
- **Segments and points**: polylines given to the G-code generator, once per job, and their points.
- **Functions**: measured in one more export, by timers placed in memory. *Own time* leaves out the
  other functions listed. The times of threads that run together add up (`kerf_1000`).
- **`gcode_hash`** (JSON file): hash of the G-code without its date. An optimization that must not
  change the output keeps it. Compare hashes made on the same computer.

`baseline.json` and `baseline.md` hold the first measures, before any optimization. Times are only
comparable on the same computer.
