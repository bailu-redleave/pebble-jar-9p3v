#!/usr/bin/env python3
"""XRD figure self-audit and surgical repair tool (S01).

Usage:
    python fix_figure.py <figure_package_dir> <output_dir>

Reads figure.svg, figure.png, and data.json from <figure_package_dir>,
audits all journal formatting & data consistency rules, repairs only defective
elements while keeping all valid elements, canvas dimensions, IDs, curves, and
card sticks untouched, re-exports figure.png at >= 300 dpi, and writes
figure.svg, figure.png, and issues.json into <output_dir>.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from collections import Counter
from contextlib import redirect_stdout
from decimal import Decimal, ROUND_HALF_UP
import json
import math
import pathlib
import re
import warnings

warnings.simplefilter("ignore")
try:
    from lxml import etree
except ImportError as exc:
    raise SystemExit(f"Missing required dependency lxml: {exc}")

try:
    import numpy as np
except ImportError as exc:
    raise SystemExit(f"Missing required dependency numpy: {exc}")

try:
    from PIL import Image
except ImportError as exc:
    raise SystemExit(f"Missing required dependency Pillow: {exc}")

try:
    with redirect_stdout(sys.stderr):
        import pymupdf
except ImportError:
    try:
        with redirect_stdout(sys.stderr):
            import fitz as pymupdf  # type: ignore[no-redef]
    except ImportError as exc:
        raise SystemExit(f"Missing required dependency pymupdf: {exc}")

SVG_NS = "http://www.w3.org/2000/svg"
NSMAP = {"svg": SVG_NS}

# Complete periodic table of IUPAC element symbols (case-sensitive)
ELEMENTS = {
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca",
    "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr",
    "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
    "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd",
    "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb",
    "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
    "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th",
    "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm",
    "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds",
    "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
}

HOMONUCLEAR_ALLOWED = {"O2", "N2", "H2", "F2", "Cl2", "Br2", "I2", "O3", "P4", "S8", "C60", "C70"}

SUB_UNICODE_TO_ASCII = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋", "0123456789+-")
SUB_UNICODE_CHARS = set("₀₁₂₃₄₅₆₇₈₉")

CARD_ID_RE = re.compile(
    r"(?:PDF|JCPDS|ICDD|ICSD|COD)\s*(?:#|No\.?|card)?\s*[\d][\d\-]*",
    re.IGNORECASE,
)

NAMED_COLORS = {
    "black": "#000000",
    "white": "#ffffff",
    "red": "#ff0000",
    "green": "#008000",
    "blue": "#0000ff",
    "gray": "#808080",
    "grey": "#808080",
    "orange": "#ffa500",
    "purple": "#800080",
    "cyan": "#00ffff",
    "magenta": "#ff00ff",
    "yellow": "#ffff00",
    "brown": "#a52a2a",
    "navy": "#000080",
    "teal": "#008080",
}


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_style(style_str: str | None) -> dict[str, str]:
    res: dict[str, str] = {}
    if not style_str:
        return res
    for part in style_str.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            res[k.strip().lower()] = v.strip()
    return res


def format_style(style_dict: dict[str, str]) -> str:
    return "; ".join(f"{k}: {v}" for k, v in style_dict.items() if v != "")


def normalize_color(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip().lower()
    if s in ("none", "transparent", "inherit", "currentcolor"):
        return None
    if s in NAMED_COLORS:
        return NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            return "#" + "".join(c * 2 for c in h)
        if len(h) == 6:
            return "#" + h
        if len(h) == 8:
            return "#" + h[:6]
    m = re.match(r"rgb\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*\)", s)
    if m:
        r, g, b = [max(0, min(255, int(round(float(x))))) for x in m.groups()]
        return f"#{r:02x}{g:02x}{b:02x}"
    return s


def parse_length_pt(val: str | None) -> float | None:
    if not val:
        return None
    m = re.match(r"^\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)\s*$", str(val))
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("", "px", "pt"):
        return num
    if unit == "cm":
        return num / 2.54 * 72.0
    if unit == "mm":
        return num / 25.4 * 72.0
    if unit == "in":
        return num * 72.0
    return num


def round_1dec(val: float) -> str:
    d = Decimal(str(val)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{d:.1f}"


def parse_chemical_token(token: str) -> list[tuple[str, bool]] | None:
    """Parse a single token as a chemical formula into (segment, is_sub) runs.

    Returns None if the token is not a chemical formula requiring subscripts.
    """
    if not token:
        return None
    # Reject tokens containing lowercase-start prefixes or pure digits
    if not re.search(r"[A-Z]", token) or not re.search(r"\d", token):
        return None
    # Reject crystal-phase prefixes like 1T, 2H, 3R, P2, O3 when standalone
    if re.fullmatch(r"(?:\d+[A-Za-z]|[PO]\d)", token):
        return None

    # Allow optional leading molar multiplier (e.g. 5H2O -> '5' is normal)
    idx = 0
    n = len(token)
    runs: list[tuple[str, bool]] = []
    if idx < n and token[idx].isdigit():
        j = idx
        while j < n and (token[j].isdigit() or token[j] == "."):
            j += 1
        # A leading number followed immediately by a formula like 5H2O or 2TiO2
        runs.append((token[idx:j], False))
        idx = j

    elem_count = 0
    distinct_elems: list[str] = []
    has_sub = False
    paren_depth = 0
    last_was_atom_or_close = False

    while idx < n:
        ch = token[idx]
        if ch in "([":
            paren_depth += 1
            runs.append((ch, False))
            idx += 1
            last_was_atom_or_close = False
        elif ch in ")]":
            if paren_depth <= 0:
                return None
            paren_depth -= 1
            runs.append((ch, False))
            idx += 1
            last_was_atom_or_close = True
        elif ch.isupper():
            # Try 2-letter element first, then 1-letter
            sym = None
            if idx + 1 < n and token[idx + 1].islower():
                cand = token[idx : idx + 2]
                if cand in ELEMENTS:
                    sym = cand
            if sym is None and ch in ELEMENTS:
                sym = ch
            if sym is None:
                return None
            elem_count += 1
            distinct_elems.append(sym)
            runs.append((sym, False))
            idx += len(sym)
            last_was_atom_or_close = True
        elif ch.isdigit() and last_was_atom_or_close:
            j = idx
            dot_seen = False
            while j < n and (token[j].isdigit() or (token[j] == "." and not dot_seen and j + 1 < n and token[j + 1].isdigit())):
                if token[j] == ".":
                    dot_seen = True
                j += 1
            num_str = token[idx:j]
            runs.append((num_str, True))
            has_sub = True
            idx = j
            last_was_atom_or_close = False
        else:
            return None

    if paren_depth != 0 or not has_sub:
        return None

    # Guard against sample labels like S1, S2, C1, N1, P1, Co1, In1
    if elem_count == 1:
        # Only accept known homonuclear species (O2, N2, H2, S8, C60, ...)
        # or decimal stoichiometry (rare for single element, reject integer <= 9)
        if token in HOMONUCLEAR_ALLOWED:
            return runs
        return None

    # Guard against two-letter English words + digit that accidentally parse as two 1-letter elements (e.g. No1, In1 handled above; On1, As1)
    # Check: if token ends with single '1' and has only lowercase second letter? Already handled by 2-letter greedy match!
    # Also guard against common non-chemical labels like "No1", "Co1", "Si1" (elem_count==1 already rejected!)
    return runs


def segment_chemical_text(text: str) -> list[tuple[str, bool]]:
    """Split arbitrary text into merged (segment, is_subscript) runs.

    Card IDs (PDF#..., JCPDS..., ICSD..., COD...) and non-formula tokens are
    preserved as non-subscript.
    """
    if not text:
        return []
    # Find protected card-ID spans
    protected: list[tuple[int, int]] = [(m.start(), m.end()) for m in CARD_ID_RE.finditer(text)]

    def is_protected(start: int, end: int) -> bool:
        for ps, pe in protected:
            if start < pe and end > ps:
                return True
        return False

    # Tokenize by delimiters while keeping delimiters verbatim
    raw_runs: list[tuple[str, bool]] = []
    pos = 0
    for m in re.finditer(r"[^\s/@+,;·•\-–—:]+", text):
        s, e = m.start(), m.end()
        if s > pos:
            raw_runs.append((text[pos:s], False))
        tok = m.group(0)
        if is_protected(s, e):
            raw_runs.append((tok, False))
        else:
            # Handle optional outer punctuation like "(In2O3)" or "In2O3,"
            lead = ""
            trail = ""
            core = tok
            # Strip unbalanced leading/trailing parens or punctuation
            while core and core[0] in "([" and core.count("(") > core.count(")"):
                lead += core[0]
                core = core[1:]
            while core and core[-1] in ".,;:" :
                trail = core[-1] + trail
                core = core[:-1]
            while core and core[-1] in ")]" and core.count(")") > core.count("("):
                trail = core[-1] + trail
                core = core[:-1]
            parsed = parse_chemical_token(core)
            if parsed is not None:
                if lead:
                    raw_runs.append((lead, False))
                raw_runs.extend(parsed)
                if trail:
                    raw_runs.append((trail, False))
            else:
                raw_runs.append((tok, False))
        pos = e
    if pos < len(text):
        raw_runs.append((text[pos:], False))

    # Merge adjacent runs with the same is_sub flag
    merged: list[tuple[str, bool]] = []
    for seg, is_sub in raw_runs:
        if not seg:
            continue
        if merged and merged[-1][1] == is_sub:
            merged[-1] = (merged[-1][0] + seg, is_sub)
        else:
            merged.append((seg, is_sub))
    return merged


def expected_sub_mask(text: str) -> list[bool]:
    mask: list[bool] = []
    for seg, is_sub in segment_chemical_text(text):
        mask.extend([is_sub] * len(seg))
    return mask


# Cache for PyMuPDF text width measurements
_MEASURE_CACHE: dict[tuple[str, float, str], float] = {}


def measure_text_width(text: str, fontsize: float, fontname: str = "Arial") -> float:
    key = (text, round(fontsize, 3), fontname)
    if key in _MEASURE_CACHE:
        return _MEASURE_CACHE[key]
    if not text:
        return 0.0
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    svg_full = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="600pt" height="50pt" viewBox="0 0 600 50">'
        f'<text style="font-size: {fontsize}px; font-family: \'{fontname}\'; text-anchor: start" x="10" y="25">M{esc}M</text></svg>'
    )
    svg_mm = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="600pt" height="50pt" viewBox="0 0 600 50">'
        f'<text style="font-size: {fontsize}px; font-family: \'{fontname}\'; text-anchor: start" x="10" y="25">MM</text></svg>'
    )
    d1 = pymupdf.open(stream=svg_full.encode("utf-8"), filetype="svg")
    d2 = pymupdf.open(stream=svg_mm.encode("utf-8"), filetype="svg")
    sp1 = [sp for b in d1[0].get_text("dict")["blocks"] for ln in b.get("lines", []) for sp in ln["spans"]]
    sp2 = [sp for b in d2[0].get_text("dict")["blocks"] for ln in b.get("lines", []) for sp in ln["spans"]]
    w1 = (sp1[-1]["bbox"][2] - sp1[0]["bbox"][0]) if sp1 else 0.0
    w2 = (sp2[-1]["bbox"][2] - sp2[0]["bbox"][0]) if sp2 else 0.0
    d1.close()
    d2.close()
    w = max(0.0, w1 - w2)
    _MEASURE_CACHE[key] = w
    return w


def parse_path_points(d_str: str) -> list[tuple[float, float]]:
    """Extract polyline vertices from an SVG path d string (M/L/H/V commands)."""
    tokens = re.findall(r"[MLHVZmlhvz]|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", d_str or "")
    pts: list[tuple[float, float]] = []
    i = 0
    cmd = None
    cx = cy = 0.0
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in ("Z", "z"):
                continue
        if cmd == "M":
            cx, cy = float(tokens[i]), float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
            cmd = "L"
        elif cmd == "m":
            cx += float(tokens[i])
            cy += float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
            cmd = "l"
        elif cmd == "L":
            cx, cy = float(tokens[i]), float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
        elif cmd == "l":
            cx += float(tokens[i])
            cy += float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
        elif cmd == "H":
            cx = float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "h":
            cx += float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "V":
            cy = float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "v":
            cy += float(tokens[i])
            pts.append((cx, cy))
            i += 1
        else:
            break
    return pts


def render_isolated_group_mask(
    svg_w: float,
    svg_h: float,
    elements: list[etree._Element],
    defs_el: etree._Element | None,
    scale: float = 4.0,
) -> tuple[np.ndarray, tuple[float, float, float, float] | None]:
    """Render selected SVG elements onto a white canvas and return (ink_bool_mask, tight_ink_bbox_pt)."""
    tmp_root = etree.Element(
        f"{{{SVG_NS}}}svg",
        nsmap={None: SVG_NS},
        width=f"{svg_w}pt",
        height=f"{svg_h}pt",
        viewBox=f"0 0 {svg_w} {svg_h}",
    )
    tmp_root.attrib["stroke-linejoin"] = "round"
    if defs_el is not None:
        tmp_root.append(etree.fromstring(etree.tostring(defs_el)))
    # White background
    bg = etree.SubElement(tmp_root, f"{{{SVG_NS}}}rect", x="0", y="0", width=str(svg_w), height=str(svg_h), fill="#ffffff")
    _ = bg
    for el in elements:
        tmp_root.append(etree.fromstring(etree.tostring(el)))
    svg_bytes = etree.tostring(tmp_root, encoding="utf-8")
    dpi = int(round(72.0 * scale))
    doc = pymupdf.open(stream=svg_bytes, filetype="svg")
    pm = doc[0].get_pixmap(dpi=dpi, alpha=False)
    arr = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width, 3)
    doc.close()
    ink = np.any(arr < 245, axis=2)
    ys, xs = np.where(ink)
    if len(xs) == 0:
        return ink, None
    sx = svg_w / pm.width
    sy = svg_h / pm.height
    bbox = (float(xs.min()) * sx, float(ys.min()) * sy, float(xs.max() + 1) * sx, float(ys.max() + 1) * sy)
    return ink, bbox


def inspect_group_text_via_pymupdf(
    svg_w: float,
    svg_h: float,
    g_el: etree._Element,
    defs_el: etree._Element | None,
) -> dict:
    """Render an isolated text <g> via PyMuPDF to get exact visual reading-order chars, sizes, origins, and colors."""
    # Expand viewBox slightly to catch out-of-canvas text too!
    pad = 100.0
    tmp_root = etree.Element(
        f"{{{SVG_NS}}}svg",
        nsmap={None: SVG_NS},
        width=f"{svg_w + 2 * pad}pt",
        height=f"{svg_h + 2 * pad}pt",
        viewBox=f"{-pad} {-pad} {svg_w + 2 * pad} {svg_h + 2 * pad}",
    )
    if defs_el is not None:
        tmp_root.append(etree.fromstring(etree.tostring(defs_el)))
    tmp_root.append(etree.fromstring(etree.tostring(g_el)))
    svg_bytes = etree.tostring(tmp_root, encoding="utf-8")
    doc = pymupdf.open(stream=svg_bytes, filetype="svg")
    page = doc[0]
    raw = page.get_text("rawdict")
    doc.close()

    chars = []
    for b in raw.get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            dir_vec = ln.get("dir", (1.0, 0.0))
            for sp in ln.get("spans", []):
                sp_size = float(sp["size"])
                sp_color = f"#{int(sp['color']):06x}"
                sp_font = sp.get("font", "Arial")
                for ch in sp.get("chars", []):
                    c = ch["c"]
                    ox, oy = ch["origin"]
                    bx0, by0, bx1, by1 = ch["bbox"]
                    # Convert back from padded coords to original SVG coords
                    chars.append({
                        "c": c,
                        "ox": ox - pad,
                        "oy": oy - pad,
                        "bbox": (bx0 - pad, by0 - pad, bx1 - pad, by1 - pad),
                        "size": sp_size,
                        "color": sp_color,
                        "font": sp_font,
                        "dir": dir_vec,
                    })

    if not chars:
        return {
            "text": "",
            "chars": [],
            "base_size": None,
            "base_y": None,
            "base_x": None,
            "is_vertical": False,
            "sub_mask": [],
            "color": "#000000",
            "raw_bbox": None,
        }

    # Detect vertical text (e.g. rotated -90 deg ylabel)
    avg_dx = sum(abs(c["dir"][0]) for c in chars) / len(chars)
    avg_dy = sum(abs(c["dir"][1]) for c in chars) / len(chars)
    is_vertical = avg_dy > avg_dx

    if is_vertical:
        # Rotated -90 deg reads bottom-to-top (decreasing y)
        chars.sort(key=lambda c: -c["oy"])
    else:
        # Normal horizontal text reads left-to-right (increasing x)
        chars.sort(key=lambda c: c["ox"])

    # Determine base font size (largest common size, ignoring subscripts)
    non_space_sizes = [round(c["size"], 2) for c in chars if not c["c"].isspace()]
    if non_space_sizes:
        max_sz = max(non_space_sizes)
        # Base size is the mode among sizes >= 0.88 * max_sz
        top_sizes = [s for s in non_space_sizes if s >= 0.88 * max_sz]
        base_size = Counter(top_sizes).most_common(1)[0][0]
    else:
        base_size = round(chars[0]["size"], 2)

    # Determine base baseline y (for horizontal) or x (for vertical)
    base_chars = [c for c in chars if not c["c"].isspace() and abs(c["size"] - base_size) <= 0.3]
    if not base_chars:
        base_chars = chars
    base_y = float(np.median([c["oy"] for c in base_chars]))
    base_x = float(np.median([c["ox"] for c in base_chars]))

    # Classify each character as subscript or normal
    sub_mask: list[bool] = []
    for c in chars:
        ch = c["c"]
        if ch in SUB_UNICODE_CHARS:
            sub_mask.append(True)
        elif not is_vertical and (c["size"] < base_size * 0.86) and (c["oy"] > base_y + base_size * 0.05):
            sub_mask.append(True)
        elif not is_vertical and (c["oy"] > base_y + base_size * 0.14):
            sub_mask.append(True)
        else:
            sub_mask.append(False)

    # Normalize nbsp to regular space
    text = "".join(" " if c["c"] == "\u00a0" else c["c"] for c in chars)
    # Strip leading/trailing whitespace along with sub_mask
    l_trim = len(text) - len(text.lstrip())
    r_trim = len(text) - len(text.rstrip())
    end_idx = len(text) - r_trim if r_trim > 0 else len(text)
    text_stripped = text[l_trim:end_idx]
    mask_stripped = sub_mask[l_trim:end_idx]
    chars_stripped = chars[l_trim:end_idx]

    # Dominant color
    color = Counter(c["color"] for c in chars_stripped if not c["c"].isspace()).most_common(1)
    dom_color = color[0][0] if color else "#000000"

    bx0 = min(c["bbox"][0] for c in chars_stripped)
    by0 = min(c["bbox"][1] for c in chars_stripped)
    bx1 = max(c["bbox"][2] for c in chars_stripped)
    by1 = max(c["bbox"][3] for c in chars_stripped)

    return {
        "text": text_stripped,
        "text_ascii": text_stripped.translate(SUB_UNICODE_TO_ASCII),
        "chars": chars_stripped,
        "base_size": base_size,
        "base_y": base_y,
        "base_x": base_x,
        "is_vertical": is_vertical,
        "sub_mask": mask_stripped,
        "color": dom_color,
        "raw_bbox": (bx0, by0, bx1, by1),
    }


def get_group_anchor_info(g_el: etree._Element, info: dict) -> dict:
    """Extract existing anchor/position/font/color attributes of a named text <g>."""
    text_els = [el for el in g_el.iter() if strip_ns(el.tag) == "text"]
    anchor = "start"
    font_family = "Arial"
    fill = info.get("color") or "#000000"
    x_attr = None
    y_attr = None
    rot_angle = 0.0

    if text_els:
        t0 = text_els[0]
        st = parse_style(t0.attrib.get("style"))
        if "text-anchor" in st:
            anchor = st["text-anchor"]
        elif "text-anchor" in t0.attrib:
            anchor = t0.attrib["text-anchor"]
        if "font-family" in st:
            ff = st["font-family"].strip().strip("'\"")
            if "," in ff:
                ff = ff.split(",")[0].strip().strip("'\"")
            if ff:
                font_family = ff
        if "fill" in st:
            c = normalize_color(st["fill"])
            if c:
                fill = c
        if "x" in t0.attrib:
            x_attr = float(t0.attrib["x"])
        if "y" in t0.attrib:
            y_attr = float(t0.attrib["y"])
        tr = t0.attrib.get("transform", "")
        m_rot = re.search(r"rotate\(\s*([-+]?\d*\.?\d+)", tr)
        if m_rot:
            rot_angle = float(m_rot.group(1))

    # Fallback anchor position from rendered bbox if matplotlib mathtext nested <g transform="translate(...)">
    rb = info.get("raw_bbox")
    if x_attr is None and rb is not None:
        if anchor == "end":
            x_attr = rb[2]
        elif anchor == "middle":
            x_attr = 0.5 * (rb[0] + rb[2])
        else:
            x_attr = rb[0]
    if y_attr is None:
        y_attr = info.get("base_y") if info.get("base_y") is not None else (rb[3] if rb else 0.0)

    return {
        "anchor": anchor,
        "font_family": font_family,
        "fill": fill,
        "x": float(x_attr) if x_attr is not None else 0.0,
        "y": float(y_attr) if y_attr is not None else 0.0,
        "rot_angle": rot_angle,
    }


def rewrite_text_group(
    g_el: etree._Element,
    new_text: str,
    fontsize: float,
    x: float,
    y: float,
    anchor: str,
    fill: str,
    font_family: str = "Arial",
    rot_angle: float = 0.0,
    use_chem_subscripts: bool = False,
) -> None:
    """Replace the text content inside <g id="..."> cleanly, keeping <g id="..."> intact."""
    # Remove all existing child elements (keep XML comments if any? clear all element children)
    for child in list(g_el):
        if isinstance(child.tag, str):
            g_el.remove(child)

    # Clear fill from g_el style if present so text style is authoritative
    if "style" in g_el.attrib:
        gst = parse_style(g_el.attrib["style"])
        if "fill" in gst:
            gst["fill"] = fill
            g_el.attrib["style"] = format_style(gst)

    runs = segment_chemical_text(new_text) if use_chem_subscripts else [(new_text, False)]
    has_sub = any(is_sub for _, is_sub in runs)

    if not has_sub or abs(rot_angle) > 1e-3:
        style_parts = [
            f"font-size: {fontsize:g}px",
            f"font-family: '{font_family}'",
            f"text-anchor: {anchor}",
        ]
        if fill and fill.lower() != "#000000":
            style_parts.append(f"fill: {fill}")
        t_el = etree.SubElement(g_el, f"{{{SVG_NS}}}text")
        t_el.attrib["style"] = "; ".join(style_parts)
        t_el.attrib["x"] = f"{x:.6g}"
        t_el.attrib["y"] = f"{y:.6g}"
        rot_str = f"{rot_angle:g}" if abs(rot_angle) > 1e-3 else "-0"
        t_el.attrib["transform"] = f"rotate({rot_str} {x:.6g} {y:.6g})"
        t_el.text = new_text
        return

    # Horizontal text with chemical subscripts: explicit reading-order <tspan x=... y=...>
    sub_fs = round(fontsize * 0.7, 2)
    widths = [measure_text_width(seg, sub_fs if is_sub else fontsize, font_family) for seg, is_sub in runs]
    total_w = sum(widths)
    if anchor == "end":
        x0 = x - total_w
    elif anchor == "middle":
        x0 = x - total_w / 2.0
    else:
        x0 = x

    dy_sub = round(fontsize * 0.22, 3)
    base_style = f"font-size: {fontsize:g}px; font-family: '{font_family}'; text-anchor: start; fill: {fill}"
    t_el = etree.SubElement(g_el, f"{{{SVG_NS}}}text")
    t_el.attrib["style"] = base_style
    t_el.attrib["x"] = f"{x0:.4f}"
    t_el.attrib["y"] = f"{y:.4f}"

    cx = x0
    for (seg, is_sub), w in zip(runs, widths):
        s_fs = sub_fs if is_sub else fontsize
        sy = y + dy_sub if is_sub else y
        ts = etree.SubElement(t_el, f"{{{SVG_NS}}}tspan")
        ts.attrib["x"] = f"{cx:.4f}"
        ts.attrib["y"] = f"{sy:.4f}"
        ts.attrib["style"] = f"font-size: {s_fs:g}px; font-family: '{font_family}'; fill: {fill}"
        ts.text = seg
        cx += w


def set_group_stroke_color(g_el: etree._Element, color: str) -> None:
    for el in g_el.iter():
        if strip_ns(el.tag) in ("path", "line", "polyline", "rect"):
            st = parse_style(el.attrib.get("style"))
            if "stroke" in st and st["stroke"] != "none":
                st["stroke"] = color
                el.attrib["style"] = format_style(st)
            elif "stroke" in el.attrib and el.attrib["stroke"] != "none":
                el.attrib["stroke"] = color


def set_group_fill_color(g_el: etree._Element, color: str) -> None:
    if "style" in g_el.attrib:
        gst = parse_style(g_el.attrib["style"])
        if "fill" in gst and gst["fill"] != "none":
            gst["fill"] = color
            g_el.attrib["style"] = format_style(gst)
    for el in g_el.iter():
        tag = strip_ns(el.tag)
        if tag in ("g", "text", "tspan"):
            st = parse_style(el.attrib.get("style"))
            if tag in ("text", "tspan") or "fill" in st:
                st["fill"] = color
                el.attrib["style"] = format_style(st)
            if "fill" in el.attrib and el.attrib["fill"] != "none":
                el.attrib["fill"] = color


def get_group_stroke_color(g_el: etree._Element) -> str | None:
    colors = []
    for el in g_el.iter():
        if strip_ns(el.tag) in ("path", "line", "polyline"):
            st = parse_style(el.attrib.get("style"))
            c = normalize_color(st.get("stroke") or el.attrib.get("stroke"))
            if c:
                colors.append(c)
    return Counter(colors).most_common(1)[0][0] if colors else None


def shift_group_position(g_el: etree._Element, dx: float, dy: float) -> None:
    """Shift a text <g> by (dx, dy) in SVG coordinates cleanly."""
    # Check if there is an inner <g transform="translate(...)"> (matplotlib mathtext)
    inner_gs = [c for c in g_el if isinstance(c.tag, str) and strip_ns(c.tag) == "g" and "transform" in c.attrib]
    if inner_gs:
        for ig in inner_gs:
            tr = ig.attrib["transform"]
            m = re.search(r"translate\(\s*([-+]?\d*\.?\d+)\s*[,\s]\s*([-+]?\d*\.?\d+)\s*\)", tr)
            if m:
                tx, ty = float(m.group(1)) + dx, float(m.group(2)) + dy
                ig.attrib["transform"] = tr[: m.start()] + f"translate({tx:.4f} {ty:.4f})" + tr[m.end() :]
            else:
                ig.attrib["transform"] = f"translate({dx:.4f} {dy:.4f}) " + tr
        return

    for el in g_el.iter():
        tag = strip_ns(el.tag)
        if tag == "text":
            if "x" in el.attrib:
                nx = float(el.attrib["x"]) + dx
                el.attrib["x"] = f"{nx:.4f}"
            if "y" in el.attrib:
                ny = float(el.attrib["y"]) + dy
                el.attrib["y"] = f"{ny:.4f}"
            if "transform" in el.attrib:
                tr = el.attrib["transform"]
                m = re.match(r"^\s*rotate\(\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s*\)\s*$", tr)
                if m:
                    ang, rx, ry = m.group(1), float(m.group(2)) + dx, float(m.group(3)) + dy
                    el.attrib["transform"] = f"rotate({ang} {rx:.4f} {ry:.4f})"
            for ts in el:
                if isinstance(ts.tag, str) and strip_ns(ts.tag) == "tspan":
                    if "x" in ts.attrib:
                        ts.attrib["x"] = f"{float(ts.attrib['x']) + dx:.4f}"
                    if "y" in ts.attrib:
                        ts.attrib["y"] = f"{float(ts.attrib['y']) + dy:.4f}"


def get_panel_axes_rect(
    root: etree._Element,
    by_id: dict[str, etree._Element],
    curve_id: str,
    axes_fallback_id: str,
) -> tuple[float, float, float, float] | None:
    """Return (x0, y0, x1, y1) of the panel plot area in SVG user units."""
    clip_id = None
    if curve_id in by_id:
        for el in by_id[curve_id].iter():
            cp = el.attrib.get("clip-path", "")
            m = re.search(r"url\(#([^)]+)\)", cp)
            if m:
                clip_id = m.group(1)
                break
    if clip_id:
        for el in root.iter():
            if strip_ns(el.tag) == "clipPath" and el.attrib.get("id") == clip_id:
                for rect in el:
                    if strip_ns(rect.tag) == "rect":
                        x = float(rect.attrib["x"])
                        y = float(rect.attrib["y"])
                        w = float(rect.attrib["width"])
                        h = float(rect.attrib["height"])
                        return (x, y, x + w, y + h)
    # Fallback: parse axes_1 / axes_2 background patch
    if axes_fallback_id in by_id:
        for el in by_id[axes_fallback_id].iter():
            if strip_ns(el.tag) == "path" and "d" in el.attrib:
                pts = parse_path_points(el.attrib["d"])
                if len(pts) >= 4:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    return (min(xs), min(ys), max(xs), max(ys))
    return None


def fit_x_mapping(
    ax_rect: tuple[float, float, float, float],
    x_range: list[float],
    curve_el: etree._Element | None,
    sample_tt: list[float] | None,
) -> tuple[float, float]:
    """Compute exact (slope, intercept) such that svg_x = slope * two_theta + intercept.

    Cross-validates axes box mapping with actual curve path coordinates.
    """
    x0_r, x1_r = float(x_range[0]), float(x_range[1])
    ax_x0, _, ax_x1, _ = ax_rect
    box_slope = (ax_x1 - ax_x0) / (x1_r - x0_r)
    box_intercept = ax_x0 - box_slope * x0_r

    if curve_el is not None and sample_tt:
        pts = []
        for el in curve_el.iter():
            if strip_ns(el.tag) == "path":
                pts.extend(parse_path_points(el.attrib.get("d", "")))
        if len(pts) == len(sample_tt) and len(pts) >= 5:
            xs = np.array([p[0] for p in pts], dtype=float)
            ts = np.array(sample_tt, dtype=float)
            # Linear least squares
            slope, intercept = np.polyfit(ts, xs, 1)
            pred = slope * ts + intercept
            if np.max(np.abs(pred - xs)) < 0.05:
                return float(slope), float(intercept)
    return float(box_slope), float(box_intercept)


def format_tick_value(val: float, step_hint: float | None = None, peer_decimals: int | None = None) -> str:
    if peer_decimals is not None and peer_decimals > 0:
        return f"{val:.{peer_decimals}f}"
    if abs(val - round(val)) < 1e-3:
        return str(int(round(val)))
    if step_hint is not None and step_hint > 0:
        for dec in (1, 2, 3):
            if abs(val * (10**dec) - round(val * (10**dec))) < 1e-3:
                return f"{val:.{dec}f}"
    return f"{val:.4g}"


def export_png_from_svg(svg_text: str, out_png: pathlib.Path, dpi: int = 600) -> tuple[int, int]:
    patched = svg_text.replace("<svg ", '<svg stroke-linejoin="round" ', 1)
    doc = pymupdf.open(stream=patched.encode("utf-8"), filetype="svg")
    pm = doc[0].get_pixmap(dpi=dpi, alpha=False)
    pm.set_dpi(dpi, dpi)
    pm.save(str(out_png))
    w, h = pm.width, pm.height
    doc.close()
    return w, h


def audit_and_fix(pkg_dir: pathlib.Path, out_dir: pathlib.Path) -> list[dict[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path = pkg_dir / "figure.svg"
    png_path = pkg_dir / "figure.png"
    data_path = pkg_dir / "data.json"

    orig_svg_text = svg_path.read_text(encoding="utf-8")
    data = json.loads(data_path.read_text(encoding="utf-8"))

    parser = etree.XMLParser(remove_blank_text=False)
    root = etree.fromstring(orig_svg_text.encode("utf-8"), parser=parser)

    vb_str = root.attrib.get("viewBox", "")
    vb = [float(v) for v in vb_str.split()] if vb_str else [0.0, 0.0, 235.275591, 365.9]
    svg_w, svg_h = vb[2], vb[3]
    width_pt = parse_length_pt(root.attrib.get("width")) or svg_w
    pt_per_unit = width_pt / svg_w if svg_w > 0 else 1.0

    defs_el = None
    for child in root:
        if isinstance(child.tag, str) and strip_ns(child.tag) == "defs":
            defs_el = child
            break

    by_id: dict[str, etree._Element] = {}
    for el in root.iter():
        if isinstance(el.tag, str) and "id" in el.attrib:
            by_id[el.attrib["id"]] = el

    samples = data.get("samples", [])
    n_samples = len(samples)
    width_cm = float(data.get("width_cm") or (8.3 if data.get("column") == "single" else 17.1))
    xr_a = data["panels"]["a"]["x_range"]
    xr_b = data["panels"]["b"]["x_range"]

    ax_a = get_panel_axes_rect(root, by_id, "curve-a1", "axes_1") or (0.0, 0.0, svg_w, svg_h / 2)
    ax_b = get_panel_axes_rect(root, by_id, "curve-b1", "axes_2") or (0.0, svg_h / 2, svg_w, svg_h)

    s0_tt = samples[0]["two_theta"] if samples else None
    slope_a, inter_a = fit_x_mapping(ax_a, xr_a, by_id.get("curve-a1"), s0_tt)
    slope_b, inter_b = fit_x_mapping(ax_b, xr_b, by_id.get("curve-b1"), None)

    issues: list[dict[str, str]] = []

    def add_issue(element: str, problem: str, fix: str) -> None:
        issues.append({"element": element, "problem": problem, "fix": fix})

    # Inspect all named text groups upfront
    named_text_ids: list[str] = []
    text_info: dict[str, dict] = {}
    text_anchor: dict[str, dict] = {}
    template_text_prefixes = ("panel-", "name-", "legend-", "card-", "plabel-", "xtick-", "xlabel-", "ylabel-")

    for gid, el in by_id.items():
        if strip_ns(el.tag) == "g" and gid.startswith(template_text_prefixes):
            if re.match(r"^xtick_\d+$", gid):
                continue
            has_text = any(isinstance(sub.tag, str) and strip_ns(sub.tag) == "text" for sub in el.iter())
            if has_text:
                named_text_ids.append(gid)
                inf = inspect_group_text_via_pymupdf(svg_w, svg_h, el, defs_el)
                text_info[gid] = inf
                text_anchor[gid] = get_group_anchor_info(el, inf)

    # Track which text groups need rewriting (accumulate reasons cleanly)
    pending_text_edits: dict[str, dict] = {}

    def queue_text_edit(gid: str, **kwargs) -> None:
        cur = pending_text_edits.setdefault(gid, {})
        cur.update(kwargs)

    # ------------------------------------------------------------------
    # 1. Color consistency across each sample i
    # ------------------------------------------------------------------
    sample_colors: dict[int, str] = {}
    sample_color_map: dict[int, dict[str, str]] = {}
    for i in range(1, n_samples + 1):
        cmap: dict[str, str] = {}
        for cid in (f"curve-a{i}", f"curve-b{i}", f"leghandle-{i}", f"sticks-{i}"):
            if cid in by_id:
                c = get_group_stroke_color(by_id[cid])
                if c:
                    cmap[cid] = c
        for cid in (f"name-{i}", f"card-{i}"):
            if cid in by_id and cid in text_info:
                c = text_info[cid]["color"]
                if c:
                    cmap[cid] = c
        # Only check legend-{i} color if it was explicitly colored non-black
        leg_id = f"legend-{i}"
        if leg_id in text_info and text_info[leg_id]["color"] != "#000000":
            cmap[leg_id] = text_info[leg_id]["color"]
        sample_color_map[i] = cmap

    # Determine canonical color for each sample via majority vote (tie-break: curve-a{i})
    for i in range(1, n_samples + 1):
        cmap = sample_color_map[i]
        if not cmap:
            continue
        counts = Counter(cmap.values())
        max_cnt = max(counts.values())
        top_colors = [c for c, cnt in counts.items() if cnt == max_cnt]
        if len(top_colors) == 1:
            canon = top_colors[0]
        else:
            ca = cmap.get(f"curve-a{i}")
            canon = ca if ca in top_colors else top_colors[0]
        sample_colors[i] = canon

    # Fix any element whose color disagrees with canonical sample color
    for i in range(1, n_samples + 1):
        canon = sample_colors.get(i)
        if not canon:
            continue
        cmap = sample_color_map[i]
        for cid, col in cmap.items():
            if col != canon:
                add_issue(
                    cid,
                    f"样品 {i} 的元素颜色为 {col}，与同一样品的其他元素颜色 {canon} 不一致",
                    f"将颜色统一修改为 {canon}",
                )
                if cid.startswith(("curve-", "leghandle-", "sticks-")):
                    set_group_stroke_color(by_id[cid], canon)
                else:
                    set_group_fill_color(by_id[cid], canon)
                    text_info[cid]["color"] = canon
                    text_anchor[cid]["fill"] = canon
                    if cid in pending_text_edits:
                        pending_text_edits[cid]["fill"] = canon

    # ------------------------------------------------------------------
    # 2. Panel labels: panel-a == "(a)", panel-b == "(b)"
    # ------------------------------------------------------------------
    for pid, expected_label in (("panel-a", "(a)"), ("panel-b", "(b)")):
        if pid in text_info:
            actual = text_info[pid]["text_ascii"].strip()
            if actual != expected_label:
                add_issue(
                    pid,
                    f"分图编号写成了 {actual!r}，应为 {expected_label!r}",
                    f"改为 {expected_label}",
                )
                queue_text_edit(pid, text=expected_label, use_chem=False)

    # ------------------------------------------------------------------
    # 3. Sample names (name-{i}, legend-{i}) and card names (card-{i})
    # ------------------------------------------------------------------
    for i, sample in enumerate(samples, 1):
        exp_name = str(sample["name"])
        exp_mask = expected_sub_mask(exp_name)
        needs_sub = any(exp_mask)

        for gid in (f"name-{i}", f"legend-{i}"):
            if gid not in text_info:
                continue
            inf = text_info[gid]
            actual_ascii = inf["text_ascii"].strip()
            if actual_ascii != exp_name:
                add_issue(
                    gid,
                    f"样品名写成了 {actual_ascii!r}，应为 {exp_name!r}",
                    f"改为 {exp_name}" + ("（并按化学式规范设置下标）" if needs_sub else ""),
                )
                queue_text_edit(gid, text=exp_name, use_chem=needs_sub)
            elif needs_sub or any(inf["sub_mask"]):
                # Text matches, check subscript mask exactness
                if len(inf["sub_mask"]) != len(exp_mask) or inf["sub_mask"] != exp_mask:
                    add_issue(
                        gid,
                        f"样品名 {exp_name!r} 的化学式下标格式不符合规范",
                        f"按化学式规范为 {exp_name} 设置元素计量数下标",
                    )
                    queue_text_edit(gid, text=exp_name, use_chem=needs_sub)

        card = sample.get("card")
        cid = f"card-{i}"
        if card and cid in text_info:
            exp_card = str(card["name"])
            exp_cmask = expected_sub_mask(exp_card)
            needs_csub = any(exp_cmask)
            inf = text_info[cid]
            actual_ascii = inf["text_ascii"].strip()
            if actual_ascii != exp_card:
                add_issue(
                    cid,
                    f"卡片名写成了 {actual_ascii!r}，应为 {exp_card!r}",
                    f"改为 {exp_card}" + ("（化学式计量数设为下标，卡片号保持正常字体）" if needs_csub else ""),
                )
                queue_text_edit(cid, text=exp_card, use_chem=needs_csub)
            elif needs_csub or any(inf["sub_mask"]):
                if len(inf["sub_mask"]) != len(exp_cmask) or inf["sub_mask"] != exp_cmask:
                    add_issue(
                        cid,
                        f"卡片名 {exp_card!r} 的化学式下标格式不符合规范（计量数应为下标，卡片号非下标）",
                        f"将 {exp_card} 中化学式计量数设为下标，保持卡片号正常排版",
                    )
                    queue_text_edit(cid, text=exp_card, use_chem=needs_csub)

    # ------------------------------------------------------------------
    # 4. Peak 2θ labels (plabel-{i}-{j})
    # ------------------------------------------------------------------
    for i, sample in enumerate(samples, 1):
        peaks = sample.get("peaks") or []
        for j, pk in enumerate(peaks, 1):
            gid = f"plabel-{i}-{j}"
            if gid not in text_info:
                continue
            exp_str = round_1dec(float(pk))
            actual_ascii = text_info[gid]["text_ascii"].strip()
            if actual_ascii != exp_str:
                add_issue(
                    gid,
                    f"峰位标注为 {actual_ascii!r}，与 data.json 中 {pk}（保留一位小数 {exp_str}）不一致",
                    f"改为 {exp_str}",
                )
                queue_text_edit(gid, text=exp_str, use_chem=False)

    # ------------------------------------------------------------------
    # 5. X-axis ticks (xtick-a{k}, xtick-b{k}) vs curve x-mapping
    # ------------------------------------------------------------------
    for panel_key, slope, inter, xr in (("a", slope_a, inter_a, xr_a), ("b", slope_b, inter_b, xr_b)):
        tick_ids = sorted(
            [gid for gid in text_info if re.fullmatch(rf"xtick-{panel_key}\d+", gid)],
            key=lambda s: int(re.findall(r"\d+", s)[-1]),
        )
        if not tick_ids:
            continue
        # Compute true 2theta at each tick's x position
        true_vals = []
        for tid in tick_ids:
            tx = text_anchor[tid]["x"]
            # Prefer exact tick anchor x; if anchor != middle, use visual center
            if text_anchor[tid]["anchor"] != "middle" and text_info[tid]["raw_bbox"]:
                rb = text_info[tid]["raw_bbox"]
                tx = 0.5 * (rb[0] + rb[2])
            tv = (tx - inter) / slope
            true_vals.append(tv)
        step_hint = float(np.median(np.diff(sorted(true_vals)))) if len(true_vals) >= 2 else (xr[1] - xr[0]) / 5.0
        tol = max(0.01, abs(step_hint) * 0.02)
        # Infer peer decimal precision from already-valid ticks
        valid_decs = []
        for tid, tv in zip(tick_ids, true_vals):
            actual = text_info[tid]["text_ascii"].strip()
            try:
                shown = float(actual.replace("−", "-"))
                if abs(shown - tv) <= tol:
                    valid_decs.append(len(actual.split(".")[1]) if "." in actual else 0)
            except ValueError:
                pass
        peer_dec = Counter(valid_decs).most_common(1)[0][0] if valid_decs and min(valid_decs) == max(valid_decs) else None

        for tid, tv in zip(tick_ids, true_vals):
            actual = text_info[tid]["text_ascii"].strip()
            try:
                shown = float(actual.replace("−", "-"))
            except ValueError:
                shown = None
            if shown is None or abs(shown - tv) > tol:
                exp_tick = format_tick_value(tv, step_hint, peer_decimals=peer_dec)
                add_issue(
                    tid,
                    f"横轴刻度标成了 {actual!r}，该位置对应曲线的实际 2θ 应为 {exp_tick}",
                    f"改为 {exp_tick}",
                )
                queue_text_edit(tid, text=exp_tick, use_chem=False)

    # ------------------------------------------------------------------
    # 6. Font size audit (6-8 pt for all non-subscript text)
    # ------------------------------------------------------------------
    for gid in named_text_ids:
        inf = text_info[gid]
        base_sz = inf.get("base_size")
        if base_sz is None:
            continue
        base_pt = base_sz * pt_per_unit
        if base_pt < 5.95 or base_pt > 8.05:
            # Choose clean target size in [6, 8] pt
            if gid.startswith("panel-"):
                target_pt = 8.0 if base_pt > 8.05 else 6.0
            else:
                target_pt = 7.0 if base_pt > 8.05 else 6.0
            add_issue(
                gid,
                f"字号为 {base_pt:.1f} pt，超出期刊要求的 6–8 pt 范围",
                f"将字号调整为 {target_pt:g} pt",
            )
            queue_text_edit(gid, fontsize=target_pt / pt_per_unit)

    # ------------------------------------------------------------------
    # Pre-edit geometry snapshot (to distinguish pre-existing collisions
    # from tiny shifts introduced by our own subscript/font-size edits)
    # ------------------------------------------------------------------
    SCALE = 4.0
    line_ids = [gid for gid in by_id if gid.startswith(("curve-", "sticks-"))]
    line_els = [by_id[gid] for gid in line_ids]
    lines_mask, _ = render_isolated_group_mask(svg_w, svg_h, line_els, defs_el, scale=SCALE)

    orig_line_overlap: set[str] = set()
    orig_text_masks: dict[str, np.ndarray] = {}
    orig_text_bboxes: dict[str, tuple[float, float, float, float] | None] = {}
    for gid in named_text_ids:
        m, bb = render_isolated_group_mask(svg_w, svg_h, [by_id[gid]], defs_el, scale=SCALE)
        orig_text_masks[gid] = m
        orig_text_bboxes[gid] = bb
        if gid.startswith(("plabel-", "name-", "card-", "legend-")):
            if int(np.sum(m & lines_mask)) >= 2:
                orig_line_overlap.add(gid)

    orig_text_overlap_pairs: set[tuple[str, str]] = set()
    for ia in range(len(named_text_ids)):
        ga = named_text_ids[ia]
        ba = orig_text_bboxes.get(ga)
        if ba is None:
            continue
        for ib in range(ia + 1, len(named_text_ids)):
            gb = named_text_ids[ib]
            bb = orig_text_bboxes.get(gb)
            if bb is None:
                continue
            if ba[2] <= bb[0] or bb[2] <= ba[0] or ba[3] <= bb[1] or bb[3] <= ba[1]:
                continue
            if int(np.sum(orig_text_masks[ga] & orig_text_masks[gb])) >= 2:
                orig_text_overlap_pairs.add((ga, gb))
                orig_text_overlap_pairs.add((gb, ga))

    # Apply queued text / subscript / font-size edits before geometry audit
    for gid, ed in pending_text_edits.items():
        inf = text_info[gid]
        anc = text_anchor[gid]
        new_text = ed.get("text", inf["text_ascii"])
        new_fs = ed.get("fontsize", inf["base_size"] or 7.0)
        if "use_chem" in ed:
            use_chem = ed["use_chem"]
        else:
            use_chem = any(expected_sub_mask(new_text)) if gid.startswith(("name-", "legend-", "card-")) else False
        fill = ed.get("fill", anc["fill"])
        rewrite_text_group(
            by_id[gid],
            new_text=new_text,
            fontsize=new_fs,
            x=anc["x"],
            y=anc["y"],
            anchor=anc["anchor"],
            fill=fill,
            font_family=anc["font_family"],
            rot_angle=anc["rot_angle"],
            use_chem_subscripts=use_chem,
        )
        # Re-inspect updated text element
        text_info[gid] = inspect_group_text_via_pymupdf(svg_w, svg_h, by_id[gid], defs_el)
        text_anchor[gid] = get_group_anchor_info(by_id[gid], text_info[gid])

    # ------------------------------------------------------------------
    # 7. Geometry audit: curves/sticks overlap, text-text overlap, out-of-canvas
    # ------------------------------------------------------------------
    # Also build axes spine mask for safe relocation (not for flagging existing ticks/labels)
    spine_els = []
    for gid, el in by_id.items():
        if gid.startswith("patch_") and gid != "patch_1":
            for p_el in el.iter():
                if strip_ns(p_el.tag) == "path":
                    st = parse_style(p_el.attrib.get("style"))
                    if st.get("stroke") and st.get("stroke") != "none":
                        spine_els.append(el)
                        break
    spines_mask, _ = render_isolated_group_mask(svg_w, svg_h, spine_els, defs_el, scale=SCALE)

    # Render tight ink mask & bbox for every named text element (reuse unchanged ones!)
    text_masks: dict[str, np.ndarray] = {}
    text_bboxes: dict[str, tuple[float, float, float, float] | None] = {}
    for gid in named_text_ids:
        if gid in pending_text_edits:
            m, bb = render_isolated_group_mask(svg_w, svg_h, [by_id[gid]], defs_el, scale=SCALE)
            text_masks[gid] = m
            text_bboxes[gid] = bb
        else:
            text_masks[gid] = orig_text_masks[gid]
            text_bboxes[gid] = orig_text_bboxes[gid]

    # Check 7a: out-of-canvas clipping using PyMuPDF exact ink bbox (with padded render)
    def check_out_of_canvas(gid: str) -> tuple[bool, tuple[float, float, float, float] | None]:
        rb = text_info[gid].get("raw_bbox")
        bb = text_bboxes.get(gid)
        # Check if raw_bbox extends outside canvas AND actual rendered ink reaches boundary pixel
        if rb is None:
            return False, None
        x0, y0, x1, y1 = rb
        # Use padded tight ink render if raw_bbox is near/outside canvas edge
        if x0 < 0.5 or y0 < 0.5 or x1 > svg_w - 0.5 or y1 > svg_h - 0.5:
            pad = 40.0
            tmp_root = etree.Element(
                f"{{{SVG_NS}}}svg",
                nsmap={None: SVG_NS},
                width=f"{svg_w + 2 * pad}pt",
                height=f"{svg_h + 2 * pad}pt",
                viewBox=f"{-pad} {-pad} {svg_w + 2 * pad} {svg_h + 2 * pad}",
            )
            if defs_el is not None:
                tmp_root.append(etree.fromstring(etree.tostring(defs_el)))
            etree.SubElement(
                tmp_root, f"{{{SVG_NS}}}rect",
                x=str(-pad), y=str(-pad),
                width=str(svg_w + 2 * pad), height=str(svg_h + 2 * pad),
                fill="#ffffff",
            )
            tmp_root.append(etree.fromstring(etree.tostring(by_id[gid])))
            doc = pymupdf.open(stream=etree.tostring(tmp_root, encoding="utf-8"), filetype="svg")
            pm = doc[0].get_pixmap(dpi=int(round(72 * SCALE)), alpha=False)
            arr = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width, 3)
            doc.close()
            ink = np.any(arr < 245, axis=2)
            ys, xs = np.where(ink)
            if len(xs) > 0:
                sx = (svg_w + 2 * pad) / pm.width
                sy = (svg_h + 2 * pad) / pm.height
                ib = (
                    float(xs.min()) * sx - pad,
                    float(ys.min()) * sy - pad,
                    float(xs.max() + 1) * sx - pad,
                    float(ys.max() + 1) * sy - pad,
                )
                clipped = ib[0] < -0.15 or ib[1] < -0.15 or ib[2] > svg_w + 0.15 or ib[3] > svg_h + 0.15
                return clipped, ib
        return False, bb

    def relocate_text(gid: str, reason: str, report_issue: bool = True) -> bool:
        """Find minimal shift (dx, dy) that eliminates all collisions & canvas clipping."""
        bb = text_bboxes.get(gid)
        if bb is None:
            _, bb = check_out_of_canvas(gid)
        if bb is None:
            return False

        # Build mask of ALL OTHER texts
        other_mask = np.zeros_like(lines_mask)
        for oid in named_text_ids:
            if oid != gid and oid in text_masks:
                other_mask |= text_masks[oid]

        # Determine bounding box constraints for this element
        is_interior_a = gid.startswith(("plabel-", "name-", "card-"))
        is_interior_b = gid.startswith("legend-")
        if is_interior_a:
            lim_x0, lim_y0, lim_x1, lim_y1 = ax_a[0] + 1.0, ax_a[1] + 1.0, ax_a[2] - 1.0, ax_a[3] - 1.0
        elif is_interior_b:
            lim_x0, lim_y0, lim_x1, lim_y1 = ax_b[0] + 1.0, ax_b[1] + 1.0, ax_b[2] - 1.0, ax_b[3] - 1.0
        else:
            lim_x0, lim_y0, lim_x1, lim_y1 = 0.5, 0.5, svg_w - 0.5, svg_h - 0.5

        bw = bb[2] - bb[0]
        bh = bb[3] - bb[1]

        # Candidate shifts (dx, dy) sorted by preference
        candidates: list[tuple[float, float]] = []
        # First: clamp inside limits if clipped
        clamp_dx = 0.0
        clamp_dy = 0.0
        if bb[0] < lim_x0:
            clamp_dx = lim_x0 - bb[0] + 0.5
        elif bb[2] > lim_x1:
            clamp_dx = lim_x1 - bb[2] - 0.5
        if bb[1] < lim_y0:
            clamp_dy = lim_y0 - bb[1] + 0.5
        elif bb[3] > lim_y1:
            clamp_dy = lim_y1 - bb[3] - 0.5

        if clamp_dx != 0.0 or clamp_dy != 0.0:
            candidates.append((clamp_dx, clamp_dy))

        # Vertical shifts (prefer upward first for plabel/name/card)
        dy_steps = [-2, -4, -6, -8, -10, -13, -16, -20, -24, 2, 4, 6, 8, 10, 14, 18]
        dx_steps = [0, -3, 3, -6, 6, -10, 10, -15, 15, -22, 22, -30, 30]
        for dx in dx_steps:
            for dy in dy_steps:
                candidates.append((clamp_dx + dx, clamp_dy + dy))
        for dx in (-4, 4, -8, 8, -12, 12, -18, 18):
            candidates.append((clamp_dx + dx, clamp_dy))

        # Evaluate candidates using fast shifted-mask check!
        h_px, w_px = lines_mask.shape
        px_per_pt_x = w_px / svg_w
        px_per_pt_y = h_px / svg_h

        # Precompute forbidden obstacle mask (dilated by 1px = 0.25pt for clean breathing room)
        obstacles = other_mask.copy()
        if is_interior_a or is_interior_b:
            obstacles |= lines_mask
            obstacles |= spines_mask

        # Extract local patch of gid's ink mask
        ys, xs = np.where(text_masks[gid])
        if len(xs) == 0:
            # Render padded to get local ink
            shift_group_position(by_id[gid], clamp_dx, clamp_dy)
            m_new, bb_new = render_isolated_group_mask(svg_w, svg_h, [by_id[gid]], defs_el, scale=SCALE)
            text_masks[gid] = m_new
            text_bboxes[gid] = bb_new
            text_info[gid] = inspect_group_text_via_pymupdf(svg_w, svg_h, by_id[gid], defs_el)
            if report_issue:
                add_issue(gid, reason, f"微调 {gid} 位置使其回到画布安全区域内且不重叠")
            return True

        best_shift = None
        best_cost = float("inf")
        for dx, dy in candidates:
            nx0, ny0, nx1, ny1 = bb[0] + dx, bb[1] + dy, bb[2] + dx, bb[3] + dy
            if nx0 < lim_x0 or ny0 < lim_y0 or nx1 > lim_x1 or ny1 > lim_y1:
                continue
            spx = int(round(dx * px_per_pt_x))
            spy = int(round(dy * px_per_pt_y))
            nxs = xs + spx
            nys = ys + spy
            if nxs.min() < 0 or nxs.max() >= w_px or nys.min() < 0 or nys.max() >= h_px:
                continue
            hits = int(np.sum(obstacles[nys, nxs]))
            if hits == 0:
                # Prefer staying close to original x (especially for plabels)
                cost = abs(dx) * 2.0 + abs(dy) + (0.5 if dy > 0 else 0.0)
                if cost < best_cost:
                    best_cost = cost
                    best_shift = (dx, dy)
                    if cost < 5.0:
                        break

        if best_shift is None:
            # Fallback: pick candidate with minimum hits
            min_hits = 10**9
            for dx, dy in candidates:
                nx0, ny0, nx1, ny1 = bb[0] + dx, bb[1] + dy, bb[2] + dx, bb[3] + dy
                if nx0 < 0.2 or ny0 < 0.2 or nx1 > svg_w - 0.2 or ny1 > svg_h - 0.2:
                    continue
                spx = int(round(dx * px_per_pt_x))
                spy = int(round(dy * px_per_pt_y))
                nxs = xs + spx
                nys = ys + spy
                if nxs.min() < 0 or nxs.max() >= w_px or nys.min() < 0 or nys.max() >= h_px:
                    continue
                hits = int(np.sum(obstacles[nys, nxs]))
                if hits < min_hits:
                    min_hits = hits
                    best_shift = (dx, dy)

        if best_shift is not None:
            dx, dy = best_shift
            shift_group_position(by_id[gid], dx, dy)
            m_new, bb_new = render_isolated_group_mask(svg_w, svg_h, [by_id[gid]], defs_el, scale=SCALE)
            text_masks[gid] = m_new
            text_bboxes[gid] = bb_new
            text_info[gid] = inspect_group_text_via_pymupdf(svg_w, svg_h, by_id[gid], defs_el)
            if report_issue:
                add_issue(gid, reason, f"调整 {gid} 位置（dx={dx:+.1f}pt, dy={dy:+.1f}pt）以消除压线/重叠/越界")
            return True
        return False

    # 7a. Check canvas clipping
    for gid in named_text_ids:
        clipped, _ = check_out_of_canvas(gid)
        if clipped:
            relocate_text(gid, f"元素 {gid} 的文字超出画布边界", report_issue=True)

    # 7b. Check interior text colliding with curves or card sticks
    interior_ids = [gid for gid in named_text_ids if gid.startswith(("plabel-", "name-", "card-", "legend-"))]
    for gid in interior_ids:
        hits = int(np.sum(text_masks[gid] & lines_mask))
        if hits >= 2:
            was_preexisting = gid in orig_line_overlap
            relocate_text(
                gid,
                f"文字 {gid} 压在实验曲线或参考卡片竖线上",
                report_issue=was_preexisting,
            )

    # 7c. Check text-vs-text overlap
    # Order priority: keep ticks/axis titles/panel labels fixed if colliding with interior labels
    priority = {"xtick": 0, "xlabel": 0, "ylabel": 0, "panel": 1, "legend": 2, "name": 3, "card": 4, "plabel": 5}

    def get_prio(gid: str) -> int:
        for k, v in priority.items():
            if gid.startswith(k):
                return v
        return 3

    for idx_a in range(len(named_text_ids)):
        ga = named_text_ids[idx_a]
        ba = text_bboxes.get(ga)
        if ba is None:
            continue
        for idx_b in range(idx_a + 1, len(named_text_ids)):
            gb = named_text_ids[idx_b]
            bb = text_bboxes.get(gb)
            if bb is None:
                continue
            # Fast bbox filter
            if ba[2] <= bb[0] or bb[2] <= ba[0] or ba[3] <= bb[1] or bb[3] <= ba[1]:
                continue
            hits = int(np.sum(text_masks[ga] & text_masks[gb]))
            if hits >= 2:
                mover = gb if get_prio(gb) >= get_prio(ga) else ga
                other = ga if mover == gb else gb
                was_preexisting = (ga, gb) in orig_text_overlap_pairs
                relocate_text(mover, f"文字 {mover} 与 {other} 互相重叠", report_issue=was_preexisting)
                ba = text_bboxes.get(ga)
                if ba is None:
                    break

    # ------------------------------------------------------------------
    # 8. Serialize fixed SVG and audit / re-export PNG
    # ------------------------------------------------------------------
    fixed_svg_bytes = etree.tostring(root, encoding="utf-8", xml_declaration=True)
    fixed_svg_text = fixed_svg_bytes.decode("utf-8")
    # Preserve doctype/clean utf-8
    out_svg_path = out_dir / "figure.svg"
    out_svg_path.write_text(fixed_svg_text, encoding="utf-8")

    # Audit INPUT figure.png
    png_problems: list[str] = []
    if not png_path.exists():
        png_problems.append("缺少 figure.png 文件")
    else:
        try:
            with Image.open(png_path) as im:
                px_w, px_h = im.size
                dpi_info = im.info.get("dpi")
                if not dpi_info or dpi_info[0] is None or dpi_info[0] <= 0:
                    png_problems.append("PNG 缺少 dpi 元数据标记")
                else:
                    dpi_x, dpi_y = float(dpi_info[0]), float(dpi_info[1])
                    if dpi_x < 299.5 or dpi_y < 299.5:
                        png_problems.append(f"PNG 分辨率为 {round(dpi_x)} dpi，低于期刊要求的 300 dpi")
                    phys_w_cm = px_w / dpi_x * 2.54
                    if abs(phys_w_cm - width_cm) > 0.06:
                        png_problems.append(
                            f"PNG 物理宽度为 {phys_w_cm:.2f} cm（{px_w} px / {dpi_x:.1f} dpi），与目标成图宽度 {width_cm} cm 不一致"
                        )
                # Check if input PNG is stale / out-of-sync with input SVG
                if not png_problems and dpi_info and dpi_info[0] > 0:
                    in_arr = np.array(im.convert("RGB"), dtype=np.int16)
                    patched_orig = orig_svg_text.replace("<svg ", '<svg stroke-linejoin="round" ', 1)
                    doc_orig = pymupdf.open(stream=patched_orig.encode("utf-8"), filetype="svg")
                    pm_orig = doc_orig[0].get_pixmap(dpi=int(round(float(dpi_info[0]))), alpha=False)
                    doc_orig.close()
                    if pm_orig.width == px_w and pm_orig.height == px_h:
                        ref_arr = np.frombuffer(pm_orig.samples, dtype=np.uint8).reshape(pm_orig.height, pm_orig.width, 3).astype(np.int16)
                        diff_pct = float(np.mean(np.max(np.abs(in_arr - ref_arr), axis=2) > 30)) * 100.0
                        if diff_pct > 0.35:
                            png_problems.append(f"输入 PNG 与输入 SVG 内容不一致（差异像素占比 {diff_pct:.2f}%）")
        except Exception as exc:
            png_problems.append(f"输入 PNG 无法读取或已损坏：{exc}")

    out_png_path = out_dir / "figure.png"
    target_dpi = 600
    export_png_from_svg(fixed_svg_text, out_png_path, dpi=target_dpi)

    if png_problems:
        add_issue(
            "figure.png",
            "；".join(png_problems),
            f"从修复后的 figure.svg 以 {target_dpi} dpi 重新导出 figure.png 并写入正确 dpi 元数据",
        )

    out_issues_path = out_dir / "issues.json"
    out_issues_path.write_text(json.dumps(issues, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Self-audit and repair XRD two-panel figure package.")
    parser.add_argument("package_dir", type=pathlib.Path, help="Input figure package directory containing figure.svg, figure.png, data.json")
    parser.add_argument("output_dir", type=pathlib.Path, help="Output directory for repaired figure.svg, figure.png, and issues.json")
    args = parser.parse_args(argv)

    issues = audit_and_fix(args.package_dir, args.output_dir)
    print(f"Repaired {args.package_dir} -> {args.output_dir} ({len(issues)} issue(s) fixed)")
    for item in issues:
        print(f"  - [{item['element']}] {item['problem']} -> {item['fix']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
