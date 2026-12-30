# Reviewer Guide (`battery-cycle-plotter`)

1. Run offline unit tests covering Neware, Arbin, Biologic, Chinese headers, CC+CV stitching, missing cycles/half-cycles, and SVG `gid`/width/font audits:
   ```bash
   python3 -B -m unittest discover -s tests -v
   ```
2. Run on any cycler CSV + request JSON:
   ```bash
   python3 -X utf8 plot_cycles.py <data.csv> <request.json> <output_dir>
   ```
3. Verify `figure.svg` preserves editable text (`svg.fonttype = 'none'`), Arial 5–7 pt typography, exact `width_cm`, and all required `gid`s (`chg-<n>`, `dchg-<n>`, `cyclabel-<n>`, `retention`, `ce`).
