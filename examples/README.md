# InkBurn Examples

This directory contains example files demonstrating the InkBurn V1 extension features.

## Files

### `example.svg`
Demo SVG showcasing multi-job layers:

- **Layer 1 - Cut Example**: Single cut job with rectangle and circle
- **Layer 2 - Cut and Fill**: Two jobs on one layer — cut contour + fill hatch (45°, 0.5mm spacing)
- **Layer 3 - With Inactive Job**: Active cut job (2 passes, 0.1mm offset: the contour grows by 0.1mm) + inactive fill job (won't export)
- **Layer 4 - Hidden**: Hidden layer (skipped during export)

### `expected_output.nc`
Reference G-code output generated from `example.svg`, demonstrating:

- Spec-compliant header (document name, ISO timestamp)
- Layer/job/shape comments
- Multi-pass execution
- Hatch fill lines with alternating direction
- Hidden layer exclusion
- Power/speed per job
- M3/M4 laser mode selection

## Usage

1. Open `example.svg` in Inkscape
2. Go to `Extensions > Ink/Burn > Configure Layer & Job`
3. View the configured jobs for each layer
4. Export via `Extensions > Ink/Burn > Export G-code`
5. Compare output with `expected_output.nc`

