#!/usr/bin/env python3
"""Publication-ready battery charge/discharge and cycling performance plotter (S02).

Usage:
    python3 -X utf8 plot_cycles.py <data.csv> <request.json> <output_dir>

Supports raw long-table CSV exports from Neware, Landt, Arbin, and Biologic
battery cyclers with heterogeneous column names, units (V/mV, A/mA, Ah/mAh),
single or dual capacity columns, optional Step Type column, CC+CV stitching,
rest removal, missing cycles/half-cycles, and configurable retention & CE metrics.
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
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import MaxNLocator
except ImportError as exc:
    raise SystemExit(f"Missing required dependency matplotlib: {exc}")


# High-contrast, colorblind-friendly palette (9+ clearly distinct colors)
CYCLE_PALETTE = [
    "#0072B2",  # Blue
    "#D55E00",  # Vermilion
    "#009E73",  # Bluish green
    "#CC79A7",  # Reddish purple
    "#E69F00",  # Orange
    "#111111",  # Black
    "#56B4E9",  # Sky blue
    "#8B4513",  # Saddle brown
    "#6A3D9A",  # Deep purple
    "#33A02C",  # Green
    "#E31A1C",  # Red
    "#7F7F7F",  # Gray
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip()).lower()


def _extract_unit_token(col_name: str) -> str:
    """Extract unit substring from header like 'Capacity(mAh)', 'Q charge/mA.h', 'Voltage[mV]'."""
    s = str(col_name).strip()
    m = re.search(r"[\(\[]([^\)\]]+)[\)\]]", s)
    if m:
        return m.group(1).strip().lower()
    if "/" in s:
        return s.rsplit("/", 1)[1].strip().lower()
    return s.lower()


def _voltage_scale_to_v(col_name: str) -> float:
    u = _extract_unit_token(col_name)
    if re.search(r"(?:^|[^a-z])mv(?:$|[^a-z])", u):
        return 1e-3
    return 1.0


def _current_scale_to_ma(col_name: str) -> float:
    u = _extract_unit_token(col_name)
    if re.search(r"(?:^|[^a-z])(?:ua|µa|μa)(?:$|[^a-z])", u):
        return 1e-3
    if re.search(r"(?:^|[^a-z])ma(?:$|[^a-z])", u):
        return 1.0
    if re.search(r"(?:^|[^a-z])a(?:$|[^a-z])", u):
        return 1000.0
    return 1.0


def _capacity_scale_to_mah(col_name: str) -> float:
    u = _extract_unit_token(col_name)
    u_compact = re.sub(r"[\s·.\-]", "", u)
    if "uah" in u_compact or "µah" in u_compact or "μah" in u_compact:
        return 1e-3
    if "mah" in u_compact:
        return 1.0
    if "ah" in u_compact:
        return 1000.0
    return 1.0


def detect_columns(df: pd.DataFrame) -> dict[str, object]:
    """Identify cycle, step type, step id, voltage, current, and capacity columns."""
    cols = list(df.columns)
    norm_cols = {c: _norm(c) for c in cols}

    # 1. Cycle column
    cycle_col = None
    cycle_pats = [
        r"\bcycle[\s_-]*(?:id|index|number|num|no\.?)\b",
        r"循环号|循环序号|圈号|圈数|循环次数",
        r"\bcycle\b",
        r"循环",
        r"\bcyc\b",
    ]
    for pat in cycle_pats:
        for c in cols:
            if re.search(pat, norm_cols[c]):
                cycle_col = c
                break
        if cycle_col:
            break
    if cycle_col is None:
        raise ValueError(f"Could not identify cycle column from headers: {cols}")

    # 2. Step Type column (optional; must be string/categorical, not pure numeric Step ID)
    step_type_col = None
    step_type_pats = [
        r"step[\s_-]*(?:type|state|mode|name)",
        r"工步类型|工步状态|工步名称|工步模式",
        r"\b(?:state|mode|status)\b",
        r"状态",
    ]
    for pat in step_type_pats:
        for c in cols:
            if c == cycle_col:
                continue
            nc = norm_cols[c]
            if re.search(r"step[\s_-]*(?:id|index|no|num)|工步号|工步序号", nc):
                continue
            if re.search(pat, nc):
                # Confirm it contains non-numeric strings
                non_null = df[c].dropna().astype(str).str.strip()
                if len(non_null) > 0 and non_null.str.contains(r"[A-Za-z\u4e00-\u9fff]").any():
                    step_type_col = c
                    break
        if step_type_col:
            break

    # 3. Step ID column (optional helper)
    step_id_col = None
    for c in cols:
        if c in (cycle_col, step_type_col):
            continue
        nc = norm_cols[c]
        if re.search(r"step[\s_-]*(?:id|index|no\.?|num)|^step$|工步号|工步序号", nc):
            step_id_col = c
            break

    # 4. Voltage column
    volt_col = None
    volt_pats = [
        r"voltage|volt|电压",
        r"\bewe\b|\becell\b|\be_cell\b",
        r"^[uve]\s*[\(\[/]",
    ]
    for pat in volt_pats:
        for c in cols:
            if c in (cycle_col, step_type_col, step_id_col):
                continue
            nc = norm_cols[c]
            if re.search(r"temp|time|cap|curr|energy|power|id|index", nc):
                continue
            if re.search(pat, nc):
                volt_col = c
                break
        if volt_col:
            break
    if volt_col is None:
        raise ValueError(f"Could not identify voltage column from headers: {cols}")

    # 5. Current column (optional if Step Type exists, required if Step Type absent)
    curr_col = None
    curr_pats = [
        r"current|curr|电流",
        r"<i\b",
        r"^i\s*[\(\[/]",
    ]
    for pat in curr_pats:
        for c in cols:
            if c in (cycle_col, step_type_col, step_id_col, volt_col):
                continue
            nc = norm_cols[c]
            if re.search(r"record|cycle|step|time|temp|cap|volt|energy|power|id|index", nc):
                continue
            if re.search(pat, nc):
                curr_col = c
                break
        if curr_col:
            break

    # 6. Capacity column(s): separate charge/discharge OR single capacity
    chg_cap_col = None
    dchg_cap_col = None
    single_cap_col = None

    cap_candidates = []
    for c in cols:
        if c in (cycle_col, step_type_col, step_id_col, volt_col, curr_col):
            continue
        nc = norm_cols[c]
        if re.search(r"energy|power|temp|time|volt|curr|spec|specific|比容量|能量|功率|效率|efficiency|retention", nc):
            continue
        if re.search(r"cap|容量|^q[\s_/\(\[]|\bq[\s_]*(?:chg|dchg|charge|discharge)", nc):
            cap_candidates.append(c)

    for c in cap_candidates:
        nc = norm_cols[c]
        if re.search(r"dchg|disch|discharge|放电", nc):
            dchg_cap_col = c
        elif re.search(r"chg|charge|充电", nc):
            chg_cap_col = c
        else:
            if single_cap_col is None:
                single_cap_col = c

    if chg_cap_col and dchg_cap_col:
        cap_mode = "dual"
    elif single_cap_col:
        cap_mode = "single"
    elif cap_candidates:
        single_cap_col = cap_candidates[0]
        cap_mode = "single"
    else:
        raise ValueError(f"Could not identify capacity column(s) from headers: {cols}")

    return {
        "cycle": cycle_col,
        "step_type": step_type_col,
        "step_id": step_id_col,
        "voltage": volt_col,
        "voltage_scale": _voltage_scale_to_v(volt_col),
        "current": curr_col,
        "current_scale": _current_scale_to_ma(curr_col) if curr_col else 1.0,
        "cap_mode": cap_mode,
        "chg_cap": chg_cap_col,
        "chg_cap_scale": _capacity_scale_to_mah(chg_cap_col) if chg_cap_col else 1.0,
        "dchg_cap": dchg_cap_col,
        "dchg_cap_scale": _capacity_scale_to_mah(dchg_cap_col) if dchg_cap_col else 1.0,
        "single_cap": single_cap_col,
        "single_cap_scale": _capacity_scale_to_mah(single_cap_col) if single_cap_col else 1.0,
    }


def classify_phases(df: pd.DataFrame, col_info: dict[str, object]) -> np.ndarray:
    """Classify each row into 'charge', 'discharge', or 'rest'."""
    n = len(df)
    phases = np.full(n, "", dtype=object)

    curr_ma = None
    i_tol = 1e-9
    if col_info["current"] is not None:
        curr_ma = pd.to_numeric(df[col_info["current"]], errors="coerce").to_numpy(dtype=float) * float(col_info["current_scale"])
        abs_nz = np.abs(curr_ma[np.isfinite(curr_ma) & (np.abs(curr_ma) > 1e-12)])
        if len(abs_nz) > 0:
            med_i = float(np.median(abs_nz))
            # Allow CV current taper down to 1e-3 of typical current while filtering zero/noise rest
            i_tol = max(1e-7, 1e-3 * med_i)

    st_col = col_info["step_type"]
    if st_col is not None:
        st_vals = df[st_col].fillna("").astype(str).str.strip().str.lower().to_numpy()
        for idx, s in enumerate(st_vals):
            if not s:
                continue
            if re.search(r"rest|ocv|ocp|pause|idle|wait|静置|搁置|开路|休眠|^r$", s):
                phases[idx] = "rest"
            elif re.search(r"dchg|disch|discharge|dcd|放电|放|^d$", s):
                phases[idx] = "discharge"
            elif re.search(r"chg|charge|充电|充|^c$", s):
                phases[idx] = "charge"

    # Fill any unclassified rows via current sign
    missing_mask = phases == ""
    if np.any(missing_mask):
        if curr_ma is None:
            phases[missing_mask] = "rest"
        else:
            for idx in np.where(missing_mask)[0]:
                iv = curr_ma[idx]
                if not np.isfinite(iv) or abs(iv) <= i_tol:
                    phases[idx] = "rest"
                elif iv > i_tol:
                    phases[idx] = "charge"
                else:
                    phases[idx] = "discharge"

    return phases


def stitch_half_cycle(
    q_mah: np.ndarray,
    v_volt: np.ndarray,
    step_ids: np.ndarray | None = None,
    step_types: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Stitch consecutive sub-steps (e.g. CC_Chg + CV_Chg) monotonically from 0 mAh."""
    valid = np.isfinite(q_mah) & np.isfinite(v_volt)
    q = np.abs(q_mah[valid])
    v = v_volt[valid]
    if len(q) == 0:
        return np.array([], dtype=float), np.array([], dtype=float)
    sids = step_ids[valid] if step_ids is not None else None
    sts = step_types[valid] if step_types is not None else None

    stitched = np.empty_like(q)
    offset = 0.0
    prev_q = float(q[0])
    stitched[0] = prev_q

    for k in range(1, len(q)):
        cur_q = float(q[k])
        step_changed = False
        if sids is not None and sids[k] != sids[k - 1]:
            step_changed = True
        elif sts is not None and sts[k] != sts[k - 1]:
            step_changed = True

        # Detect capacity reset between sub-steps (CC -> CV) without double counting cumulative columns
        if (step_changed and cur_q < prev_q - max(1e-7, 1e-3 * prev_q)) or (
            cur_q < 0.5 * prev_q and prev_q > 1e-6
        ):
            offset += prev_q
        stitched[k] = offset + cur_q
        prev_q = cur_q

    # Handle rare cross-cycle cumulative capacity column that did not reset to 0 at cycle start
    span = float(stitched[-1] - stitched[0])
    if stitched[0] > 0.25 * max(span, 1e-9) and stitched[0] > 1e-4:
        stitched = stitched - stitched[0]

    return stitched, v


def parse_battery_data(csv_path: pathlib.Path, req: dict) -> dict:
    """Parse CSV and compute per-cycle charge/discharge curves and cycling metrics."""
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    df.columns = [str(c).strip() for c in df.columns]
    col_info = detect_columns(df)

    active_mass = float(req["active_mass"])
    mass_unit = str(req.get("active_mass_unit", "mg")).strip().lower()
    if mass_unit == "mg":
        mass_g = active_mass / 1000.0
    elif mass_unit == "g":
        mass_g = active_mass
    else:
        raise ValueError(f"Unsupported active_mass_unit: {mass_unit!r}")
    if mass_g <= 0:
        raise ValueError(f"active_mass must be positive, got {active_mass}")

    cycles_num = pd.to_numeric(df[col_info["cycle"]], errors="coerce")
    valid_cyc = cycles_num.notna()
    df = df.loc[valid_cyc].reset_index(drop=True)
    cycle_arr = cycles_num.loc[valid_cyc].round().astype(int).to_numpy()

    volt_v = pd.to_numeric(df[col_info["voltage"]], errors="coerce").to_numpy(dtype=float) * float(col_info["voltage_scale"])
    phases = classify_phases(df, col_info)

    step_ids = df[col_info["step_id"]].to_numpy() if col_info["step_id"] is not None else None
    step_types = df[col_info["step_type"]].fillna("").astype(str).to_numpy() if col_info["step_type"] is not None else None

    if col_info["cap_mode"] == "dual":
        q_chg_raw = pd.to_numeric(df[col_info["chg_cap"]], errors="coerce").to_numpy(dtype=float) * float(col_info["chg_cap_scale"])
        q_dchg_raw = pd.to_numeric(df[col_info["dchg_cap"]], errors="coerce").to_numpy(dtype=float) * float(col_info["dchg_cap_scale"])
    else:
        q_single_raw = pd.to_numeric(df[col_info["single_cap"]], errors="coerce").to_numpy(dtype=float) * float(col_info["single_cap_scale"])
        q_chg_raw = q_single_raw
        q_dchg_raw = q_single_raw

    # Group row indices by cycle (preserving chronological order)
    unique_cycles = sorted(set(int(c) for c in cycle_arr))
    curves: dict[int, dict[str, tuple[np.ndarray, np.ndarray]]] = {}
    q_chg_max: dict[int, float] = {}
    q_dchg_max: dict[int, float] = {}

    for c in unique_cycles:
        c_idx = np.where(cycle_arr == c)[0]
        c_curves: dict[str, tuple[np.ndarray, np.ndarray]] = {}

        # Charge half-cycle
        chg_idx = c_idx[phases[c_idx] == "charge"]
        if len(chg_idx) >= 2:
            qc_mah, vc = stitch_half_cycle(
                q_chg_raw[chg_idx],
                volt_v[chg_idx],
                step_ids[chg_idx] if step_ids is not None else None,
                step_types[chg_idx] if step_types is not None else None,
            )
            if len(qc_mah) >= 2 and float(np.max(qc_mah)) > 1e-9:
                qc_spec = qc_mah / mass_g
                c_curves["charge"] = (qc_spec, vc)
                q_chg_max[c] = float(np.max(qc_spec))

        # Discharge half-cycle
        dchg_idx = c_idx[phases[c_idx] == "discharge"]
        if len(dchg_idx) >= 2:
            qd_mah, vd = stitch_half_cycle(
                q_dchg_raw[dchg_idx],
                volt_v[dchg_idx],
                step_ids[dchg_idx] if step_ids is not None else None,
                step_types[dchg_idx] if step_types is not None else None,
            )
            if len(qd_mah) >= 2 and float(np.max(qd_mah)) > 1e-9:
                qd_spec = qd_mah / mass_g
                c_curves["discharge"] = (qd_spec, vd)
                q_dchg_max[c] = float(np.max(qd_spec))

        if c_curves:
            curves[c] = c_curves

    # Compute capacity retention (%)
    ret_of = str(req.get("retention_of", "discharge")).strip().lower()
    base_cyc = int(req.get("retention_base_cycle", 1))
    cap_source = q_dchg_max if ret_of == "discharge" else q_chg_max
    if base_cyc not in cap_source:
        raise ValueError(f"retention_base_cycle={base_cyc} has no valid {ret_of} capacity")
    q_base = cap_source[base_cyc]

    ret_cycles = sorted(cap_source.keys())
    ret_vals = [cap_source[c] / q_base * 100.0 for c in ret_cycles]

    # Compute coulombic efficiency (%) only where BOTH charge and discharge exist
    ce_def = str(req.get("coulombic_efficiency", "discharge/charge")).strip().lower().replace(" ", "")
    ce_cycles = sorted(c for c in unique_cycles if c in q_chg_max and c in q_dchg_max)
    ce_vals = []
    for c in ce_cycles:
        if ce_def == "charge/discharge":
            ce_vals.append(q_chg_max[c] / q_dchg_max[c] * 100.0)
        else:
            ce_vals.append(q_dchg_max[c] / q_chg_max[c] * 100.0)

    req_cycles = [int(c) for c in req.get("cycles", [])]
    present_req_cycles = [c for c in req_cycles if c in curves]

    return {
        "col_info": col_info,
        "curves": curves,
        "present_req_cycles": present_req_cycles,
        "q_chg_max": q_chg_max,
        "q_dchg_max": q_dchg_max,
        "ret_cycles": np.array(ret_cycles, dtype=float),
        "ret_vals": np.array(ret_vals, dtype=float),
        "ce_cycles": np.array(ce_cycles, dtype=float),
        "ce_vals": np.array(ce_vals, dtype=float),
        "all_cycles": unique_cycles,
    }


def _padded_limits(vals: np.ndarray, lo_frac: float = 0.12, hi_frac: float = 0.15, min_span: float = 5.0) -> tuple[float, float]:
    vmin = float(np.min(vals))
    vmax = float(np.max(vals))
    span = max(vmax - vmin, min_span)
    return vmin - lo_frac * span, vmax + hi_frac * span


def render_figure(parsed: dict, req: dict, out_dir: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    """Render Nature-formatted SVG (editable text, exact width_cm, required gids) + PNG preview."""
    out_dir.mkdir(parents=True, exist_ok=True)
    width_cm = float(req.get("width_cm", 8.3))
    single_col = width_cm <= 11.0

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
        "font.size": 6.0,
        "axes.labelsize": 6.5,
        "xtick.labelsize": 6.0,
        "ytick.labelsize": 6.0,
        "legend.fontsize": 5.8,
        "axes.linewidth": 0.65,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 2.5,
        "ytick.major.size": 2.5,
        "xtick.direction": "out",
        "ytick.direction": "out",
    })

    n_sel = len(parsed["present_req_cycles"])
    if single_col:
        height_cm = 11.4 if n_sel <= 6 else 12.0
        top_m = 0.89 if n_sel <= 6 else 0.86
        fig = plt.figure(figsize=(width_cm / 2.54, height_cm / 2.54))
        # Explicit margins so SVG width is EXACTLY width_cm (no bbox_inches='tight' distortion)
        gs = fig.add_gridspec(2, 1, left=0.18, right=0.82, top=top_m, bottom=0.10, hspace=0.42)
        ax_a = fig.add_subplot(gs[0, 0])
        ax_b = fig.add_subplot(gs[1, 0])
    else:
        height_cm = 7.2 if n_sel <= 8 else 7.6
        top_m = 0.83 if n_sel <= 8 else 0.80
        fig = plt.figure(figsize=(width_cm / 2.54, height_cm / 2.54))
        gs = fig.add_gridspec(1, 2, left=0.09, right=0.91, top=top_m, bottom=0.18, wspace=0.30)
        ax_a = fig.add_subplot(gs[0, 0])
        ax_b = fig.add_subplot(gs[0, 1])

    # ------------------------------------------------------------------
    # Panel (a): Charge/discharge voltage profiles
    # ------------------------------------------------------------------
    sel_cycles = parsed["present_req_cycles"]
    curves = parsed["curves"]
    all_q = []
    all_v = []
    leg_handles = []
    leg_labels = []

    for idx, cyc in enumerate(sel_cycles):
        col = CYCLE_PALETTE[idx % len(CYCLE_PALETTE)]
        c_dict = curves[cyc]
        if "charge" in c_dict:
            q, v = c_dict["charge"]
            ax_a.plot(q, v, color=col, lw=0.85, ls="-", gid=f"chg-{cyc}")
            all_q.append(q)
            all_v.append(v)
        if "discharge" in c_dict:
            q, v = c_dict["discharge"]
            ax_a.plot(q, v, color=col, lw=0.85, ls="-", gid=f"dchg-{cyc}")
            all_q.append(q)
            all_v.append(v)
        leg_handles.append(Line2D([0], [0], color=col, lw=1.1, ls="-"))
        leg_labels.append(f"Cycle {cyc}")

    if all_q and all_v:
        q_max = max(float(np.max(a)) for a in all_q)
        v_min = min(float(np.min(a)) for a in all_v)
        v_max = max(float(np.max(a)) for a in all_v)
        v_span = max(v_max - v_min, 0.5)
        ax_a.set_xlim(0.0, q_max * 1.06)
        ax_a.set_ylim(v_min - 0.06 * v_span, v_max + 0.08 * v_span)

    ax_a.set_xlabel(r"Specific capacity (mAh g$^{-1}$)", fontsize=6.5, labelpad=5.5)
    ax_a.set_ylabel("Voltage (V)", fontsize=6.5, labelpad=5.0)
    ax_a.xaxis.set_major_locator(MaxNLocator(nbins=5))
    ax_a.yaxis.set_major_locator(MaxNLocator(nbins=5))
    ax_a.spines["top"].set_visible(True)
    ax_a.spines["right"].set_visible(True)

    # Place cycle legend neatly above Panel (a) axes so it NEVER overlaps curves or text
    if leg_handles:
        n_leg = len(leg_handles)
        if single_col:
            ncol = min(n_leg, 3) if n_leg <= 6 else min(n_leg, 4)
        else:
            ncol = min(n_leg, 4) if n_leg <= 8 else min(n_leg, 5)
        leg = ax_a.legend(
            leg_handles,
            leg_labels,
            loc="lower center",
            bbox_to_anchor=(0.5, 1.02),
            ncol=ncol,
            frameon=False,
            fontsize=5.8,
            handlelength=1.4,
            handletextpad=0.4,
            columnspacing=0.8,
            borderaxespad=0.1,
        )
        for cyc, txt in zip(sel_cycles, leg.get_texts()):
            txt.set_gid(f"cyclabel-{cyc}")

    # ------------------------------------------------------------------
    # Panel (b): Capacity retention (%) and Coulombic efficiency (%)
    # ------------------------------------------------------------------
    col_ret = "#0072B2"
    col_ce = "#D55E00"

    ret_x = parsed["ret_cycles"]
    ret_y = parsed["ret_vals"]
    ce_x = parsed["ce_cycles"]
    ce_y = parsed["ce_vals"]

    n_pts = max(len(ret_x), len(ce_x), 1)
    ms = 2.6 if n_pts <= 40 else (2.0 if n_pts <= 150 else 1.4)
    lw_b = 0.75 if n_pts <= 150 else 0.55

    if len(ret_x) > 0:
        ax_b.plot(
            ret_x,
            ret_y,
            color=col_ret,
            marker="o",
            markersize=ms,
            markeredgewidth=0.4,
            lw=lw_b,
            ls="-",
            gid="retention",
            zorder=3,
        )
        y_lo, y_hi = _padded_limits(ret_y, lo_frac=0.12, hi_frac=0.14, min_span=5.0)
        ax_b.set_ylim(y_lo, y_hi)

    ax_b2 = ax_b.twinx()
    if len(ce_x) > 0:
        ax_b2.plot(
            ce_x,
            ce_y,
            color=col_ce,
            marker="s",
            markersize=ms,
            markerfacecolor="white",
            markeredgewidth=0.55,
            lw=lw_b,
            ls="-",
            gid="ce",
            zorder=2,
        )
        ce_lo, ce_hi = _padded_limits(ce_y, lo_frac=0.14, hi_frac=0.14, min_span=4.0)
        ax_b2.set_ylim(ce_lo, ce_hi)

    all_bx = np.concatenate([a for a in (ret_x, ce_x) if len(a) > 0]) if (len(ret_x) > 0 or len(ce_x) > 0) else np.array([1.0, 10.0])
    xmin_b, xmax_b = float(np.min(all_bx)), float(np.max(all_bx))
    xpad_b = max(0.5, 0.04 * max(xmax_b - xmin_b, 1.0))
    ax_b.set_xlim(xmin_b - xpad_b, xmax_b + xpad_b)

    ax_b.set_xlabel("Cycle number", fontsize=6.5, labelpad=5.5)
    ax_b.set_ylabel("Capacity retention (%)", fontsize=6.5, color=col_ret, labelpad=5.0)
    ax_b2.set_ylabel("Coulombic efficiency (%)", fontsize=6.5, color=col_ce, labelpad=5.0)
    ax_b.tick_params(axis="y", colors=col_ret, labelsize=6.0)
    ax_b2.tick_params(axis="y", colors=col_ce, labelsize=6.0)
    ax_b.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
    ax_b.yaxis.set_major_locator(MaxNLocator(nbins=5))
    ax_b2.yaxis.set_major_locator(MaxNLocator(nbins=5))

    # Color-coded mini-legend above Panel (b) (non-overlapping with curves)
    b_handles = [
        Line2D([0], [0], color=col_ret, marker="o", ms=2.6, lw=0.8),
        Line2D([0], [0], color=col_ce, marker="s", mfc="white", mew=0.6, ms=2.6, lw=0.8),
    ]
    ax_b.legend(
        b_handles,
        ["Retention", "CE"],
        loc="lower center",
        bbox_to_anchor=(0.5, 1.02),
        ncol=2,
        frameon=False,
        fontsize=5.8,
        handlelength=1.4,
        handletextpad=0.4,
        columnspacing=1.0,
        borderaxespad=0.1,
    )

    # Panel labels (a), (b) strictly within 5-7 pt and clear of legends/axes
    if single_col:
        fig.text(0.02, 0.975, "a", fontsize=7.0, fontweight="bold", ha="left", va="top")
        fig.text(0.02, 0.475, "b", fontsize=7.0, fontweight="bold", ha="left", va="top")
    else:
        fig.text(0.012, 0.965, "a", fontsize=7.0, fontweight="bold", ha="left", va="top")
        fig.text(0.505, 0.965, "b", fontsize=7.0, fontweight="bold", ha="left", va="top")

    out_svg = out_dir / "figure.svg"
    out_png = out_dir / "figure.png"
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=600)
    plt.close(fig)

    # Ensure SVG font-family stays Arial even on Linux containers without Arial.ttf installed
    svg_txt = out_svg.read_text(encoding="utf-8")
    svg_txt = re.sub(r"font-family:\s*'DejaVu Sans'", "font-family: 'Arial'", svg_txt)
    out_svg.write_text(svg_txt, encoding="utf-8")
    return out_svg, out_png


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plot battery charge/discharge profiles and cycling performance.")
    parser.add_argument("csv_path", type=pathlib.Path, help="Input raw battery cycler CSV file")
    parser.add_argument("request_json", type=pathlib.Path, help="Input plotting configuration JSON file")
    parser.add_argument("output_dir", type=pathlib.Path, help="Output directory for figure.svg and figure.png")
    args = parser.parse_args(argv)

    req = json.loads(args.request_json.read_text(encoding="utf-8-sig"))
    parsed = parse_battery_data(args.csv_path, req)
    out_svg, out_png = render_figure(parsed, req, args.output_dir)
    print(
        f"Rendered {out_svg} and {out_png} | cycles_plotted={parsed['present_req_cycles']} | "
        f"ret_pts={len(parsed['ret_cycles'])} | ce_pts={len(parsed['ce_cycles'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
