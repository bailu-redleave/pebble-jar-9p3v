#!/usr/bin/env python3
"""Biological experiment sample-level aggregation, error-bar plotting, and caption generator (S04).

Usage:
    python3 -X utf8 make_plot.py <raw.csv> <design.json> <output_dir>

Aggregates technical replicates to independent biological units first, handles
paired complete-case filtering, supports linear (arithmetic mean) and log10
(geometric mean + asymmetric error bars) scales with SD / SEM / 95% CI, and
outputs figure.svg (editable Arial 6-8 pt with required gid prefixes),
figure.png (600 dpi), and caption.txt.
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

warnings.simplefilter("ignore")

try:
    import numpy as np
except ImportError as exc:
    raise SystemExit(f"Missing required dependency numpy: {exc}")

try:
    import pandas as pd
except ImportError as exc:
    raise SystemExit(f"Missing required dependency pandas: {exc}")

try:
    from scipy import stats as sp_stats
except ImportError as exc:
    raise SystemExit(f"Missing required dependency scipy: {exc}")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError as exc:
    raise SystemExit(f"Missing required dependency matplotlib: {exc}")


GROUP_COLORS = [
    "#0072B2",  # Blue
    "#D55E00",  # Vermilion
    "#009E73",  # Bluish green
    "#CC79A7",  # Reddish purple
    "#E69F00",  # Orange
    "#56B4E9",  # Sky blue
]


def _clean_str_series(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip()


def aggregate_data(csv_path: pathlib.Path, design: dict) -> dict:
    """Clean raw.csv and aggregate to independent biological units per design.json."""
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    df.columns = [str(c).strip() for c in df.columns]

    cols = design["columns"]
    g_col = cols["group"]
    u_col = cols["unit"]
    t_col = cols.get("technical")
    v_col = cols["value"]

    groups = [str(g).strip() for g in design["groups"]]
    paired = bool(design.get("paired", False))
    error_bar = str(design.get("error_bar", "SEM")).strip().upper()
    scale = str(design.get("scale", "linear")).strip().lower()

    # Keep only rows with non-null group, unit, and numeric value
    work = df[[c for c in (g_col, u_col, v_col) if c in df.columns]].copy()
    work["_g"] = work[g_col].where(work[g_col].notna(), "").astype(str).str.strip()
    work["_u"] = work[u_col].where(work[u_col].notna(), "").astype(str).str.strip()
    work["_v"] = pd.to_numeric(work[v_col], errors="coerce")

    # Drop invalid/missing values or missing group/unit identifiers
    invalid_u = work["_u"].str.lower().isin(["", "na", "nan", "none", "null"])
    work = work.loc[work["_g"].isin(groups) & (~invalid_u) & work["_v"].notna()].copy()
    work = work.loc[np.isfinite(work["_v"].to_numpy(dtype=float))].copy()

    if scale == "log":
        work = work.loc[work["_v"] > 0].copy()
        work["_w"] = np.log10(work["_v"].to_numpy(dtype=float))
    else:
        work["_w"] = work["_v"].to_numpy(dtype=float)

    # Step 1: Aggregate technical replicates to independent biological unit level
    # Preserve order of appearance of units
    unit_agg = work.groupby(["_g", "_u"], sort=False)["_w"].mean().reset_index()

    excluded_paired_units: list[str] = []
    if paired:
        # Keep ONLY biological units present in ALL target groups
        all_units_seen = list(dict.fromkeys(unit_agg["_u"].tolist()))
        unit_groups_map = unit_agg.groupby("_u")["_g"].apply(set).to_dict()
        target_set = set(groups)
        complete_units = [u for u in all_units_seen if target_set.issubset(unit_groups_map.get(u, set()))]
        excluded_paired_units = [u for u in all_units_seen if u not in set(complete_units)]
        unit_agg = unit_agg.loc[unit_agg["_u"].isin(complete_units)].copy()
    else:
        complete_units = []

    # Step 2: Compute group-level statistics in working scale (linear or log10)
    group_stats: list[dict] = []
    for g in groups:
        sub = unit_agg.loc[unit_agg["_g"] == g].copy()
        if paired:
            # Align unit ordering across all groups
            sub = sub.set_index("_u").loc[complete_units].reset_index()
        u_ids = sub["_u"].tolist()
        w_vals = sub["_w"].to_numpy(dtype=float)
        n = len(w_vals)
        if n == 0:
            raise ValueError(f"Group {g!r} has 0 valid biological units after aggregation")

        mu_w = float(np.mean(w_vals))
        if n >= 2:
            sd_w = float(np.std(w_vals, ddof=1))
        else:
            sd_w = 0.0

        if error_bar == "SD":
            err_w = sd_w
        elif error_bar == "SEM":
            err_w = sd_w / math.sqrt(n) if n > 0 else 0.0
        elif error_bar == "CI95":
            if n >= 2:
                t_crit = float(sp_stats.t.ppf(0.975, df=n - 1))
                err_w = t_crit * (sd_w / math.sqrt(n))
            else:
                err_w = 0.0
        else:
            raise ValueError(f"Unsupported error_bar: {error_bar!r}")

        if scale == "log":
            pts_disp = np.power(10.0, w_vals)
            center_disp = float(10.0 ** mu_w)
            lo_disp = float(10.0 ** (mu_w - err_w))
            hi_disp = float(10.0 ** (mu_w + err_w))
        else:
            pts_disp = w_vals.copy()
            center_disp = mu_w
            lo_disp = mu_w - err_w
            hi_disp = mu_w + err_w

        group_stats.append({
            "group": g,
            "units": u_ids,
            "n": n,
            "w_vals": w_vals,
            "pts": pts_disp,
            "center": center_disp,
            "lo": lo_disp,
            "hi": hi_disp,
            "mu_w": mu_w,
            "err_w": err_w,
        })

    return {
        "groups": groups,
        "group_stats": group_stats,
        "paired": paired,
        "complete_units": complete_units,
        "excluded_paired_units": excluded_paired_units,
        "has_technical": t_col is not None and str(t_col).strip() != "",
        "error_bar": error_bar,
        "scale": scale,
    }


def _deterministic_jitter(y_vals: np.ndarray, max_half: float = 0.14) -> np.ndarray:
    """Deterministic symmetric horizontal spread so close points separate cleanly."""
    n = len(y_vals)
    if n <= 1:
        return np.zeros(n, dtype=float)
    order = np.argsort(y_vals, kind="mergesort")
    offsets = np.zeros(n, dtype=float)
    # Pattern: 0, -1, +1, -2, +2, ... scaled into [-max_half, +max_half]
    pattern = [0.0, -0.55, 0.55, -1.0, 1.0, -0.3, 0.3, -0.8, 0.8, -0.15, 0.15]
    for rank, idx in enumerate(order):
        offsets[idx] = pattern[rank % len(pattern)] * max_half
    return offsets


def _wrap_group_label(label: str, max_chars: int) -> str:
    if len(label) <= max_chars or " " not in label:
        return label
    words = label.split(" ")
    lines = []
    cur = words[0]
    for w in words[1:]:
        if len(cur) + 1 + len(w) <= max_chars:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return "\n".join(lines)


def build_caption(agg: dict, design: dict) -> str:
    """Generate publication-ready English figure caption strictly matching design.json."""
    unit_name = str(design.get("unit_name", "biological replicates")).strip()
    y_label = str(design.get("y_label", "Value")).strip()
    scale = agg["scale"]
    error_bar = agg["error_bar"]
    paired = agg["paired"]
    has_tech = agg["has_technical"]
    gstats = agg["group_stats"]

    center_phrase = "geometric mean" if scale == "log" else "mean"
    if error_bar == "SD":
        err_phrase = "SD"
    elif error_bar == "SEM":
        err_phrase = "SEM"
    else:
        err_phrase = "95% CI"

    ns = [gs["n"] for gs in gstats]
    if len(set(ns)) == 1:
        n_desc = f"n = {ns[0]} {unit_name} per group"
    else:
        parts = [f"{gs['group']}, n = {gs['n']}" for gs in gstats]
        n_desc = "; ".join(parts) + f" {unit_name}"

    sentences = []
    if scale == "log":
        sentences.append(
            f"{y_label} across experimental groups plotted on a log10 scale, with horizontal bars and vertical error bars representing the {center_phrase} and {err_phrase} computed on log10-transformed values and back-transformed to original units."
        )
    else:
        sentences.append(
            f"{y_label} across experimental groups, with horizontal bars and vertical error bars representing the {center_phrase} and {err_phrase}."
        )

    if has_tech:
        if scale == "log":
            sentences.append(
                f"Each individual point represents one independent biological unit ({unit_name}), calculated as the geometric average of its technical replicates (averaged on the log10 scale before group summarization; {n_desc})."
            )
        else:
            sentences.append(
                f"Each individual point represents one independent biological unit ({unit_name}), calculated as the mean of its technical replicates ({n_desc})."
            )
    else:
        sentences.append(
            f"Each individual point represents one independent biological unit ({unit_name}; {n_desc})."
        )

    if paired:
        excl_n = len(agg["excluded_paired_units"])
        excl_note = (
            f" ({excl_n} incomplete {unit_name} excluded)" if excl_n > 0 else ""
        )
        sentences.append(
            f"Connecting lines link repeated measurements from the same biological unit across paired conditions; units missing data in any group were excluded from the paired analysis{excl_note}."
        )

    return " ".join(sentences) + "\n"


def render_plot(agg: dict, design: dict, out_dir: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    width_cm = float(design.get("width_cm", 8.3))
    y_label = str(design.get("y_label", "Value"))
    gstats = agg["group_stats"]
    n_groups = len(gstats)
    paired = agg["paired"]
    scale = agg["scale"]

    plt.rcParams.update({
        "svg.fonttype": "none",
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial"],
        "mathtext.fontset": "custom",
        "mathtext.rm": "Arial",
        "mathtext.it": "Arial:italic",
        "mathtext.bf": "Arial:bold",
        "mathtext.default": "regular",
        "axes.unicode_minus": False,
        "font.size": 6.5,
        "axes.labelsize": 7.0,
        "xtick.labelsize": 6.5,
        "ytick.labelsize": 6.5,
        "axes.linewidth": 0.7,
        "xtick.major.width": 0.65,
        "ytick.major.width": 0.65,
        "xtick.major.size": 2.6,
        "ytick.major.size": 2.6,
        "xtick.direction": "out",
        "ytick.direction": "out",
    })

    # Adaptive group-label formatting (wrap or rotate) to guarantee zero overlap on narrow 5.5-7 cm plots
    col_w_cm = (width_cm * 0.72) / max(n_groups, 1)
    max_raw_len = max(len(gs["group"]) for gs in gstats)
    # Approximate character width at 6.5 pt Arial ~ 0.125 cm
    est_label_w_cm = max_raw_len * 0.125

    rotate_deg = 0
    tick_labels = [gs["group"] for gs in gstats]
    if est_label_w_cm > col_w_cm * 0.92:
        # Try wrapping first if multi-word
        max_chars = max(6, int(col_w_cm / 0.125))
        wrapped = [_wrap_group_label(gs["group"], max_chars) for gs in gstats]
        max_wrapped_line = max(max(len(ln) for ln in w.splitlines()) for w in wrapped)
        max_lines = max(len(w.splitlines()) for w in wrapped)
        if max_wrapped_line * 0.125 <= col_w_cm * 0.95 and max_lines <= 2:
            tick_labels = wrapped
            rotate_deg = 0
        else:
            tick_labels = [gs["group"] for gs in gstats]
            rotate_deg = 35 if max_raw_len <= 16 else 45

    # Keep figure height <= 8.0 cm strictly (e.g. 6.6 - 7.6 cm)
    if rotate_deg > 0:
        height_cm = min(7.8, 6.8 + 0.04 * min(max_raw_len, 25))
        bottom_m = 0.25 if rotate_deg == 35 else 0.30
    else:
        has_2lines = any("\n" in t for t in tick_labels)
        height_cm = 6.8 if not has_2lines else 7.2
        bottom_m = 0.15 if not has_2lines else 0.20

    left_m = 0.23 if width_cm < 7.0 else 0.19
    right_m = 0.96
    top_m = 0.93

    fig = plt.figure(figsize=(width_cm / 2.54, height_cm / 2.54), facecolor="white")
    ax = fig.add_axes([left_m, bottom_m, right_m - left_m, top_m - bottom_m])

    # Determine x coordinates for each biological unit in each group
    group_xs: list[np.ndarray] = []
    unit_xy_by_group: list[dict[str, tuple[float, float]]] = []
    for g_idx, gs in enumerate(gstats):
        if paired:
            # Place paired points directly at group center so connecting lines align cleanly
            xs = np.full(gs["n"], float(g_idx), dtype=float)
        else:
            xs = float(g_idx) + _deterministic_jitter(gs["w_vals"], max_half=0.14)
        group_xs.append(xs)
        unit_xy_by_group.append({u: (float(x), float(y)) for u, x, y in zip(gs["units"], xs, gs["pts"])})

    # Plot paired connecting lines FIRST (underneath points) when paired=True
    if paired:
        for u in agg["complete_units"]:
            pxs = [unit_xy_by_group[g_idx][u][0] for g_idx in range(n_groups)]
            pys = [unit_xy_by_group[g_idx][u][1] for g_idx in range(n_groups)]
            safe_u = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(u))
            ax.plot(
                pxs,
                pys,
                color="#888888",
                lw=0.7,
                alpha=0.75,
                zorder=2,
                gid=f"pair-{safe_u}",
            )

    # Plot individual points, mean bars, and error bars
    mean_half_w = 0.20 if n_groups <= 4 else 0.17
    pt_size = 16.0 if width_cm >= 7.0 else 12.0
    all_extrema: list[float] = []

    for g_idx, gs in enumerate(gstats):
        col = GROUP_COLORS[g_idx % len(GROUP_COLORS)]
        xs = group_xs[g_idx]
        ys = gs["pts"]

        ax.scatter(
            xs,
            ys,
            s=pt_size,
            color=col,
            edgecolors="#ffffff",
            linewidths=0.35,
            alpha=0.88,
            zorder=3,
            gid=f"pts-{g_idx + 1}",
        )

        # Error bar: single clean vertical line from lo to hi
        ax.plot(
            [float(g_idx), float(g_idx)],
            [gs["lo"], gs["hi"]],
            color="#111111",
            lw=1.1,
            solid_capstyle="butt",
            zorder=4,
            gid=f"err-{g_idx + 1}",
        )

        # Mean / geometric mean horizontal bar
        ax.plot(
            [float(g_idx) - mean_half_w, float(g_idx) + mean_half_w],
            [gs["center"], gs["center"]],
            color="#111111",
            lw=1.5,
            solid_capstyle="butt",
            zorder=5,
            gid=f"mean-{g_idx + 1}",
        )

        all_extrema.extend([float(v) for v in ys])
        all_extrema.extend([gs["lo"], gs["hi"], gs["center"]])

    # Set x-axis and y-axis limits with full visibility + clean headroom for n = X labels
    ax.set_xlim(-0.55, n_groups - 0.45)
    if scale == "log":
        ax.set_yscale("log")
        pos_vals = [v for v in all_extrema if v > 0]
        lmin = math.log10(min(pos_vals))
        lmax = math.log10(max(pos_vals))
        lspan = max(lmax - lmin, 0.5)
        y_lo_lim = 10.0 ** (lmin - 0.14 * lspan)
        y_hi_lim = 10.0 ** (lmax + 0.30 * lspan)
        n_label_y = 10.0 ** (lmax + 0.12 * lspan)
        ax.set_ylim(y_lo_lim, y_hi_lim)
    else:
        vmin = min(all_extrema)
        vmax = max(all_extrema)
        span = max(vmax - vmin, 1e-6)
        y_lo_lim = vmin - 0.12 * span
        y_hi_lim = vmax + 0.28 * span
        n_label_y = vmax + 0.11 * span
        ax.set_ylim(y_lo_lim, y_hi_lim)

    # Annotate n = X cleanly above each group (6.0-6.5 pt Arial, non-overlapping)
    n_fs = 6.0 if (n_groups >= 5 and width_cm < 7.0) else 6.5
    for g_idx, gs in enumerate(gstats):
        ax.text(
            float(g_idx),
            n_label_y,
            f"n = {gs['n']}",
            fontsize=n_fs,
            ha="center",
            va="bottom",
            color="#222222",
        )

    ax.set_xticks(range(n_groups))
    if rotate_deg > 0:
        ax.set_xticklabels(tick_labels, rotation=rotate_deg, ha="right", rotation_mode="anchor", fontsize=6.5)
    else:
        ax.set_xticklabels(tick_labels, fontsize=6.5)

    ax.set_ylabel(y_label, fontsize=7.0, labelpad=4.5)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    out_svg = out_dir / "figure.svg"
    out_png = out_dir / "figure.png"
    out_cap = out_dir / "caption.txt"

    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=600)
    plt.close(fig)

    # Keep Arial in SVG even on Linux containers without Arial.ttf
    svg_txt = out_svg.read_text(encoding="utf-8")
    svg_txt = re.sub(r"font-family:\s*'DejaVu Sans'", "font-family: 'Arial'", svg_txt)
    out_svg.write_text(svg_txt, encoding="utf-8")

    caption = build_caption(agg, design)
    out_cap.write_text(caption, encoding="utf-8")
    return out_svg, out_png, out_cap


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aggregate biological replicates and plot statistical error-bar figure.")
    parser.add_argument("raw_csv", type=pathlib.Path, help="Input raw experiment CSV table")
    parser.add_argument("design_json", type=pathlib.Path, help="Input experimental design JSON")
    parser.add_argument("output_dir", type=pathlib.Path, help="Output directory for figure.svg, figure.png, caption.txt")
    args = parser.parse_args(argv)

    design = json.loads(args.design_json.read_text(encoding="utf-8-sig"))
    agg = aggregate_data(args.raw_csv, design)
    out_svg, out_png, out_cap = render_plot(agg, design, args.output_dir)
    ns = ", ".join(f"{gs['group']}: n={gs['n']}" for gs in agg["group_stats"])
    print(f"Rendered {out_svg}, {out_png}, {out_cap} | scale={agg['scale']} err={agg['error_bar']} paired={agg['paired']} | {ns}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
