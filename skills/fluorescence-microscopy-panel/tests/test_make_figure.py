#!/usr/bin/env python3
"""Offline unit and adversarial tests for make_figure.py (S03)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import base64
import io
import json
import pathlib
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET

try:
    import numpy as np
    from PIL import Image
except ImportError as exc:
    raise unittest.SkipTest(f"Optional dependency missing: {exc}")

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import make_figure as mf


def _write_multipage_u16_tif(path: pathlib.Path, arrays: list[np.ndarray], description: str | None = None) -> None:
    imgs = [Image.fromarray(a.astype(np.uint16)) for a in arrays]
    tiffinfo = {270: description} if description else {}
    imgs[0].save(path, save_all=True, append_images=imgs[1:], tiffinfo=tiffinfo)


class TestMakeFigure(unittest.TestCase):
    def test_single_channel_no_merge_and_nm_units(self):
        with tempfile.TemporaryDirectory() as td:
            in_d = pathlib.Path(td) / "in"
            out_d = pathlib.Path(td) / "out"
            in_d.mkdir()
            arr = np.full((256, 320), 120, dtype=np.uint16)
            arr[80:160, 100:220] = 2400
            _write_multipage_u16_tif(in_d / "s1.tif", [arr])
            (in_d / "s1.json").write_text(json.dumps({
                "PHYSICALSIZEX": 80,
                "physicalSizeXUnit": "nm",
                "Channels": [{"name": "GFP", "emissionwavelength": 510}],
            }), encoding="utf-8")
            (in_d / "figure.json").write_text(json.dumps({
                "width_cm": 8.3,
                "samples": [{"name": "WT", "file": "s1.tif"}],
            }), encoding="utf-8")

            info = mf.build_figure(in_d, out_d)
            self.assertAlmostEqual(info["samples"][0]["pixel_size_um"], 0.08, places=5)
            self.assertEqual(info["samples"][0]["bit_depth"], 16)

            svg_text = (out_d / "figure.svg").read_text(encoding="utf-8")
            root = ET.fromstring(svg_text)
            gids = {el.attrib["id"] for el in root.iter() if "id" in el.attrib}
            self.assertIn("img-1-1", gids)
            self.assertIn("chlabel-1", gids)
            self.assertIn("name-1", gids)
            self.assertIn("scalebar-1", gids)
            self.assertIn("scalelabel-1", gids)
            self.assertNotIn("merge-1", gids)
            self.assertNotIn("chlabel-merge", gids)

            # Check embedded PNG keeps full native 320x256 resolution
            for el in root.iter():
                if el.tag.endswith("image"):
                    href = el.attrib.get("{http://www.w3.org/1999/xlink}href") or el.attrib.get("href", "")
                    b64 = href.split(",", 1)[1]
                    im = Image.open(io.BytesIO(base64.b64decode(b64)))
                    self.assertEqual(im.size, (320, 256))

    def test_multi_sample_reordered_channels_ome_and_mixed_aspect(self):
        with tempfile.TemporaryDirectory() as td:
            in_d = pathlib.Path(td) / "in"
            out_d = pathlib.Path(td) / "out"
            in_d.mkdir()

            # Sample 1: OME-TIFF 300x400 (H=300, W=400), 4 channels in scrambled order
            rng = np.random.default_rng(42)
            s1_ch = [rng.integers(50, 200, (300, 400), dtype=np.uint16) for _ in range(4)]
            for idx, a in enumerate(s1_ch):
                a[50:120, 60:180] = 3000 + idx * 200
            ome = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
                '<Image ID="Image:0"><Pixels ID="Pixels:0" PhysicalSizeX="0.15" PhysicalSizeXUnit="&#181;m" SignificantBits="12">'
                '<Channel Name="Cy5" EmissionWavelength="670"/>'
                '<Channel Name="DAPI" EmissionWavelength="460"/>'
                '<Channel Name="AF568" EmissionWavelength="603"/>'
                '<Channel Name="AF488" EmissionWavelength="519"/>'
                '</Pixels></Image></OME>'
            )
            _write_multipage_u16_tif(in_d / "ctrl.ome.tif", s1_ch, description=ome)

            # Sample 2: Normal TIFF 512x384 (H=512, W=384), different channel order + different pixel size
            s2_ch = [rng.integers(50, 200, (512, 384), dtype=np.uint16) for _ in range(4)]
            for idx, a in enumerate(s2_ch):
                a[100:250, 80:200] = 2000 + idx * 300
            _write_multipage_u16_tif(in_d / "drug.tif", s2_ch)
            (in_d / "drug.json").write_text(json.dumps({
                "physicalSizeX": 0.25,
                "physicalSizeXUnit": "um",
                "significantBits": 14,
                "channels": [
                    {"Name": "AF488", "EmissionWavelength": 519},
                    {"Name": "Cy5", "EmissionWavelength": 670},
                    {"Name": "DAPI", "EmissionWavelength": 460},
                    {"Name": "AF568", "EmissionWavelength": 603},
                ],
            }), encoding="utf-8")

            (in_d / "figure.json").write_text(json.dumps({
                "width_cm": 17.1,
                "samples": [
                    {"name": "Control", "file": "ctrl.ome.tif"},
                    {"name": "Drug", "file": "drug.tif"},
                ],
            }), encoding="utf-8")

            info = mf.build_figure(in_d, out_d)
            # Channels sorted ascending by wavelength: DAPI (460), AF488 (519), AF568 (603), Cy5 (670)
            ch_order = [c["name"] for c in info["samples"][0]["channels"]]
            self.assertEqual(ch_order, ["DAPI", "AF488", "AF568", "Cy5"])
            # Identical LUT across samples
            self.assertEqual(info["samples"][0]["channels"], info["samples"][1]["channels"])
            # Verify all outputs exist and PNG is 300 dpi
            self.assertTrue((out_d / "figure.pdf").exists())
            with Image.open(out_d / "figure.png") as im:
                self.assertAlmostEqual(im.info["dpi"][0], 300.0, delta=1.0)
            # Check SVG width == 17.1 cm and font sizes in 6-8 pt
            svg_text = (out_d / "figure.svg").read_text(encoding="utf-8")
            root = ET.fromstring(svg_text)
            w_pt = float(re.match(r"([\d.]+)", root.attrib["width"]).group(1))
            self.assertAlmostEqual(w_pt / 72.0 * 2.54, 17.1, delta=0.02)
            for fs in [float(m) for m in re.findall(r"font-size:\s*([\d.]+)px", svg_text)]:
                self.assertGreaterEqual(fs, 6.0)
                self.assertLessEqual(fs, 8.0)


if __name__ == "__main__":
    unittest.main()
