"""Step 08 - fit to APSIM layers: re-split by depth with an explicit method, units re-checked.

Default: keep the 6 SoilGrids layers (50, 100, 150, 300, 400, 1000 mm). With custom target layers (mm),
each target value is the overlap-thickness-weighted mean of the source layers; KS uses the weighted
harmonic mean (layers in series). Targets must start at 0, be contiguous and lie within 0-2000 mm.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

HARMONIC = {"KS"}


def validate(targets) -> list[str]:
    errs, prev = [], 0.0
    if not targets:
        return ["no APSIM layer"]
    for i, (t, b) in enumerate(targets, 1):
        if b <= t:
            errs.append(f"layer {i}: bottom {b:g} <= top {t:g}")
        if t != prev:
            errs.append(f"layer {i}: top {t:g} must equal previous bottom {prev:g}")
        prev = b
    if prev > 2000:
        errs.append("deepest layer below 2000 mm (SoilGrids stops at 200 cm)")
    return errs


def fit(src: pd.DataFrame, targets_mm, cols) -> pd.DataFrame:
    """src: one row per source layer with top_cm, bottom_cm and value columns."""
    errs = validate(targets_mm)
    if errs:
        raise ValueError("; ".join(errs))
    s0, s1 = src.top_cm.to_numpy(float) * 10, src.bottom_cm.to_numpy(float) * 10
    rows = []
    for t, b in targets_mm:
        ov = np.clip(np.minimum(b, s1) - np.maximum(t, s0), 0, None)
        row = dict(top_cm=t / 10, bottom_cm=b / 10, depth=f"{t / 10:g}-{b / 10:g}cm")
        for c in cols:
            v = src[c].to_numpy(float)
            ok = ov > 0
            if c in HARMONIC:
                row[c] = float(ov[ok].sum() / (ov[ok] / v[ok]).sum())
            else:
                row[c] = float((v[ok] * ov[ok]).sum() / ov[ok].sum())
        rows.append(row)
    return pd.DataFrame(rows)
