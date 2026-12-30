# Fluorescence Microscopy Panel Builder (`fluorescence-microscopy-panel`)

Multi-channel 16-bit TIFF fluorescence microscopy panel figure builder with unified linear LUTs, colorblind-safe Merge, and exact per-sample scale bars.

## Usage

```bash
python3 -X utf8 make_figure.py <input_dir> <output_dir>
```

## Offline Tests

```bash
python3 -B -m unittest discover -s tests -v
```
