---
name: fluorescence-microscopy-panel
description: >-
  Assemble publication-ready multi-channel fluorescence microscopy panel figures
  (figure.svg, figure.pdf, figure.png at 300 dpi, figure_info.json) from 16-bit
  grayscale multi-page TIFFs with OME-XML or companion JSON metadata. Use when
  building multi-sample, multi-channel grayscale + colorblind-safe Merge panels
  with unified linear LUTs and physically exact per-sample scale bars. Do not
  crop, stretch, flip, or apply nonlinear gamma adjustments to microscopy images.
---

# Fluorescence Microscopy Panel Builder (`fluorescence-microscopy-panel`)

Deterministic multi-channel fluorescence microscopy panel generator following Nature Portfolio & Cell Press image integrity guidelines.

## Entry Point & CLI Contract

Run the bundled script directly (Python 3.9+, offline, stdlib + `numpy`, `Pillow`, `matplotlib`; does not require `tifffile` or `scikit-image`):

```bash
python3 -X utf8 make_figure.py <input_dir> <output_dir>
```

Outputs written to `<output_dir>`:
- `figure.svg` — editable text (`svg.fonttype = 'none'`), native embedded pixel resolution (`interpolation='none'`, `image.composite_image = False`), exact `width_cm`, required `gid`s.
- `figure.pdf` — publication vector/embedded-raster PDF.
- `figure.png` — 300 dpi raster figure.
- `figure_info.json` — sample-ordered, wavelength-sorted metadata record (`pixel_size_um`, `bit_depth`, exact raw `[display_min, display_max]`).

## Core Rules

1. **Dual Metadata Reader**: Reads OME-XML from TIFF tag 270 (handling `&#181;`, omitted `µm` default, `SignificantBits` default 16, and `TiffData` `FirstC -> IFD` mapping) or falls back to companion `<stem>.json` with case-insensitive key parsing. Converts `nm`/`µm`/`μm`/`um` to `µm`. Aligns pages by channel `Name` across samples even when TIFF frame orders differ.
2. **Wavelength Ordering & Shared Linear LUT**: Orders channel columns by ascending `EmissionWavelength`; computes one shared linear `[display_min, display_max]` per channel across all samples (`display_min <= pooled median`, `display_max >= pooled 99th percentile`); applies identical linear contrast to grayscale and Merge panels (no gamma).
3. **Colorblind-Safe Additive Merge**: Adds Merge column only when `>= 2` channels exist, mapping `< 490 nm` Blue, `490–560 nm` Green, `560–640 nm` Magenta (no red/green), `>= 640 nm` White.
4. **Exact Aspect Ratio & Scale Bars**: Computes per-row physical height directly from `H_i / W_i` (`< 0.01%` aspect error, zero cropping/stretching). Draws a zero-stroke `Rectangle` scale bar (`1/2/5 × 10^n`, 8%–40% of image width, `< 0.1%` length error) with `µm`/`nm` label (`6–8 pt` Arial) per sample.
5. **Required `gid`s**: `img-<i>-<k>`, `merge-<i>`, `chlabel-<k>`, `chlabel-merge`, `name-<i>`, `scalebar-<i>`, `scalelabel-<i>`.

## Verification

```bash
python3 -B -m unittest discover -s tests -v
```
