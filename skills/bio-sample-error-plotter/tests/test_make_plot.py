#!/usr/bin/env python3
"""Offline unit and adversarial tests for make_plot.py (S04)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import math
import pathlib
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET

try:
    import numpy as np
    import pandas as pd
    from PIL import Image
    from scipy import stats as sp_stats
except ImportError as exc:
    raise unittest.SkipTest(f"Optional dependency missing: {exc}")

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import make_plot as mp


class TestMakePlot(unittest.TestCase):
    def test_log_paired_ci95_with_incomplete_subject_and_tech_reps(self):
        rows = [
            # Complete donor D1 (2 tech reps per group)
            {"grp": " Pre ", "donor": "D1", "rep": 1, "cfu": "1e2"},
            {"grp": "Pre", "donor": "D1", "rep": 2, "cfu": "1e4"},
            {"grp": "Post", "donor": "D1", "rep": 1, "cfu": "1e5"},
            {"grp": "Post", "donor": "D1", "rep": 2, "cfu": "1e5"},
            # Complete donor D2
            {"grp": "Pre", "donor": "D2", "rep": 1, "cfu": "1e3"},
            {"grp": "Pre", "donor": "D2", "rep": 2, "cfu": "NA"},
            {"grp": "Post", "donor": "D2", "rep": 1, "cfu": "1e6"},
            # Complete donor D3
            {"grp": "Pre", "donor": "D3", "rep": 1, "cfu": "1e4"},
            {"grp": "Post", "donor": "D3", "rep": 1, "cfu": "1e7"},
            # Incomplete donor D4 (missing Post -> must be excluded from both!)
            {"grp": "Pre", "donor": "D4", "rep": 1, "cfu": "1e1"},
            # Extra QC group (must be excluded!)
            {"grp": "QC", "donor": "D1", "rep": 1, "cfu": "1e2"},
        ]
        design = {
            "columns": {"group": "grp", "unit": "donor", "technical": "rep", "value": "cfu"},
            "groups": ["Pre", "Post"],
            "paired": True,
            "error_bar": "CI95",
            "scale": "log",
            "y_label": "Bacterial load (CFU/mL)",
            "unit_name": "donors",
            "width_cm": 6.5,
        }
        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            csv_p = tdp / "raw.csv"
            pd.DataFrame(rows).to_csv(csv_p, index=False, encoding="utf-8-sig")
            agg = mp.aggregate_data(csv_p, design)

            self.assertEqual(agg["complete_units"], ["D1", "D2", "D3"])
            self.assertEqual(agg["excluded_paired_units"], ["D4"])
            # D1 Pre log10 mean = (2 + 4)/2 = 3 -> 1000; D2 = 3 -> 1000; D3 = 4 -> 10000
            pre = agg["group_stats"][0]
            self.assertEqual(pre["n"], 3)
            self.assertAlmostEqual(pre["pts"][0], 1000.0, places=3)
            exp_mu_log = (3.0 + 3.0 + 4.0) / 3.0
            self.assertAlmostEqual(pre["center"], 10.0 ** exp_mu_log, places=3)
            exp_sd = float(np.std([3.0, 3.0, 4.0], ddof=1))
            exp_ci = float(sp_stats.t.ppf(0.975, df=2)) * exp_sd / math.sqrt(3.0)
            self.assertAlmostEqual(pre["hi"], 10.0 ** (exp_mu_log + exp_ci), places=2)

            svg_p, png_p, cap_p = mp.render_plot(agg, design, tdp / "out")
            cap = cap_p.read_text(encoding="utf-8")
            self.assertIn("geometric mean", cap.lower())
            self.assertIn("95% CI", cap)
            self.assertNotIn("SEM", cap)
            self.assertNotIn(" SD", cap)
            self.assertIn("donors", cap)
            self.assertIn("technical", cap.lower())
            self.assertIn("paired", cap.lower())

            root = ET.fromstring(svg_p.read_text(encoding="utf-8"))
            gids = {el.attrib["id"] for el in root.iter() if "id" in el.attrib}
            self.assertTrue(any(g.startswith("pts") for g in gids))
            self.assertTrue(any(g.startswith("mean") for g in gids))
            self.assertTrue(any(g.startswith("err") for g in gids))
            self.assertEqual(len([g for g in gids if g.startswith("pair")]), 3)
            w_pt = float(re.match(r"([\d.]+)", root.attrib["width"]).group(1))
            h_pt = float(re.match(r"([\d.]+)", root.attrib["height"]).group(1))
            self.assertAlmostEqual(w_pt / 72.0 * 2.54, 6.5, delta=0.02)
            self.assertLessEqual(h_pt / 72.0 * 2.54, 8.0)

            with Image.open(png_p) as im:
                self.assertAlmostEqual(im.info["dpi"][0], 600.0, delta=1.5)

    def test_unpaired_narrow_six_groups_sd_no_technical(self):
        rows = []
        groups = ["Control Vehicle", "Low Dose 1mg", "Mid Dose 5mg", "High Dose 20mg", "Positive Ref", "Washout Recovery"]
        for gi, g in enumerate(groups):
            # Same unit IDs 1..4 reused in each group (valid in unpaired!)
            for u in range(1, 5):
                rows.append({"g": g, "id": u, "val": 10.0 + gi * 5.0 + u * 0.8})
        design = {
            "columns": {"group": "g", "unit": "id", "technical": None, "value": "val"},
            "groups": groups,
            "paired": False,
            "error_bar": "SD",
            "scale": "linear",
            "y_label": "Viability (%)",
            "unit_name": "independent cultures",
            "width_cm": 5.8,
        }
        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            csv_p = tdp / "raw.csv"
            pd.DataFrame(rows).to_csv(csv_p, index=False)
            agg = mp.aggregate_data(csv_p, design)
            svg_p, _, cap_p = mp.render_plot(agg, design, tdp / "out")

            root = ET.fromstring(svg_p.read_text(encoding="utf-8"))
            gids = {el.attrib["id"] for el in root.iter() if "id" in el.attrib}
            self.assertFalse(any(g.startswith("pair") for g in gids))
            cap = cap_p.read_text(encoding="utf-8")
            self.assertIn("SD", cap)
            self.assertNotIn("SEM", cap)
            self.assertNotIn("95% CI", cap)
            self.assertIn("independent cultures", cap)
            self.assertNotIn("technical", cap.lower())


if __name__ == "__main__":
    unittest.main()
