---
name: xrd-figure-auditor
description: >-
  Self-audit and surgically repair two-panel XRD publication figures (figure.svg,
  figure.png, data.json) against journal formatting and data consistency rules.
  Use when auditing or fixing templated XRD figures (peak 2theta labels, sample
  names, reference card names, chemical formula subscripts, panel labels, x-axis
  ticks, cross-panel color consistency, text collisions, canvas clipping, and
  >= 300 dpi PNG export). Do not use for unknown phase identification, Rietveld
  refinement, or arbitrary non-XRD figure redesign.
---

# XRD Figure Self-Audit & Surgical Repair (`xrd-figure-auditor`)

This Skill guides deterministic, zero-false-positive self-auditing and surgical repair of two-panel XRD figure packages (`figure.svg`, `figure.png`, `data.json`, `tools/svg2png.py`).

## Entry Point & CLI Contract

Run the bundled executable script directly (Python 3.9+, offline, stdlib + `numpy`, `scipy`, `matplotlib`, `Pillow`, `lxml`, `pymupdf`):

```bash
python3 -X utf8 fix_figure.py <figure_package_dir> <output_dir>
```

Outputs written to `<output_dir>`:
1. `figure.svg` — repaired vector figure preserving canvas dimensions, all element `id`s, all experimental curve paths (`curve-a{i}`, `curve-b{i}`), and all reference stick coordinates (`sticks-{i}`).
2. `figure.png` — re-exported from repaired `figure.svg` at 600 dpi (>= 300 dpi) with exact DPI metadata matching `data.json["width_cm"]`.
3. `issues.json` — JSON array of `{"element": "<id|figure.png>", "problem": "...", "fix": "..."}` listing only real detected defects (zero false positives).

## Audit & Repair Pipeline

1. **Data & Coordinate Calibration**
   - Load `data.json` (`width_cm`, `panels.a.x_range`, `panels.b.x_range`, 1-indexed `samples[]`).
   - Derive exact `two_theta <-> svg_x` linear mappings for panels `(a)` and `(b)` directly from the axes clip rectangle cross-checked against actual curve vertices (`curve-a1`).
2. **Visual Reading-Order Text & Subscript Parsing**
   - Render isolated `<g id="...">` groups via PyMuPDF `rawdict` sorted visually along reading direction (handles matplotlib mathtext out-of-DOM-order `<tspan>` elements cleanly).
   - Detect existing subscripts via Unicode subscript codepoints or smaller font size + lowered baseline, avoiding false positives on already-formatted formulas.
3. **Rule Checks (Only Defective Elements Modified)**
   - **Color Consistency**: Majority-vote canonical color per sample `i` across `curve-a{i}`, `curve-b{i}`, `leghandle-{i}`, `name-{i}`, `sticks-{i}`, `card-{i}` (plus non-black `legend-{i}`), with `curve-a{i}` tie-breaker.
   - **Panel Labels**: Verify `panel-a == "(a)"` and `panel-b == "(b)"`.
   - **Sample & Card Names + Chemical Subscripts**: Match `name-{i}`, `legend-{i}`, and `card-{i}` verbatim against `data.json`. Apply stoichiometric subscripts (`<tspan>` in reading order with explicit `x`/`y` and 70% font size) for IUPAC chemical formulas (`In2O3`, `Co9S8`, `LiNi0.5Mn1.5O4`, `CoS1.097`, `Ni(OH)2`) while protecting card IDs (`PDF#...`, `JCPDS...`, `ICSD...`, `COD...`) and non-chemical sample codes (`Vac`, `S1`, `-500`).
   - **Peak 2θ Labels**: Match `plabel-{i}-{j}` to `ROUND_HALF_UP` 1-decimal `peaks[j-1]`.
   - **X-Axis Ticks**: Match every `xtick-a{k}` and `xtick-b{k}` against the true 2θ coordinate implied by the curves at each tick position.
   - **Font Size**: Enforce 6–8 pt for all non-subscript text (subscripts exempted).
   - **Geometry & Collision**: Render curves/sticks (`stroke-linejoin="round"`) and each text group at 4× resolution to detect pixel-exact canvas clipping, text-vs-curve/stick collisions, and text-vs-text overlaps, relocating only colliding text elements without touching curves or sticks.
   - **PNG Export Audit**: Flag `figure.png` only if missing, missing DPI, `< 300 dpi`, physical width mismatch against `width_cm`, or stale relative to input `figure.svg`; always re-export from repaired `figure.svg` at 600 dpi.

## Verification

After running `fix_figure.py`:
- Verify idempotency: re-running `fix_figure.py` on `<output_dir>` (with `data.json`) must report `0` issues.
- Verify all curve/stick `d` attributes and SVG canvas dimensions are byte-identical to the input.
- Run offline unit tests: `python3 -B -m unittest discover -s tests -v`.
