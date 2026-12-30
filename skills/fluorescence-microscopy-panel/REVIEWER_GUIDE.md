# Reviewer Guide (`fluorescence-microscopy-panel`)

1. Run offline unit tests:
   ```bash
   python3 -B -m unittest discover -s tests -v
   ```
2. Run on a microscopy input directory (`figure.json` + TIFFs):
   ```bash
   python3 -X utf8 make_figure.py <input_dir> <output_dir>
   ```
3. Verify `figure.svg` (editable text, 6–8 pt Arial, exact `width_cm`, native embedded resolution, exact aspect ratio, exact scale bars, required `gid`s), `figure.pdf`, `figure.png` (300 dpi), and `figure_info.json`.
