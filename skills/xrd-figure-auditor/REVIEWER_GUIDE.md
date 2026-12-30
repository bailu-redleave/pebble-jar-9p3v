# Reviewer Guide (`xrd-figure-auditor`)

Quick 2-minute offline verification checklist:

1. Run offline unit & adversarial tests:
   ```bash
   python3 -B -m unittest discover -s tests -v
   ```
2. Run on any XRD figure package (`figure.svg`, `figure.png`, `data.json`):
   ```bash
   python3 -X utf8 fix_figure.py <package_dir> <output_dir>
   ```
3. Verify:
   - `issues.json` lists only real defects (`element`, `problem`, `fix`).
   - Re-running `fix_figure.py` on `<output_dir>` (with `data.json`) reports `0` issues.
   - `figure.svg` preserves canvas dimensions, all element `id`s, and curve/stick `d` coordinates verbatim.
   - `figure.png` has `dpi >= 300` and physical width matching `data.json["width_cm"]`.
