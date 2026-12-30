#!/usr/bin/env python3
"""Multi-channel fluorescence microscopy panel & scale-bar figure builder (S03).

Usage:
    python3 -X utf8 make_figure.py <input_dir> <output_dir>

Reads figure.json and multi-page 16-bit grayscale TIFF files (with OME-XML
tag 270 or companion case-insensitive JSON metadata), aligns channels by name,
orders columns by ascending emission wavelength, applies an identical linear
display range per channel across all samples, generates colorblind-safe
additive Merge panels (blue / green / magenta / white), draws physically exact
scale bars per sample, and exports figure.svg, figure.pdf, figure.png (300 dpi),
and figure_info.json.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import pathlib
import re
import warnings
import xml.etree.ElementTree as ET

warnings.simplefilter("ignore")

try:
    import numpy as np
except ImportError as exc:
    raise SystemExit(f"Missing required dependency numpy: {exc}")

try:
    from PIL import Image
except ImportError as exc:
    raise SystemExit(f"Missing required dependency Pillow: {exc}")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
except ImportError as exc:
    raise SystemExit(f"Missing required dependency matplotlib: {exc}")


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _ci_get(d: dict, key: str, default=None):
    target = key.lower()
    for k, v in d.items():
        if str(k).lower() == target:
            return v
    return default


def _unit_to_um_factor(unit_str: str | None) -> float:
    if not unit_str:
        return 1.0
    u = str(unit_str).strip().lower()
    if u in ("nm", "nanometer", "nanometers"):
        return 1e-3
    if u in ("µm", "μm", "um", "micrometer", "micrometers", "micron", "microns"):
        return 1.0
    if u in ("mm", "millimeter", "millimeters"):
        return 1000.0
    return 1.0


def _companion_json_path(tif_path: pathlib.Path) -> pathlib.Path:
    name = tif_path.name
    stem = re.sub(r"(?:\.ome)?\.tiff?$", "", name, flags=re.IGNORECASE)
    return tif_path.parent / f"{stem}.json"


def _parse_ome_xml(xml_str: str) -> dict | None:
    if "<" not in xml_str or ("OME" not in xml_str and "Pixels" not in xml_str):
        return None
    try:
        root = ET.fromstring(xml_str.strip())
    except ET.ParseError:
        return None

    pixels_el = None
    for el in root.iter():
        if _strip_ns(el.tag) == "Pixels":
            pixels_el = el
            break
    if pixels_el is None:
        return None

    px_x = _ci_get(pixels_el.attrib, "PhysicalSizeX")
    if px_x is None:
        return None
    px_unit = _ci_get(pixels_el.attrib, "PhysicalSizeXUnit", "µm")
    sig_bits = _ci_get(pixels_el.attrib, "SignificantBits", 16)

    channels = []
    for ch in pixels_el:
        if _strip_ns(ch.tag) == "Channel":
            cname = _ci_get(ch.attrib, "Name")
            ewl = _ci_get(ch.attrib, "EmissionWavelength")
            if cname is not None and ewl is not None:
                channels.append({"name": str(cname), "emission_nm": float(ewl)})

    # Check optional TiffData IFD -> FirstC mapping
    ifd_for_c: dict[int, int] = {}
    for td in pixels_el:
        if _strip_ns(td.tag) == "TiffData":
            fc = _ci_get(td.attrib, "FirstC")
            ifd = _ci_get(td.attrib, "IFD")
            if fc is not None and ifd is not None:
                ifd_for_c[int(fc)] = int(ifd)

    return {
        "pixel_size_um": float(px_x) * _unit_to_um_factor(px_unit),
        "bit_depth": int(sig_bits),
        "channels": channels,
        "ifd_for_c": ifd_for_c,
    }


def _parse_companion_json(json_path: pathlib.Path) -> dict:
    raw = json.loads(json_path.read_text(encoding="utf-8-sig"))
    px_x = _ci_get(raw, "PhysicalSizeX")
    if px_x is None:
        raise ValueError(f"Missing PhysicalSizeX in {json_path}")
    px_unit = _ci_get(raw, "PhysicalSizeXUnit", "µm")
    sig_bits = _ci_get(raw, "SignificantBits", 16)
    ch_list = _ci_get(raw, "Channels", [])
    channels = []
    for ch in ch_list:
        cname = _ci_get(ch, "Name")
        ewl = _ci_get(ch, "EmissionWavelength")
        channels.append({"name": str(cname), "emission_nm": float(ewl)})
    return {
        "pixel_size_um": float(px_x) * _unit_to_um_factor(px_unit),
        "bit_depth": int(sig_bits),
        "channels": channels,
        "ifd_for_c": {},
    }


def load_sample(sample_spec: dict, input_dir: pathlib.Path) -> dict:
    """Load multi-page 16-bit grayscale TIFF and its metadata (OME-XML or companion JSON)."""
    tif_path = input_dir / sample_spec["file"]
    if not tif_path.exists():
        raise FileNotFoundError(f"Missing TIFF file: {tif_path}")

    with Image.open(tif_path) as im:
        desc = ""
        if hasattr(im, "tag_v2") and 270 in im.tag_v2:
            val = im.tag_v2[270]
            desc = val.decode("utf-8", errors="replace") if isinstance(val, bytes) else str(val)

        meta = _parse_ome_xml(desc)
        if meta is None:
            jpath = _companion_json_path(tif_path)
            if not jpath.exists():
                raise FileNotFoundError(f"No OME-XML in {tif_path.name} and companion JSON not found: {jpath}")
            meta = _parse_companion_json(jpath)

        n_frames = getattr(im, "n_frames", 1)
        pages = []
        for idx in range(n_frames):
            im.seek(idx)
            arr = np.array(im)
            if arr.ndim == 3:
                arr = arr[:, :, 0]
            pages.append(arr.astype(np.float64))

    channels = meta["channels"]
    ifd_for_c = meta.get("ifd_for_c") or {}
    if len(channels) > len(pages):
        raise ValueError(f"{tif_path.name}: metadata lists {len(channels)} channels but TIFF has {len(pages)} frames")

    frames_by_name: dict[str, np.ndarray] = {}
    wl_by_name: dict[str, float] = {}
    for c_idx, ch in enumerate(channels):
        frame_idx = ifd_for_c.get(c_idx, c_idx)
        frames_by_name[ch["name"]] = pages[frame_idx]
        wl_by_name[ch["name"]] = float(ch["emission_nm"])

    h, w = pages[0].shape
    return {
        "name": str(sample_spec["name"]),
        "file": str(sample_spec["file"]),
        "pixel_size_um": float(meta["pixel_size_um"]),
        "bit_depth": int(meta["bit_depth"]),
        "width_px": int(w),
        "height_px": int(h),
        "frames": frames_by_name,
        "wavelengths": wl_by_name,
    }


def channel_pseudocolor(emission_nm: float) -> np.ndarray:
    """Journal-compliant colorblind-safe pseudocolor by emission wavelength."""
    if emission_nm < 490.0:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)  # Blue
    if emission_nm < 560.0:
        return np.array([0.0, 1.0, 0.0], dtype=np.float64)  # Green
    if emission_nm < 640.0:
        return np.array([1.0, 0.0, 1.0], dtype=np.float64)  # Magenta (no red!)
    return np.array([1.0, 1.0, 1.0], dtype=np.float64)  # Gray-white


def choose_scale_bar(width_px: int, pixel_size_um: float) -> tuple[float, float, str]:
    """Select clean 1/2/5 x 10^n scale bar covering 8%-40% of image width.

    Returns (length_um, length_px, label_text).
    """
    fov_um = width_px * pixel_size_um
    target_um = 0.20 * fov_um
    cands = []
    for exp in range(-3, 5):
        for mult in (1, 2, 5):
            val_um = mult * (10.0 ** exp)
            frac = val_um / fov_um
            if 0.09 <= frac <= 0.38:
                cands.append(val_um)
    if not cands:
        for exp in range(-3, 5):
            for mult in (1, 2, 5):
                val_um = mult * (10.0 ** exp)
                frac = val_um / fov_um
                if 0.08 <= frac <= 0.40:
                    cands.append(val_um)
    best_um = min(cands, key=lambda v: abs(math.log(v / target_um)))
    length_px = best_um / pixel_size_um
    if best_um >= 1.0:
        label = f"{int(round(best_um))} \u00b5m"
    else:
        label = f"{int(round(best_um * 1000.0))} nm"
    return best_um, length_px, label


def compute_global_lut(samples: list[dict], ordered_channels: list[tuple[str, float]]) -> dict[str, tuple[int, int]]:
    """Compute one shared linear [display_min, display_max] per channel across all samples.

    Guarantees display_min <= pooled median and display_max >= pooled 99th percentile.
    """
    lut: dict[str, tuple[int, int]] = {}
    for cname, _ in ordered_channels:
        pooled = np.concatenate([s["frames"][cname].ravel() for s in samples])
        med = float(np.median(pooled))
        p99 = float(np.percentile(pooled, 99.0))
        p998 = float(np.percentile(pooled, 99.8))
        pmin = float(np.min(pooled))
        pmax = float(np.max(pooled))

        dmin = int(math.floor(med))
        dmax = int(math.ceil(max(p99, p998)))
        if dmax <= dmin:
            dmin = int(math.floor(pmin))
            dmax = max(dmin + 1, int(math.ceil(pmax)))
        # Double-verify hard inequalities
        if dmin > med:
            dmin = int(math.floor(med))
        if dmax < p99:
            dmax = int(math.ceil(p99))
        if dmax <= dmin:
            dmax = dmin + 1
        lut[cname] = (dmin, dmax)
    return lut


def build_figure(input_dir: pathlib.Path, output_dir: pathlib.Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    fig_spec = json.loads((input_dir / "figure.json").read_text(encoding="utf-8-sig"))
    width_cm = float(fig_spec["width_cm"])
    sample_specs = fig_spec["samples"]
    if not sample_specs:
        raise ValueError("figure.json contains no samples")

    samples = [load_sample(sp, input_dir) for sp in sample_specs]

    # Sort channels by ascending emission wavelength (verify consistency across samples)
    ch_names_ref = set(samples[0]["frames"].keys())
    for s in samples[1:]:
        if set(s["frames"].keys()) != ch_names_ref:
            raise ValueError(f"Channel set mismatch in sample {s['name']}: {set(s['frames'].keys())} vs {ch_names_ref}")

    ordered_channels = sorted(
        [(cname, samples[0]["wavelengths"][cname]) for cname in ch_names_ref],
        key=lambda x: (x[1], x[0]),
    )
    n_ch = len(ordered_channels)
    has_merge = n_ch >= 2
    n_cols = n_ch + (1 if has_merge else 0)
    n_rows = len(samples)

    lut = compute_global_lut(samples, ordered_channels)

    # Typography strictly within 6-8 pt (Arial)
    plt.rcParams.update({
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial"],
        "image.composite_image": False,
    })

    # Choose header & label font sizes within [6.0, 8.0] pt
    narrow = width_cm < 12.0
    ch_fs = 6.2 if (narrow and n_cols >= 4) else 7.0
    name_fs = 6.5 if narrow else 7.5
    sb_fs = 6.2 if (narrow and n_cols >= 3) else 6.8

    # Exact physical geometry in cm (so SVG width == width_cm and image aspect ratio error == 0.00%)
    left_cm = 0.55 if narrow else 0.72
    right_cm = 0.12
    top_cm = 0.52 if narrow else 0.58
    bottom_cm = 0.12
    gap_x_cm = 0.10 if narrow else 0.16
    gap_y_cm = 0.12 if narrow else 0.18

    usable_w_cm = width_cm - left_cm - right_cm - (n_cols - 1) * gap_x_cm
    col_w_cm = usable_w_cm / n_cols
    row_h_cm = [col_w_cm * (s["height_px"] / s["width_px"]) for s in samples]
    height_cm = top_cm + sum(row_h_cm) + (n_rows - 1) * gap_y_cm + bottom_cm

    fig = plt.figure(figsize=(width_cm / 2.54, height_cm / 2.54), facecolor="white")

    # Column center x positions in figure fraction
    col_x0_cm = [left_cm + c * (col_w_cm + gap_x_cm) for c in range(n_cols)]

    # Top-down row y positions (matplotlib y=0 is bottom, y=1 is top)
    row_y0_cm = []
    cur_top = height_cm - top_cm
    for r in range(n_rows):
        cur_top -= row_h_cm[r]
        row_y0_cm.append(cur_top)
        cur_top -= gap_y_cm

    # Draw channel column headers
    header_y_frac = (height_cm - top_cm + (0.14 if narrow else 0.16)) / height_cm
    for k, (cname, _) in enumerate(ordered_channels, 1):
        cx_frac = (col_x0_cm[k - 1] + 0.5 * col_w_cm) / width_cm
        # If header text is wide on a narrow column, wrap cleanly onto 2 lines to prevent neighbor overlap
        disp_name = cname
        if narrow and n_cols >= 4 and len(cname) > 12 and " " in cname:
            mid = len(cname) // 2
            spaces = [m.start() for m in re.finditer(" ", cname)]
            split_at = min(spaces, key=lambda idx: abs(idx - mid))
            disp_name = cname[:split_at] + "\n" + cname[split_at + 1 :]
        fig.text(
            cx_frac,
            header_y_frac,
            disp_name,
            fontsize=ch_fs,
            fontweight="bold",
            ha="center",
            va="bottom",
            color="#000000",
            gid=f"chlabel-{k}",
        )

    if has_merge:
        cx_frac = (col_x0_cm[n_cols - 1] + 0.5 * col_w_cm) / width_cm
        fig.text(
            cx_frac,
            header_y_frac,
            "Merge",
            fontsize=ch_fs,
            fontweight="bold",
            ha="center",
            va="bottom",
            color="#000000",
            gid="chlabel-merge",
        )

    # Render each sample row
    info_samples = []
    for i, s in enumerate(samples, 1):
        r = i - 1
        h_px, w_px = s["height_px"], s["width_px"]
        y0_frac = row_y0_cm[r] / height_cm
        h_frac = row_h_cm[r] / height_cm
        w_frac = col_w_cm / width_cm

        # Sample label on the left (vertical centered so it never clips or overlaps images)
        fig.text(
            (left_cm * 0.45) / width_cm,
            y0_frac + 0.5 * h_frac,
            s["name"],
            fontsize=name_fs,
            fontweight="bold",
            ha="center",
            va="center",
            rotation=90,
            color="#000000",
            gid=f"name-{i}",
        )

        merge_accum = np.zeros((h_px, w_px, 3), dtype=np.float64) if has_merge else None
        last_ax = None
        ch_info_list = []

        for k, (cname, ewl) in enumerate(ordered_channels, 1):
            dmin, dmax = lut[cname]
            ch_info_list.append({"name": cname, "display_min": int(dmin), "display_max": int(dmax)})
            raw = s["frames"][cname]
            norm = np.clip((raw - dmin) / float(dmax - dmin), 0.0, 1.0)
            gray_u8 = np.clip(np.round(norm * 255.0), 0, 255).astype(np.uint8)
            gray_rgb = np.stack([gray_u8, gray_u8, gray_u8], axis=-1)

            x0_frac = col_x0_cm[k - 1] / width_cm
            ax = fig.add_axes([x0_frac, y0_frac, w_frac, h_frac])
            ax.imshow(
                gray_rgb,
                interpolation="none",
                aspect="equal",
                origin="upper",
                extent=(0.0, float(w_px), float(h_px), 0.0),
                gid=f"img-{i}-{k}",
            )
            ax.set_xlim(0.0, float(w_px))
            ax.set_ylim(float(h_px), 0.0)
            ax.set_axis_off()
            last_ax = ax

            if has_merge and merge_accum is not None:
                pcol = channel_pseudocolor(ewl)
                merge_accum += norm[:, :, None] * pcol[None, None, :]

        if has_merge and merge_accum is not None:
            merge_u8 = np.clip(np.round(np.clip(merge_accum, 0.0, 1.0) * 255.0), 0, 255).astype(np.uint8)
            x0_frac = col_x0_cm[n_cols - 1] / width_cm
            ax_m = fig.add_axes([x0_frac, y0_frac, w_frac, h_frac])
            ax_m.imshow(
                merge_u8,
                interpolation="none",
                aspect="equal",
                origin="upper",
                extent=(0.0, float(w_px), float(h_px), 0.0),
                gid=f"merge-{i}",
            )
            ax_m.set_xlim(0.0, float(w_px))
            ax_m.set_ylim(float(h_px), 0.0)
            ax_m.set_axis_off()
            last_ax = ax_m

        # Draw exact physical scale bar inside last_ax (Merge if present, else single channel)
        _, bar_px, bar_label = choose_scale_bar(w_px, s["pixel_size_um"])
        pad_x = max(8.0, 0.05 * w_px)
        pad_y = max(8.0, 0.05 * h_px)
        bar_h_px = max(3.0, 0.022 * h_px)
        bar_x0 = w_px - pad_x - bar_px
        bar_y0 = h_px - pad_y - bar_h_px
        rect = Rectangle(
            (bar_x0, bar_y0),
            bar_px,
            bar_h_px,
            facecolor="#ffffff",
            edgecolor="none",
            linewidth=0.0,
            gid=f"scalebar-{i}",
            zorder=5,
        )
        last_ax.add_patch(rect)
        last_ax.text(
            bar_x0 + 0.5 * bar_px,
            bar_y0 - max(3.0, 0.018 * h_px),
            bar_label,
            color="#ffffff",
            fontsize=sb_fs,
            fontweight="bold",
            ha="center",
            va="bottom",
            gid=f"scalelabel-{i}",
            zorder=6,
        )

        info_samples.append({
            "name": s["name"],
            "pixel_size_um": s["pixel_size_um"],
            "bit_depth": s["bit_depth"],
            "channels": ch_info_list,
        })

    # Export SVG, PDF, PNG (300 dpi) — no bbox_inches='tight' so physical width == width_cm exactly
    out_svg = output_dir / "figure.svg"
    out_pdf = output_dir / "figure.pdf"
    out_png = output_dir / "figure.png"
    out_info = output_dir / "figure_info.json"

    # Compute high enough savefig dpi for SVG/PDF rasterization fallback, though interpolation='none' embeds native px!
    fig.savefig(out_svg, format="svg", dpi=300)
    fig.savefig(out_pdf, format="pdf", dpi=300)
    fig.savefig(out_png, format="png", dpi=300)
    plt.close(fig)

    info_doc = {"samples": info_samples}
    out_info.write_text(json.dumps(info_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return info_doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build publication-ready fluorescence microscopy panel figure.")
    parser.add_argument("input_dir", type=pathlib.Path, help="Input directory containing figure.json and TIFF files")
    parser.add_argument("output_dir", type=pathlib.Path, help="Output directory for figure.svg, figure.pdf, figure.png, figure_info.json")
    args = parser.parse_args(argv)

    info = build_figure(args.input_dir, args.output_dir)
    print(f"Built fluorescence panel for {len(info['samples'])} sample(s) -> {args.output_dir}")
    for s in info["samples"]:
        chs = ", ".join(f"{c['name']}[{c['display_min']}..{c['display_max']}]" for c in s["channels"])
        print(f"  - {s['name']}: px={s['pixel_size_um']} um, {s['bit_depth']}-bit | {chs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
