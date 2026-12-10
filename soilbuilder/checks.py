"""Step 07 - check the results: missing values, units, physical consistency; minimal logged fixes; APSIM rules.

Every finding has a level: OK, WARNING (kept, flagged) or ERROR (the soil is not exported until fixed).
APSIM rules are those of APSIM NG Models/Soils/Soil.cs (Soil.Check), compared at 3 decimals as in Alsace 06.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Report:
    soil_id: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "ERROR" if self.errors else "WARNING" if self.warnings else "OK"

    def to_dict(self):
        return dict(soil_id=self.soil_id, status=self.status, errors=self.errors, warnings=self.warnings, fixes=self.fixes)


def check_inputs(w: pd.DataFrame, rep: Report) -> None:
    """Inputs per layer (after unit conversion): presence and plausible ranges (catches unit mistakes)."""
    for i, r in w.reset_index(drop=True).iterrows():
        L = f"L{i + 1} {r.depth}"
        for k in ("clay", "sand", "silt", "soc", "bdod"):
            if k not in r or not np.isfinite(r[k]):
                rep.errors.append(f"{L}: {k} missing")
        if "bdod" in r and np.isfinite(r.bdod) and not 0.5 <= r.bdod <= 2.2:
            rep.warnings.append(f"{L}: BD {r.bdod:.2f} g/cm3 outside 0.5-2.2 (unit?)")
        if "soc" in r and np.isfinite(r.soc) and r.soc > 120:
            rep.warnings.append(f"{L}: SOC {r.soc:.0f} g/kg > 120 (organic soil, PTFs out of domain)")
        if "phh2o" in r and np.isfinite(r.get("phh2o", np.nan)) and not 3 <= r.phh2o <= 10:
            rep.warnings.append(f"{L}: pH {r.phh2o:.1f} outside 3-10")


def fix_physical(p: dict, rep: Report) -> dict:
    """Primary PTF values -> APSIM physical arrays with the minimal fixes APSIM needs (Alsace 06 + LL15 bounds)."""
    bd, ll15, dul, sat = (list(map(float, p[k])) for k in ("BD", "LL15", "DUL", "SAT"))
    ks = list(map(float, p["KS"]))
    for i in range(len(bd)):
        smax = round(1 - bd[i] / 2.65, 3) - 0.001
        if sat[i] > smax:
            rep.fixes.append(f"L{i+1}: SAT {sat[i]:.3f} -> {smax:.3f} (max porosity from BD)")
            sat[i] = smax
        if ll15[i] < 0.01:
            rep.fixes.append(f"L{i+1}: LL15 {ll15[i]:.3f} -> 0.010 (non-physical)")
            ll15[i] = 0.01
        if dul[i] > sat[i] - 0.01:
            rep.fixes.append(f"L{i+1}: DUL {dul[i]:.3f} -> {sat[i] - 0.01:.3f} (DUL must stay below SAT)")
            dul[i] = sat[i] - 0.01
        if dul[i] < ll15[i] + 0.01:
            rep.fixes.append(f"L{i+1}: DUL {dul[i]:.3f} -> {ll15[i] + 0.01:.3f} (DUL must stay above LL15)")
            dul[i] = ll15[i] + 0.01
        if not np.isfinite(ks[i]) or ks[i] <= 0:
            rep.errors.append(f"L{i+1}: KS {ks[i]} not positive")
    out = dict(BD=bd, LL15=ll15, DUL=dul, SAT=sat, KS=ks)
    return {k: [round(float(v), 3) for v in vals] for k, vals in out.items()}


def apsim_check(p: dict, crop_ll, kl, xf, rep: Report, nd=3) -> None:
    r = lambda x: round(float(x), nd)
    for i in range(len(p["DUL"])):
        a, l15, d, s, bd = (r(p[k][i]) for k in ("AirDry", "LL15", "DUL", "SAT", "BD"))
        n = i + 1
        if a < 0: rep.errors.append(f"L{n}: AirDry < 0")
        if l15 < a: rep.errors.append(f"L{n}: LL15 < AirDry")
        if d < l15: rep.errors.append(f"L{n}: DUL < LL15")
        if s < d: rep.errors.append(f"L{n}: SAT < DUL")
        if s > r(1 - bd / 2.65): rep.errors.append(f"L{n}: SAT > 1 - BD/2.65")
        if not 0.1 <= bd <= 2.65: rep.errors.append(f"L{n}: BD out of [0.1, 2.65]")
        if p["KS"][i] <= 0: rep.errors.append(f"L{n}: KS <= 0")
        if r(crop_ll[i]) < a: rep.errors.append(f"L{n}: crop LL < AirDry")
        if r(crop_ll[i]) > d: rep.errors.append(f"L{n}: crop LL > DUL")
        if not 0 <= kl[i] <= 1 or not 0 <= xf[i] <= 1: rep.errors.append(f"L{n}: KL/XF out of [0, 1]")
    if sum(xf) <= 0:
        rep.errors.append("sum(XF) must be > 0")
    paw = sum((d - l) * t for d, l, t in zip(p["DUL"], p["LL15"], p["Thickness"]))
    if paw < 20:
        rep.warnings.append(f"PAW {paw:.0f} mm is very low")
    if paw > 400:
        rep.warnings.append(f"PAW {paw:.0f} mm is very high")
