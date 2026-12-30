# Reviewer Guide (`bio-sample-error-plotter`)

1. Run offline unit tests:
   ```bash
   python3 -B -m unittest discover -s tests -v
   ```
2. Run on any `raw.csv` and `design.json`:
   ```bash
   python3 -X utf8 make_plot.py <raw.csv> <design.json> <output_dir>
   ```
3. Verify `figure.svg` (Arial 6–8 pt, exact `width_cm`, height `<= 8 cm`, `pts`/`mean`/`err`/`pair` `gid` prefixes, zero overlap), `figure.png` (600 dpi), and `caption.txt`.
