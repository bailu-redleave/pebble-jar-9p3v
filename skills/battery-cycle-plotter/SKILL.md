---
name: battery-cycle-plotter
description: >-
  Parse heterogeneous battery cycler CSV records (Neware, Landt, Arbin, Biologic)
  and generate Nature-formatted editable SVG charge/discharge voltage profiles
  and cycling performance (capacity retention and Coulombic efficiency) figures.
  Use when plotting galvanostatic charge/discharge curves and cycling metrics
  from raw cycler tables and JSON configuration. Do not fabricate missing cycle
  data or override configured retention/CE definitions.
---

# Battery Charge/Discharge & Cycling Performance Plotter (`battery-cycle-plotter`)

Deterministic, multi-instrument battery cycler parser and Nature-style editable SVG plotter.

## Entry Point & CLI Contract

Run the bundled script directly (Python 3.9+, offline, stdlib + `numpy`, `pandas`, `matplotlib`):

```bash
python3 -X utf8 plot_cycles.py <data.csv> <request.json> <output_dir>
```

Outputs written to `<output_dir>`:
- `figure.svg` — editable vector figure (`svg.fonttype = 'none'`, Arial, 5–7 pt text, exact `width_cm`, linear axes, required `gid`s).
- `figure.png` — 600 dpi raster preview.

## Processing Rules

1. **Multi-Instrument Schema & Unit Detection**: Auto-detects cycle column (`Cycle ID`, `Cycle_Index`, `cycle number`, `Cycle`, `循环号`), optional Step Type (`CC_Chg`/`CV_Chg`/`CC_DChg`/`Rest`, `Charge`/`Discharge`/`Rest`, `恒流充电`/`恒流放电`/`静置`; falls back to current sign when absent), voltage (`V`/`mV`), current (`A`/`mA`/`uA`), and single or dual capacity columns (`mAh`/`Ah`/`mA.h`).
2. **Rest Exclusion & CC+CV Stitching**: Strictly removes rest/OCV segments; stitches split charge or discharge sub-steps (e.g., `CC_Chg` + `CV_Chg`) monotonically from 0 mAh without double-counting already-cumulative dual columns; converts to specific capacity (`mAh g⁻¹`) using `active_mass` and `active_mass_unit` (`mg` or `g`).
3. **Config-Driven Metrics & Missing Data Integrity**: Computes capacity retention (`retention_of` relative to `retention_base_cycle`) and Coulombic efficiency (`discharge/charge` or `charge/discharge`) strictly on cycles where required half-cycles exist; omits missing cycles or incomplete half-cycles rather than interpolating or fabricating points; skips requested `cycles` absent from the CSV without leaving orphan labels.
4. **Nature Typography & `gid` Contract**: Preserves exact canvas width (`8.3` or `17.1` cm without tight-bbox distortion), uses high-contrast distinct colors per cycle, places legends above axes to prevent curve/text collisions, auto-pads axis limits so every point is visible, and assigns `chg-<n>`, `dchg-<n>`, `cyclabel-<n>`, `retention`, and `ce` `gid`s.

## Verification

Run offline unit & multi-instrument synthetic tests:

```bash
python3 -B -m unittest discover -s tests -v
```
