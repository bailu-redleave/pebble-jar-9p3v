---
name: bio-sample-error-plotter
description: >-
  Aggregate technical replicates to independent biological units, handle paired
  complete-case filtering, compute linear or log10-scale means and SD/SEM/95% CI
  error bars, and generate Nature/STAR Methods compliant editable SVG/PNG plots
  with English figure captions. Use when plotting quantitative biological
  experiment tables from raw.csv and design.json. Do not perform extra p-value
  hypothesis tests or treat technical replicates as independent n.
---

# Biological Sample Count & Error-Bar Plotter (`bio-sample-error-plotter`)

Deterministic biological replicate aggregation, statistical error-bar figure builder, and English caption generator compliant with Nature Portfolio Reporting Summary & Cell Press STAR Methods.

## Entry Point & CLI Contract

Run the bundled script directly (Python 3.9+, offline, stdlib + `numpy`, `pandas`, `scipy`, `matplotlib`):

```bash
python3 -X utf8 make_plot.py <raw.csv> <design.json> <output_dir>
```

Outputs written to `<output_dir>`:
- `figure.svg` — editable vector figure (`svg.fonttype = 'none'`, Arial 6–8 pt, exact `width_cm`, height `<= 8 cm`, required `gid` prefixes `pts`, `mean`, `err`, `pair`).
- `figure.png` — 600 dpi raster figure.
- `caption.txt` — unambiguous English caption specifying center metric, unique error-bar definition, biological unit `n` (`unit_name`), technical replicate aggregation, and paired exclusion rules.

## Statistical & Visual Rules

1. **Biological-Unit-First Aggregation**: Cleans BOM, group whitespace, and missing values (`""`, `NA`, `nan`); filters strictly to `design["groups"]`; averages technical replicates per `(group, unit)` before computing `n`, means, and error bars.
2. **Paired Complete-Case Filtering**: When `paired == true`, excludes any biological unit missing data in any target group so every group has identical `n` and every connecting line (`gid='pair-...'`) links exact unit coordinates across adjacent groups.
3. **Linear vs. Log10 Scale**: For `scale == "log"`, transforms raw values with `log10` before technical-replicate averaging and SD / SEM / t-distribution 95% CI (`df = n - 1`) calculation, then back-transforms to original units (geometric mean + asymmetric error bars on a log y-axis).
4. **Typography & Zero-Overlap Layout**: Exact `width_cm` (no tight-bbox distortion), height `<= 8 cm`, Arial 6–8 pt, automatic group-label wrapping/rotation on narrow 5.5–7 cm plots, generous top headroom for `n = X` annotations, and `gid` prefixes `pts-*`, `mean-*`, `err-*`, `pair-*`.

## Verification

```bash
python3 -B -m unittest discover -s tests -v
```
