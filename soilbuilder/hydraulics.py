"""Steps 05-06 - choose the PTFs for each soil (workbook ranking + difficult soils) and compute
LL15, DUL, SAT, KS per layer for every ensemble member. Primary values feed APSIM; the spread is the
soil uncertainty to propagate (Alsace: about +-10-15 % of PAW between PTFs)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import ptf_regions as pr
from . import ptfs
from .settings import Settings

OUT = ("LL15", "DUL", "SAT", "KS")


def _inputs(w: pd.DataFrame) -> dict:
    d = dict(clay=w.clay.to_numpy(float), sand=w.sand.to_numpy(float), silt=w.silt.to_numpy(float),
             oc=(w.soc / 10).to_numpy(float), bd=w.bdod.to_numpy(float), topsoil=(w.bottom_cm <= 30).to_numpy(),
             depth_m=((w.top_cm + w.bottom_cm) / 200).to_numpy(float))
    for k in ("wv0010", "wv0033", "wv1500"):
        if k in w and w[k].notna().all():
            d[k] = w[k].to_numpy(float)
    if "cec" in w:
        d["cec"] = w.cec.to_numpy(float)
    if "phh2o" in w:
        d["ph"] = w.phh2o.to_numpy(float)
    return d


def domain_flags(pid, w) -> list[str]:
    p = ptfs.CATALOGUE[pid]
    out = []
    if p.clay_max is not None and (w.clay > p.clay_max).any():
        out.append(f"{p.name}: clay > {p.clay_max:g} % in {int((w.clay > p.clay_max).sum())} layer(s)")
    om = w.soc / 10 * 1.724
    if p.om_max is not None and (om > p.om_max).any():
        out.append(f"{p.name}: OM > {p.om_max:g} % in {int((om > p.om_max).sum())} layer(s)")
    return out


def compute(wide: pd.DataFrame, place_by_region: dict, s: Settings):
    """wide: one row per soil x depth (profiles.wide). place_by_region: region -> Place (ptf_regions.locate).
    Returns (layers: soil x layer x ptf, primary: soil x layer with the APSIM values, plans: soil_id -> dict)."""
    rows, prim, plans = [], [], {}
    for sid, w in wide.groupby("soil_id", sort=False):
        w = w.sort_values("top_cm").reset_index(drop=True)
        place = place_by_region.get(w.region.iloc[0])
        region = s.ptf_region if s.ptf_region != "auto" else (place.ptf_region if place else pr.NA)
        diff = pr.detect_difficult(w.clay, w.soc / 10, w.cec if "cec" in w else None, w.top_cm) \
            if s.detect_difficult else pr.Difficult()
        has_wv = all(k in w and w[k].notna().all() for k in ("wv0033", "wv1500"))
        pl = pr.plan(region, place.iso3 if place else None, diff, dul_kpa=s.dul_kpa,
                     dul_kpa_ferralitic=s.dul_kpa_ferralitic, ensemble_min=s.ptf_ensemble_min,
                     forced_primary=s.ptf_primary, has_wv=has_wv)
        inp = _inputs(w)
        cf = (w.cfvo.fillna(0) / 100).to_numpy() if (s.cf_correction and "cfvo" in w) else np.zeros(len(w))
        res, flags, eu_models = {}, [], None
        for pid in pl.ensemble:
            try:
                v = ptfs.run(pid, dul_kpa=pl.dul_kpa, oc_to_om=s.oc_to_om, **inp)
            except Exception as e:  # noqa: BLE001  a failing member is reported, not fatal
                flags.append(f"{pid} failed: {e}")
                continue
            for k in ("LL15", "DUL", "SAT"):
                v[k] = v[k] * (1 - cf)
            res[pid] = v
            if pid == "euptfv2":
                eu_models = dict(ptfs.LAST_EUPTF)
            flags += domain_flags(pid, w)
            for i in range(len(w)):
                rows.append(dict(soil_id=sid, region=w.region[i], depth=w.depth[i], top_cm=w.top_cm[i],
                                 bottom_cm=w.bottom_cm[i], ptf=pid, primary=pid == pl.primary,
                                 **{k: float(v[k][i]) for k in OUT},
                                 PAW_mm=float((v["DUL"][i] - v["LL15"][i]) * (w.bottom_cm[i] - w.top_cm[i]) * 10)))
        if not res:
            raise RuntimeError(f"{sid}: no PTF could be computed ({'; '.join(flags)})")
        primary = pl.primary
        if primary not in res:
            if primary != "ensemble_median":
                flags.append(f"primary {primary} unavailable: ensemble median used")
            primary = "ensemble_median"
        if primary == "ensemble_median":
            v = {k: np.median(np.vstack([r[k] for r in res.values()]), axis=0) for k in OUT}
            v["KS"] = np.exp(np.median(np.log(np.vstack([r["KS"] for r in res.values()])), axis=0))
        else:
            v = res[primary]
        for i in range(len(w)):
            spread = {f"{k}_min": float(min(r[k][i] for r in res.values())) for k in ("LL15", "DUL")}
            spread.update({f"{k}_max": float(max(r[k][i] for r in res.values())) for k in ("LL15", "DUL")})
            prim.append(dict(soil_id=sid, region=w.region[i], soil_class=w.soil_class[i], depth=w.depth[i],
                             top_cm=w.top_cm[i], bottom_cm=w.bottom_cm[i], ptf=primary,
                             clay=w.clay[i], sand=w.sand[i], silt=w.silt[i], oc_pct=w.soc[i] / 10, bd=w.bdod[i],
                             ph=w.phh2o[i] if "phh2o" in w else np.nan, cfvo=w.cfvo[i] if "cfvo" in w else np.nan,
                             cec=w.cec[i] if "cec" in w else np.nan,
                             n_gkg=w.nitrogen[i] if "nitrogen" in w else np.nan, **{k: float(v[k][i]) for k in OUT}, **spread))
        d = pl.to_dict()
        d.update(primary_used=primary, difficult=diff.label, difficult_reasons=diff.reasons, flags=sorted(set(flags)),
                 country=place.country if place else None, iso3=place.iso3 if place else None,
                 place_note=place.note if place else "", ensemble_used=list(res))
        if eu_models:
            d["euptf2_models"] = eu_models          # euptf2 PTF number used per target (Szabo 2021, Table 11)
        plans[sid] = d
    return pd.DataFrame(rows), pd.DataFrame(prim), plans


def paw_table(layers: pd.DataFrame) -> pd.DataFrame:
    return layers.groupby(["soil_id", "ptf"]).PAW_mm.sum().unstack().round(0)
