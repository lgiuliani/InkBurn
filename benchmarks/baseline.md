| Drawing | Time (s) | Peak memory (MB) | Segments | Points | G-code lines |
| --- | ---: | ---: | ---: | ---: | ---: |
| contours_1000 | 2.56 | 59 | 1000 | 21116 | 21294 |
| contours_5000 | 12.94 | 84 | 5000 | 105256 | 105949 |
| contours_10000 | 26.07 | 116 | 10000 | 210448 | 211624 |
| jobs_4x500 | 9.22 | 70 | 13123 | 98537 | 113575 |
| raster_1000_photo | 10.41 | 361 | 1000 | 909990 | 910004 |
| raster_1000_dither | 7.25 | 280 | 1000 | 670636 | 670650 |
| raster_1000_logo | 0.24 | 54 | 655 | 3126 | 3140 |
| raster_4000_photo | 163.60 | 4978 | 4000 | 14514137 | 14514151 |
| raster_4000_logo | 3.13 | 97 | 2605 | 12426 | 12440 |
| vertices_10000 | 0.40 | 60 | 1 | 10001 | 7515 |
| vertices_100000 | 3.88 | 131 | 1 | 100001 | 25015 |
| vertices_nested | 3.85 | 79 | 10 | 100010 | 57129 |
| nesting_300_rings | 4.25 | 58 | 300 | 19500 | 19733 |
| fill_1000 | 9.45 | 198 | 96329 | 385316 | 386872 |
| fill_vertices_10000 | 1.45 | 62 | 6365 | 25460 | 25462 |
| kerf_1000 | 7.46 | 79 | 1000 | 21664 | 21337 |

### contours_1000: 1 000 contours, 1 cut job

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 1000 | 0.709 | 27% | 0.709 |
| `is_painted` | 3000 | 0.640 | 24% | 0.870 |
| `iter_visible_shapes` | 3 | 0.567 | 22% | 0.567 |
| `has_visible_fill` | 3000 | 0.230 | 9% | 0.230 |
| `PathExtractor.machine_path` | 1000 | 0.108 | 4% | 0.108 |
| `GCodeGenerator.add_job` | 1 | 0.093 | 4% | 0.144 |
| `iter_clip_owners` | 1000 | 0.070 | 3% | 0.070 |
| `_area` | 1000 | 0.050 | 2% | 0.050 |

### contours_5000: 5 000 contours, 1 cut job

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 5000 | 3.488 | 26% | 3.488 |
| `is_painted` | 15000 | 3.321 | 25% | 4.519 |
| `iter_visible_shapes` | 3 | 2.965 | 22% | 2.965 |
| `has_visible_fill` | 15000 | 1.198 | 9% | 1.198 |
| `PathExtractor.machine_path` | 5000 | 0.501 | 4% | 0.501 |
| `GCodeGenerator.add_job` | 1 | 0.479 | 4% | 0.772 |
| `iter_clip_owners` | 5000 | 0.385 | 3% | 0.385 |
| `_area` | 5000 | 0.260 | 2% | 0.260 |

### contours_10000: 10 000 contours, 1 cut job

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 10000 | 7.425 | 27% | 7.425 |
| `is_painted` | 30000 | 6.559 | 24% | 8.927 |
| `iter_visible_shapes` | 3 | 5.816 | 21% | 5.816 |
| `has_visible_fill` | 30000 | 2.368 | 9% | 2.368 |
| `PathExtractor.machine_path` | 10000 | 1.096 | 4% | 1.096 |
| `GCodeGenerator.add_job` | 1 | 0.948 | 3% | 1.513 |
| `iter_clip_owners` | 10000 | 0.692 | 3% | 0.692 |
| `_area` | 10000 | 0.505 | 2% | 0.505 |

### jobs_4x500: 4 layers of 500 contours, 8 jobs (4 cut, 3 contour, 1 fill), cuts last

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 3500 | 2.081 | 21% | 2.081 |
| `iter_visible_shapes` | 20 | 2.042 | 20% | 2.042 |
| `is_painted` | 9500 | 1.661 | 17% | 2.756 |
| `has_visible_fill` | 10000 | 1.213 | 12% | 1.213 |
| `GCodeGenerator.add_job` | 8 | 0.588 | 6% | 0.867 |
| `PathExtractor.machine_path` | 3500 | 0.331 | 3% | 0.331 |
| `ExportGCode._origin` | 1 | 0.323 | 3% | 1.204 |
| `NearestPoints.nearest` | 13123 | 0.203 | 2% | 0.203 |

### raster_1000_photo: 1000 x 1000 photo, gray levels

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `GCodeGenerator.add_job` | 1 | 3.778 | 38% | 5.195 |
| `RasterProcessor._scan_lines` | 1 | 2.842 | 28% | 2.907 |
| `adjust_scan_line` | 1000 | 1.874 | 19% | 1.874 |
| `TimeEstimator._plan` | 227 | 1.341 | 13% | 1.341 |
| `simplify_polyline` | 1000 | 0.076 | 1% | 0.076 |
| `_power_runs` | 1000 | 0.065 | 1% | 0.065 |
| `open_bitmap` | 1 | 0.012 | 0% | 0.012 |
| `ExportGCode._adjust_scan_lines` | 1 | 0.005 | 0% | 1.879 |

### raster_1000_dither: 1000 x 1000 photo, dithered

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `GCodeGenerator.add_job` | 1 | 4.104 | 40% | 6.034 |
| `RasterProcessor._scan_lines` | 1 | 2.203 | 21% | 2.264 |
| `adjust_scan_line` | 1000 | 1.967 | 19% | 1.967 |
| `TimeEstimator._plan` | 168 | 1.827 | 18% | 1.827 |
| `simplify_polyline` | 1000 | 0.107 | 1% | 0.107 |
| `_power_runs` | 1000 | 0.061 | 1% | 0.061 |
| `open_bitmap` | 1 | 0.013 | 0% | 0.013 |
| `ExportGCode._adjust_scan_lines` | 1 | 0.008 | 0% | 1.975 |

### raster_1000_logo: 1000 x 1000 black and white logo

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `RasterProcessor._scan_lines` | 1 | 0.287 | 70% | 0.354 |
| `_power_runs` | 1000 | 0.067 | 16% | 0.067 |
| `GCodeGenerator.add_job` | 1 | 0.018 | 4% | 0.019 |
| `adjust_scan_line` | 655 | 0.016 | 4% | 0.016 |
| `open_bitmap` | 1 | 0.008 | 2% | 0.008 |
| `TimeEstimator._plan` | 4 | 0.007 | 2% | 0.007 |
| `ExportGCode._adjust_scan_lines` | 1 | 0.002 | 0% | 0.018 |
| `ExportGCode._raster_segments` | 1 | 0.002 | 0% | 0.364 |

### raster_4000_photo: 4000 x 4000 photo, gray levels

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `GCodeGenerator.add_job` | 1 | 62.164 | 36% | 85.562 |
| `RasterProcessor._scan_lines` | 1 | 49.197 | 29% | 54.079 |
| `adjust_scan_line` | 4000 | 29.492 | 17% | 29.492 |
| `TimeEstimator._plan` | 3561 | 22.172 | 13% | 22.172 |
| `_power_runs` | 4000 | 4.882 | 3% | 4.882 |
| `simplify_polyline` | 4000 | 1.229 | 1% | 1.229 |
| `open_bitmap` | 1 | 0.154 | 0% | 0.154 |
| `ExportGCode._adjust_scan_lines` | 1 | 0.050 | 0% | 29.542 |

### raster_4000_logo: 4000 x 4000 black and white logo

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `RasterProcessor._scan_lines` | 1 | 2.410 | 77% | 2.989 |
| `_power_runs` | 4000 | 0.579 | 18% | 0.579 |
| `GCodeGenerator.add_job` | 1 | 0.050 | 2% | 0.070 |
| `adjust_scan_line` | 2605 | 0.042 | 1% | 0.042 |
| `open_bitmap` | 1 | 0.024 | 1% | 0.024 |
| `TimeEstimator._plan` | 7 | 0.018 | 1% | 0.018 |
| `ExportGCode._raster_segments` | 1 | 0.010 | 0% | 3.028 |
| `_to_grayscale` | 1 | 0.005 | 0% | 0.005 |

### vertices_10000: 1 contour of 10 000 vertices, cut

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 1 | 0.208 | 51% | 0.208 |
| `iter_visible_shapes` | 3 | 0.074 | 18% | 0.074 |
| `GCodeGenerator.add_job` | 1 | 0.039 | 10% | 0.064 |
| `PathExtractor.machine_path` | 1 | 0.026 | 6% | 0.026 |
| `TimeEstimator._plan` | 5 | 0.017 | 4% | 0.017 |
| `simplify_polyline` | 1 | 0.015 | 4% | 0.015 |
| `find_containers` | 1 | 0.015 | 4% | 0.017 |
| `rotate_closed_loop` | 1 | 0.003 | 1% | 0.003 |

### vertices_100000: 1 contour of 100 000 vertices, cut

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 1 | 2.340 | 61% | 2.340 |
| `iter_visible_shapes` | 3 | 0.733 | 19% | 0.733 |
| `PathExtractor.machine_path` | 1 | 0.325 | 8% | 0.325 |
| `simplify_polyline` | 1 | 0.221 | 6% | 0.221 |
| `GCodeGenerator.add_job` | 1 | 0.106 | 3% | 0.362 |
| `TimeEstimator._plan` | 10 | 0.036 | 1% | 0.036 |
| `rotate_closed_loop` | 1 | 0.033 | 1% | 0.033 |
| `find_containers` | 1 | 0.031 | 1% | 0.053 |

### vertices_nested: 10 nested contours of 10 000 vertices, cut

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 10 | 2.111 | 55% | 2.111 |
| `iter_visible_shapes` | 3 | 0.665 | 17% | 0.665 |
| `PathExtractor.machine_path` | 10 | 0.355 | 9% | 0.355 |
| `GCodeGenerator.add_job` | 1 | 0.235 | 6% | 0.461 |
| `simplify_polyline` | 10 | 0.146 | 4% | 0.146 |
| `_surrounds` | 12 | 0.095 | 2% | 0.095 |
| `TimeEstimator._plan` | 17 | 0.087 | 2% | 0.087 |
| `find_containers` | 1 | 0.046 | 1% | 0.164 |

### nesting_300_rings: 300 contours all nested in each other, cut

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `_surrounds` | 13937 | 2.985 | 69% | 2.985 |
| `flatten_path` | 300 | 0.407 | 9% | 0.407 |
| `iter_visible_shapes` | 3 | 0.257 | 6% | 0.257 |
| `is_painted` | 900 | 0.190 | 4% | 0.259 |
| `find_containers` | 1 | 0.089 | 2% | 3.133 |
| `GCodeGenerator.add_job` | 1 | 0.085 | 2% | 0.132 |
| `has_visible_fill` | 900 | 0.069 | 2% | 0.069 |
| `PathExtractor.machine_path` | 300 | 0.061 | 1% | 0.061 |

### fill_1000: 1 000 filled contours, lines every 0.1 mm

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `GCodeGenerator.add_job` | 1 | 1.853 | 18% | 2.584 |
| `NearestPoints.nearest` | 96329 | 1.710 | 17% | 1.710 |
| `adjust_scan_line` | 96329 | 1.312 | 13% | 1.312 |
| `NearestPoints.__init__` | 1 | 0.818 | 8% | 0.818 |
| `PathOptimizer.optimize` | 1 | 0.741 | 7% | 3.269 |
| `flatten_path` | 999 | 0.695 | 7% | 0.695 |
| `TimeEstimator._plan` | 98 | 0.655 | 6% | 0.655 |
| `generate_hatch_lines_for_polygons` | 999 | 0.545 | 5% | 0.545 |

### fill_vertices_10000: 1 filled contour of 10 000 vertices, lines every 0.1 mm

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `generate_hatch_lines_for_polygons` | 1 | 0.793 | 51% | 0.793 |
| `flatten_path` | 1 | 0.206 | 13% | 0.206 |
| `GCodeGenerator.add_job` | 1 | 0.121 | 8% | 0.166 |
| `adjust_scan_line` | 6365 | 0.085 | 5% | 0.085 |
| `NearestPoints.nearest` | 6365 | 0.084 | 5% | 0.084 |
| `iter_visible_shapes` | 2 | 0.045 | 3% | 0.045 |
| `PathOptimizer.optimize` | 1 | 0.042 | 3% | 0.168 |
| `NearestPoints.__init__` | 1 | 0.041 | 3% | 0.041 |

### kerf_1000: 1 000 contours, kerf compensation by Inkscape

| Function | Calls | Own time (s) | Share | With its calls (s) |
| --- | ---: | ---: | ---: | ---: |
| `flatten_path` | 2200 | 5.024 | 68% | 5.024 |
| `offset_paths` | 1 | 3.736 | 51% | 3.736 |
| `is_painted` | 3000 | 0.641 | 9% | 0.872 |
| `iter_visible_shapes` | 3 | 0.558 | 8% | 0.558 |
| `has_uncut_part` | 1000 | 0.301 | 4% | 0.301 |
| `has_visible_fill` | 3000 | 0.231 | 3% | 0.231 |
| `_area` | 2000 | 0.100 | 1% | 0.100 |
| `PathExtractor.machine_path` | 1000 | 0.097 | 1% | 0.097 |
