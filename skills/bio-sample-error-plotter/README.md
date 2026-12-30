# Biological Sample Count & Error-Bar Plotter (`bio-sample-error-plotter`)

Biological-unit-first statistical aggregator, error-bar plotter, and English caption generator.

## Usage

```bash
python3 -X utf8 make_plot.py <raw.csv> <design.json> <output_dir>
```

## Offline Tests

```bash
python3 -B -m unittest discover -s tests -v
```
