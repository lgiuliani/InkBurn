# InkBurn Examples

This directory contains example files showing what Ink/Burn does.

## Files

### `example.svg`
Demo SVG showcasing multi-job layers:

- **Layer 1 - Cut Example**: Single cut job with rectangle and circle
- **Layer 2 - Fill and Cut**: Two jobs on one layer — fill hatch (45°, 0.5mm spacing), then cut. The gray
  rectangle is engraved at half the power of the black ellipse
- **Layer 3 - With Inactive Job**: Active cut job (2 passes, 0.1mm offset: the contour grows by 0.1mm) + inactive fill job (won't export)
- **Layer 4 - Hidden**: Hidden layer (skipped during export)

### `expected_output.nc` and `example.nc`
G-code exported from `example.svg` with the Sculpfun S10 settings (both files are the same), showing:

- Spec-compliant header (document name, ISO timestamp)
- Layer/job/shape comments
- Multi-pass execution
- Hatch fill lines with alternating direction, overscan and a power set by the color
- Hidden layer exclusion
- Power/speed per job
- M3/M4 laser mode selection

## Usage

1. Open `example.svg` in Inkscape
2. Go to `Extensions > Ink/Burn > Configure Layer & Job`
3. View the configured jobs for each layer
4. Export via `Extensions > Ink/Burn > Export G-code`
5. Compare the result with `expected_output.nc`: only the date changes, unless your settings differ

