# XRD Figure Self-Audit & Surgical Repair (`xrd-figure-auditor`)

Deterministic self-audit and surgical repair engine for two-panel XRD publication figures (`figure.svg`, `figure.png`, `data.json`).

## Usage

```bash
python -X utf8 fix_figure.py <figure_package_dir> <output_dir>
```

## Outputs

- `figure.svg`: Surgically repaired SVG with unchanged canvas size, element IDs, curve paths, and card stick coordinates.
- `figure.png`: Re-exported 600 dpi PNG with exact DPI metadata matching `data.json["width_cm"]`.
- `issues.json`: Exact list of detected and repaired issues (`[{"element", "problem", "fix"}]`).

## Offline Tests

```bash
python -B -m unittest discover -s tests -v
```
