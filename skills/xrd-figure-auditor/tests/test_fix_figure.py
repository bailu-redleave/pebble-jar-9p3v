#!/usr/bin/env python3
"""Offline unit and adversarial regression tests for fix_figure.py (S01)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import pathlib
import tempfile
import unittest

try:
    from lxml import etree
    import numpy as np
    from PIL import Image
except ImportError as exc:
    raise unittest.SkipTest(f"Optional dependency missing: {exc}")

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fix_figure as ff


def build_synthetic_clean_package(
    pkg_dir: pathlib.Path,
    width_cm: float = 8.3,
    sample_names: list[str] | None = None,
    card_name: str = "In2O3 PDF#71-2194",
    format_chem_subscripts: bool = True,
    dpi: int = 600,
) -> tuple[dict, str]:
    """Generate a clean synthetic two-panel XRD package matching the template spec."""
    pkg_dir.mkdir(parents=True, exist_ok=True)
    names = sample_names or ["Vac", "CoS1.097", "LiNi0.5Mn1.5O4"]
    colors = ["#2ca02c", "#d62728", "#1f77b4"]
    W = round(width_cm / 2.54 * 72.0, 6)
    H = 365.9
    ax_x0, ax_x1 = 16.0, W - 6.0
    ax_a_y0, ax_a_y1 = 14.0, 177.5
    ax_b_y0, ax_b_y1 = 217.5, 339.9

    tt = np.linspace(20.0, 70.0, 501)
    xr_a = [20.0, 70.0]
    xr_b = [28.5, 32.5]

    def x_a(t):
        return ax_x0 + (t - xr_a[0]) / (xr_a[1] - xr_a[0]) * (ax_x1 - ax_x0)

    def x_b(t):
        return ax_x0 + (t - xr_b[0]) / (xr_b[1] - xr_b[0]) * (ax_x1 - ax_x0)

    samples_data = []
    svg_root = etree.Element(
        f"{{{ff.SVG_NS}}}svg",
        nsmap={None: ff.SVG_NS},
        width=f"{W}pt",
        height=f"{H}pt",
        viewBox=f"0 0 {W} {H}",
        version="1.1",
    )
    defs = etree.SubElement(svg_root, f"{{{ff.SVG_NS}}}defs")
    cp1 = etree.SubElement(defs, f"{{{ff.SVG_NS}}}clipPath", id="clip_a")
    etree.SubElement(cp1, f"{{{ff.SVG_NS}}}rect", x=str(ax_x0), y=str(ax_a_y0), width=str(ax_x1 - ax_x0), height=str(ax_a_y1 - ax_a_y0))
    cp2 = etree.SubElement(defs, f"{{{ff.SVG_NS}}}clipPath", id="clip_b")
    etree.SubElement(cp2, f"{{{ff.SVG_NS}}}rect", x=str(ax_x0), y=str(ax_b_y0), width=str(ax_x1 - ax_x0), height=str(ax_b_y1 - ax_b_y0))

    fig_g = etree.SubElement(svg_root, f"{{{ff.SVG_NS}}}g", id="figure_1")
    p1 = etree.SubElement(fig_g, f"{{{ff.SVG_NS}}}g", id="patch_1")
    etree.SubElement(p1, f"{{{ff.SVG_NS}}}path", d=f"M 0 {H} L {W} {H} L {W} 0 L 0 0 z", style="fill: #ffffff")

    ax1 = etree.SubElement(fig_g, f"{{{ff.SVG_NS}}}g", id="axes_1")
    p2 = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id="patch_2")
    etree.SubElement(p2, f"{{{ff.SVG_NS}}}path", d=f"M {ax_x0} {ax_a_y1} L {ax_x1} {ax_a_y1} L {ax_x1} {ax_a_y0} L {ax_x0} {ax_a_y0} z", style="fill: #ffffff")

    # Ticks panel a
    for k, tv in enumerate([20, 30, 40, 50, 60, 70], 1):
        g = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id=f"xtick-a{k}")
        ff.rewrite_text_group(g, str(tv), 7.0, x_a(tv), 189.0, "middle", "#000000")
    g_xla = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id="xlabel-a")
    ff.rewrite_text_group(g_xla, "2θ (°)", 7.0, 0.5 * (ax_x0 + ax_x1), 198.0, "middle", "#000000")
    g_yla = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id="ylabel-a")
    ff.rewrite_text_group(g_yla, "Intensity (a.u.)", 7.0, 11.5, 95.75, "middle", "#000000", rot_angle=-90.0)

    baselines = [58.0, 98.0, 138.0]
    peak_locs = [[30.52, 51.06], [30.60, 51.09], [30.59, 51.03]]

    for idx, (nm, col, base_y, pks) in enumerate(zip(names, colors, baselines, peak_locs), 1):
        inten = 0.02 + 1.0 * np.exp(-0.5 * ((tt - pks[0]) / 0.35) ** 2) + 0.45 * np.exp(-0.5 * ((tt - pks[1]) / 0.35) ** 2)
        ys = base_y - 24.0 * inten
        d_pts = " ".join((f"M {x_a(t):.4f} {y:.4f}" if m == 0 else f"L {x_a(t):.4f} {y:.4f}") for m, (t, y) in enumerate(zip(tt, ys)))
        gc = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id=f"curve-a{idx}")
        etree.SubElement(gc, f"{{{ff.SVG_NS}}}path", d=d_pts, style=f"fill: none; stroke: {col}; stroke-width: 0.75", **{"clip-path": "url(#clip_a)"})

        gn = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id=f"name-{idx}")
        ff.rewrite_text_group(gn, nm, 7.0, ax_x1 - 2.0, base_y - 3.5, "end", col, use_chem_subscripts=format_chem_subscripts)

        for j, pk in enumerate(pks, 1):
            gp = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id=f"plabel-{idx}-{j}")
            py = float(ys[int(np.argmin(np.abs(tt - pk)))])
            ff.rewrite_text_group(gp, ff.round_1dec(pk), 7.0, x_a(pk), py - 2.0, "middle", "#000000")

        s_entry = {
            "name": nm,
            "two_theta": [round(float(v), 4) for v in tt],
            "intensity": [round(float(v), 4) for v in inten],
            "peaks": pks,
        }
        if idx == 3:
            s_entry["card"] = {"name": card_name, "two_theta": [21.5, 30.58, 51.0], "intensity": [20.0, 100.0, 40.0]}
            gs = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id="sticks-3")
            for ct, ci in zip(s_entry["card"]["two_theta"], s_entry["card"]["intensity"]):
                cx = x_a(ct)
                top_y = 173.0 - 20.0 * (ci / 100.0)
                etree.SubElement(gs, f"{{{ff.SVG_NS}}}path", d=f"M {cx:.4f} 173 L {cx:.4f} {top_y:.4f}", style=f"fill: none; stroke: {col}; stroke-width: 0.75", **{"clip-path": "url(#clip_a)"})
            gcard = etree.SubElement(ax1, f"{{{ff.SVG_NS}}}g", id="card-3")
            ff.rewrite_text_group(gcard, card_name, 7.0, ax_x0 + 2.5, 148.0, "start", col, use_chem_subscripts=format_chem_subscripts)
        samples_data.append(s_entry)

    # Panel b
    ax2 = etree.SubElement(fig_g, f"{{{ff.SVG_NS}}}g", id="axes_2")
    p7 = etree.SubElement(ax2, f"{{{ff.SVG_NS}}}g", id="patch_7")
    etree.SubElement(p7, f"{{{ff.SVG_NS}}}path", d=f"M {ax_x0} {ax_b_y1} L {ax_x1} {ax_b_y1} L {ax_x1} {ax_b_y0} L {ax_x0} {ax_b_y0} z", style="fill: #ffffff")

    for k, tv in enumerate([29, 30, 31, 32], 1):
        g = etree.SubElement(ax2, f"{{{ff.SVG_NS}}}g", id=f"xtick-b{k}")
        ff.rewrite_text_group(g, str(tv), 7.0, x_b(tv), 351.4, "middle", "#000000")
    g_xlb = etree.SubElement(ax2, f"{{{ff.SVG_NS}}}g", id="xlabel-b")
    ff.rewrite_text_group(g_xlb, "2θ (°)", 7.0, 0.5 * (ax_x0 + ax_x1), 359.9, "middle", "#000000")
    g_ylb = etree.SubElement(ax2, f"{{{ff.SVG_NS}}}g", id="ylabel-b")
    ff.rewrite_text_group(g_ylb, "Intensity (a.u.)", 7.0, 11.5, 278.7, "middle", "#000000", rot_angle=-90.0)

    mask_b = (tt >= xr_b[0]) & (tt <= xr_b[1])
    tt_b = tt[mask_b]
    b_bases = [272.0, 301.0, 336.0]
    for idx, (nm, col, by, pks) in enumerate(zip(names, colors, b_bases, peak_locs), 1):
        inten = 0.02 + 1.0 * np.exp(-0.5 * ((tt_b - pks[0]) / 0.35) ** 2)
        ys = by - 20.0 * inten
        d_pts = " ".join((f"M {x_b(t):.4f} {y:.4f}" if m == 0 else f"L {x_b(t):.4f} {y:.4f}") for m, (t, y) in enumerate(zip(tt_b, ys)))
        gc = etree.SubElement(ax2, f"{{{ff.SVG_NS}}}g", id=f"curve-b{idx}")
        etree.SubElement(gc, f"{{{ff.SVG_NS}}}path", d=d_pts, style=f"fill: none; stroke: {col}; stroke-width: 0.75", **{"clip-path": "url(#clip_b)"})

        ly = 226.0 + (idx - 1) * 9.0
        glh = etree.SubElement(ax2, f"{{{ff.SVG_NS}}}g", id=f"leghandle-{idx}")
        etree.SubElement(glh, f"{{{ff.SVG_NS}}}path", d=f"M 21.6 {ly} L 32.8 {ly}", style=f"fill: none; stroke: {col}; stroke-width: 0.75")
        gl = etree.SubElement(ax2, f"{{{ff.SVG_NS}}}g", id=f"legend-{idx}")
        ff.rewrite_text_group(gl, nm, 7.0, 38.4, ly + 2.4, "start", "#000000", use_chem_subscripts=format_chem_subscripts)

    gpa = etree.SubElement(fig_g, f"{{{ff.SVG_NS}}}g", id="panel-a")
    ff.rewrite_text_group(gpa, "(a)", 8.0, 2.0, 10.0, "start", "#000000")
    gpb = etree.SubElement(fig_g, f"{{{ff.SVG_NS}}}g", id="panel-b")
    ff.rewrite_text_group(gpb, "(b)", 8.0, 2.0, 213.5, "start", "#000000")

    svg_text = etree.tostring(svg_root, encoding="utf-8", xml_declaration=True).decode("utf-8")
    (pkg_dir / "figure.svg").write_text(svg_text, encoding="utf-8")

    data = {
        "column": "single" if width_cm < 12 else "double",
        "width_cm": width_cm,
        "panels": {"a": {"x_range": xr_a}, "b": {"x_range": xr_b}},
        "samples": samples_data,
    }
    (pkg_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    ff.export_png_from_svg(svg_text, pkg_dir / "figure.png", dpi=dpi)
    return data, svg_text


class TestFixFigure(unittest.TestCase):
    def test_chemical_parser_accuracy(self):
        cases = {
            "In2O3 PDF#71-2194": [("In", False), ("2", True), ("O", False), ("3", True), (" PDF#71-2194", False)],
            "Co9S8": [("Co", False), ("9", True), ("S", False), ("8", True)],
            "CoS1.097": [("CoS", False), ("1.097", True)],
            "LiNi0.5Mn1.5O4": [("LiNi", False), ("0.5", True), ("Mn", False), ("1.5", True), ("O", False), ("4", True)],
            "Ni(OH)2": [("Ni(OH)", False), ("2", True)],
            "CuSO4·5H2O": [("CuSO", False), ("4", True), ("·5H", False), ("2", True), ("O", False)],
            "1T-MoS2": [("1T-MoS", False), ("2", True)],
            "In2O3-500": [("In", False), ("2", True), ("O", False), ("3", True), ("-500", False)],
            "Vac": [("Vac", False)],
            "vac-air": [("vac-air", False)],
            "S1": [("S1", False)],
            "Sample-2": [("Sample-2", False)],
            "PDF#01-071-2194": [("PDF#01-071-2194", False)],
        }
        for txt, expected in cases.items():
            self.assertEqual(ff.segment_chemical_text(txt), expected, msg=f"Failed on {txt!r}")

    def test_clean_package_zero_false_positives_single_and_double(self):
        for width_cm in (8.3, 17.1):
            with tempfile.TemporaryDirectory() as td:
                pkg = pathlib.Path(td) / "pkg"
                out = pathlib.Path(td) / "out"
                build_synthetic_clean_package(pkg, width_cm=width_cm)
                issues = ff.audit_and_fix(pkg, out)
                self.assertEqual(issues, [], msg=f"Expected 0 issues for clean {width_cm} cm pkg, got {issues}")

    def test_multi_bug_injection_and_idempotency(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = pathlib.Path(td) / "pkg"
            out1 = pathlib.Path(td) / "out1"
            out2 = pathlib.Path(td) / "out2"
            build_synthetic_clean_package(pkg, width_cm=17.1, format_chem_subscripts=False, dpi=150)

            # Inject 9 distinct bugs into figure.svg
            root = etree.fromstring((pkg / "figure.svg").read_bytes())
            by_id = {el.attrib["id"]: el for el in root.iter() if isinstance(el.tag, str) and "id" in el.attrib}

            # 1. Wrong sample name on name-2
            ff.rewrite_text_group(by_id["name-2"], "Co9S8", 7.0, 470.0, 94.5, "end", "#d62728")
            # 2. Wrong peak value on plabel-3-2
            ff.rewrite_text_group(by_id["plabel-3-2"], "52.4", 7.0, float(by_id["plabel-3-2"][0].attrib["x"]), float(by_id["plabel-3-2"][0].attrib["y"]), "middle", "#000000")
            # 3. Wrong x-axis tick on xtick-a3 (40 -> 45)
            ff.rewrite_text_group(by_id["xtick-a3"], "45", 7.0, float(by_id["xtick-a3"][0].attrib["x"]), float(by_id["xtick-a3"][0].attrib["y"]), "middle", "#000000")
            # 4. Swapped panel labels + oversized font
            ff.rewrite_text_group(by_id["panel-a"], "(b)", 10.0, 2.0, 10.0, "start", "#000000")
            ff.rewrite_text_group(by_id["panel-b"], "(a)", 5.0, 2.0, 213.5, "start", "#000000")
            # 5. Color mismatch on leghandle-1 and sticks-3
            ff.set_group_stroke_color(by_id["leghandle-1"], "#d62728")
            ff.set_group_stroke_color(by_id["sticks-3"], "#2ca02c")
            # 6. Curve collision: drop plabel-1-1 onto curve-a1 peak
            ff.shift_group_position(by_id["plabel-1-1"], 0.0, 12.0)

            orig_curve_d = by_id["curve-a1"][0].attrib["d"]
            (pkg / "figure.svg").write_text(etree.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8"), encoding="utf-8")

            issues = ff.audit_and_fix(pkg, out1)
            elems = {it["element"] for it in issues}
            for expected_el in ("name-2", "name-3", "legend-2", "legend-3", "card-3", "plabel-3-2", "xtick-a3", "panel-a", "panel-b", "leghandle-1", "sticks-3", "plabel-1-1", "figure.png"):
                self.assertIn(expected_el, elems, msg=f"Missed {expected_el} in {elems}")

            # Verify curve coordinates preserved verbatim
            out_root = etree.fromstring((out1 / "figure.svg").read_bytes())
            out_by_id = {el.attrib["id"]: el for el in out_root.iter() if isinstance(el.tag, str) and "id" in el.attrib}
            self.assertEqual(out_by_id["curve-a1"][0].attrib["d"], orig_curve_d)

            # Verify output PNG >= 300 dpi and exact physical width
            with Image.open(out1 / "figure.png") as im:
                dpi_x = im.info["dpi"][0]
                self.assertGreaterEqual(dpi_x, 300)
                self.assertAlmostEqual(im.size[0] / dpi_x * 2.54, 17.1, delta=0.05)

            # Verify strict idempotency on second pass
            (out1 / "data.json").write_text((pkg / "data.json").read_text(encoding="utf-8"), encoding="utf-8")
            issues2 = ff.audit_and_fix(out1, out2)
            self.assertEqual(issues2, [], msg=f"Second pass should report 0 issues, got {issues2}")


    def test_matplotlib_mathtext_zero_phantom_spaces(self):
        """Real matplotlib out-of-DOM-order mathtext <tspan> must parse cleanly with zero false positives."""
        mpl_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="235pt" height="100pt" viewBox="0 0 235 100">'
            '<g id="name-1"><g style="fill: #2ca02c" transform="translate(182.4 37.9)"><text>'
            '<tspan x="0" y="-0.90625" style="font-size: 7px; font-family: \'Arial\'; fill: #2ca02c">C</tspan>'
            '<tspan x="5.055" y="-0.90625" style="font-size: 7px; font-family: \'Arial\'; fill: #2ca02c">o</tspan>'
            '<tspan x="12.324" y="-0.90625" style="font-size: 7px; font-family: \'Arial\'; fill: #2ca02c">S</tspan>'
            '<tspan x="9.015" y="0.14375" style="font-size: 4.9px; font-family: \'DejaVu Sans\'; fill: #2ca02c">9</tspan>'
            '<tspan x="17.060" y="0.14375" style="font-size: 4.9px; font-family: \'DejaVu Sans\'; fill: #2ca02c">8</tspan>'
            '</text></g></g></svg>'
        )
        root = etree.fromstring(mpl_svg.encode("utf-8"))
        g_el = root[0]
        inf = ff.inspect_group_text_direct_xml(235.0, 100.0, g_el, None)
        self.assertEqual(inf["text_ascii"], "Co9S8")
        self.assertEqual(inf["sub_mask"], ff.expected_sub_mask("Co9S8"))
        self.assertEqual(inf["color"], "#2ca02c")
        self.assertAlmostEqual(inf["base_size"], 7.0, places=2)


if __name__ == "__main__":
    unittest.main()
