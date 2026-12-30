# Battery Charge/Discharge & Cycling Performance Plotter (`battery-cycle-plotter`)

Multi-instrument battery cycler CSV parser and Nature-style editable SVG plotter.

## Usage

```bash
python3 -X utf8 plot_cycles.py <data.csv> <request.json> <output_dir>
```

## Offline Tests

```bash
python3 -B -m unittest discover -s tests -v
```
