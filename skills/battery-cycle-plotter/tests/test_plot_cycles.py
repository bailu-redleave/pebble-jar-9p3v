#!/usr/bin/env python3
"""Offline unit and multi-instrument regression tests for plot_cycles.py (S02)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import pathlib
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET

try:
    import numpy as np
    import pandas as pd
except ImportError as exc:
    raise unittest.SkipTest(f"Optional dependency missing: {exc}")

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import plot_cycles as pc


def _svg_gids(svg_path: pathlib.Path) -> set[str]:
    root = ET.fromstring(svg_path.read_text(encoding="utf-8"))
    return {el.attrib["id"] for el in root.iter() if "id" in el.attrib}


def _svg_width_cm(svg_path: pathlib.Path) -> float:
    root = ET.fromstring(svg_path.read_text(encoding="utf-8"))
    w_str = root.attrib["width"]
    w_pt = float(re.match(r"([\d.]+)", w_str).group(1))
    return w_pt / 72.0 * 2.54


def _svg_font_sizes(svg_path: pathlib.Path) -> list[float]:
    txt = svg_path.read_text(encoding="utf-8")
    return [float(m) for m in re.findall(r"font-size:\s*([\d.]+)px", txt)]


class TestPlotCycles(unittest.TestCase):
    def test_neware_cc_cv_stitching_and_single_col(self):
        """Neware single capacity column with CC_Chg + CV_Chg reset, Rest, and missing cycle."""
        rows = []
        for cyc in (1, 2, 3, 5):  # Cycle 4 missing!
            rows.append({"Cycle ID": cyc, "Step ID": 1, "Step Type": "Rest", "Voltage(V)": 3.4, "Current(mA)": 0.0, "Capacity(mAh)": 0.0})
            # CC_Chg: 0 -> 0.50 mAh
            for q in np.linspace(0.0, 0.50, 10):
                rows.append({"Cycle ID": cyc, "Step ID": 2, "Step Type": "CC_Chg", "Voltage(V)": 3.4 + 1.6 * q, "Current(mA)": 0.1, "Capacity(mAh)": q})
            # CV_Chg resets capacity to 0 -> 0.10 mAh (total charge = 0.60 mAh)
            for q in np.linspace(0.0, 0.10, 6):
                rows.append({"Cycle ID": cyc, "Step ID": 3, "Step Type": "CV_Chg", "Voltage(V)": 4.2, "Current(mA)": 0.05 - 0.4 * q, "Capacity(mAh)": q})
            rows.append({"Cycle ID": cyc, "Step ID": 4, "Step Type": "Rest", "Voltage(V)": 4.18, "Current(mA)": 0.0, "Capacity(mAh)": 0.0})
            # Discharge: 0 -> 0.54 mAh (90% CE on cycle 1; slight fade per cycle)
            dmax = 0.54 * (1.0 - 0.02 * (cyc - 1))
            for q in np.linspace(0.0, dmax, 10):
                rows.append({"Cycle ID": cyc, "Step ID": 5, "Step Type": "CC_DChg", "Voltage(V)": 4.15 - 1.5 * q, "Current(mA)": 0.1, "Capacity(mAh)": q})

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            csv_p = tdp / "neware.csv"
            req_p = tdp / "req.json"
            out_p = tdp / "out"
            pd.DataFrame(rows).to_csv(csv_p, index=False)
            req = {
                "active_mass": 3.0,
                "active_mass_unit": "mg",
                "cycles": [1, 2, 4, 5, 100],
                "retention_base_cycle": 1,
                "retention_of": "discharge",
                "coulombic_efficiency": "discharge/charge",
                "width_cm": 8.3,
            }
            req_p.write_text(json.dumps(req), encoding="utf-8")
            parsed = pc.parse_battery_data(csv_p, req)

            # Check CC+CV stitched charge capacity = 0.60 mAh / 0.003 g = 200 mAh/g
            self.assertAlmostEqual(parsed["q_chg_max"][1], 200.0, places=3)
            self.assertAlmostEqual(parsed["q_dchg_max"][1], 180.0, places=3)
            self.assertEqual(parsed["present_req_cycles"], [1, 2, 5])
            self.assertEqual(list(parsed["ret_cycles"]), [1.0, 2.0, 3.0, 5.0])
            self.assertAlmostEqual(parsed["ce_vals"][0], 90.0, places=3)

            svg_p, _ = pc.render_figure(parsed, req, out_p)
            gids = _svg_gids(svg_p)
            for c in (1, 2, 5):
                self.assertIn(f"chg-{c}", gids)
                self.assertIn(f"dchg-{c}", gids)
                self.assertIn(f"cyclabel-{c}", gids)
            for absent in (4, 100):
                self.assertNotIn(f"chg-{absent}", gids)
                self.assertNotIn(f"cyclabel-{absent}", gids)
            self.assertIn("retention", gids)
            self.assertIn("ce", gids)
            self.assertAlmostEqual(_svg_width_cm(svg_p), 8.3, delta=0.02)
            for fs in _svg_font_sizes(svg_p):
                # Superscript (-1) may be ~4.55pt; all normal text must be in [5.0, 7.0]
                self.assertGreaterEqual(fs, 4.0)
                self.assertLessEqual(fs, 7.05)

    def test_biologic_no_steptype_dual_cap_half_cell_and_double_col(self):
        """No Step Type column (current sign only), mV, Ah dual capacity, half-cell CE=charge/discharge, incomplete last cycle."""
        rows = []
        for cyc in (1, 2, 3):
            # Rest
            rows.append({"cycle number": cyc, "Ewe/mV": 2800.0, "I/mA": 0.0, "Q discharge/Ah": 0.0, "Q charge/Ah": 0.0})
            # Discharge first (negative current)
            for q in np.linspace(0.0, 0.0010, 8):
                rows.append({"cycle number": cyc, "Ewe/mV": 2500.0 - 2000000.0 * q, "I/mA": -0.2, "Q discharge/Ah": q, "Q charge/Ah": 0.0})
            # Cycle 3 missing charge half-cycle!
            if cyc < 3:
                for q in np.linspace(0.0, 0.0009, 8):
                    rows.append({"cycle number": cyc, "Ewe/mV": 100.0 + 2000000.0 * q, "I/mA": 0.2, "Q discharge/Ah": 0.0010, "Q charge/Ah": q})

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            csv_p = tdp / "biologic.csv"
            out_p = tdp / "out"
            pd.DataFrame(rows).to_csv(csv_p, index=False)
            req = {
                "active_mass": 0.002,
                "active_mass_unit": "g",
                "cycles": [1, 2, 3],
                "retention_base_cycle": 1,
                "retention_of": "charge",
                "coulombic_efficiency": "charge/discharge",
                "width_cm": 17.1,
            }
            parsed = pc.parse_battery_data(csv_p, req)
            # Discharge = 1.0 mAh / 0.002 g = 500 mAh/g; Charge = 0.9 mAh / 0.002 g = 450 mAh/g
            self.assertAlmostEqual(parsed["q_dchg_max"][1], 500.0, places=2)
            self.assertAlmostEqual(parsed["q_chg_max"][1], 450.0, places=2)
            # Cycle 3 has NO charge -> excluded from both charge retention and CE!
            self.assertEqual(list(parsed["ret_cycles"]), [1.0, 2.0])
            self.assertEqual(list(parsed["ce_cycles"]), [1.0, 2.0])
            self.assertAlmostEqual(parsed["ce_vals"][0], 90.0, places=2)

            svg_p, _ = pc.render_figure(parsed, req, out_p)
            gids = _svg_gids(svg_p)
            self.assertIn("dchg-3", gids)
            self.assertNotIn("chg-3", gids)
            self.assertAlmostEqual(_svg_width_cm(svg_p), 17.1, delta=0.02)


if __name__ == "__main__":
    unittest.main()
